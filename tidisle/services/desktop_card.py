# -*- coding: utf-8 -*-
"""桌面卡片的数据层：保存文件、文件夹和快捷方式的路径引用。

卡片只是桌面文件的快捷入口，不复制、不移动、不删除原文件。
数据以 JSON 原子写入 ``data/desktop_card.json``；失效引用会保留，方便移动硬盘等
临时离线后重新接回。
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from ..core.config import DATA_DIR

STORE_PATH = DATA_DIR / "desktop_card.json"
MAX_ITEMS = 120


def normalize_path(value) -> str | None:
    """把用户输入/拖放的路径规范成绝对路径，不解析快捷方式。"""
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str):
        return None
    try:
        text = value.strip().strip('"')
        if not text:
            return None
        text = os.path.expandvars(os.path.expanduser(text))
        return os.path.normpath(os.path.abspath(text))
    except (OSError, ValueError):
        return None


def path_key(path: str) -> str:
    """用于去重的键：Windows 不区分大小写，斜杠差异也被规整。"""
    return os.path.normcase(os.path.normpath(path))


def _exists(path: str) -> bool:
    try:
        return os.path.exists(path)
    except (OSError, ValueError):
        return False


def _clean(items: Iterable, limit: int = MAX_ITEMS) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if not isinstance(items, (list, tuple)):
        items = list(items or [])
    for value in items:
        path = normalize_path(value)
        if not path:
            continue
        key = path_key(path)
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
        if len(out) >= max(1, int(limit)):
            break
    return out


def load_items(path=None) -> list[str]:
    """读取引用。文件不存在、损坏或结构异常时返回空列表；不校验路径是否存在。"""
    file = Path(path) if path is not None else STORE_PATH
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    if isinstance(raw, dict):
        raw = raw.get("items")
    if not isinstance(raw, list):
        return []
    return _clean(raw)


def save_items(items: Iterable, path=None) -> list[str]:
    """规范化并原子写入；返回真正写入的列表。"""
    file = Path(path) if path is not None else STORE_PATH
    clean = _clean(items)
    payload = json.dumps({"version": 1, "items": clean}, ensure_ascii=False, indent=2) + "\n"
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=file.name + ".", suffix=".tmp", dir=str(file.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, file)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return clean


@dataclass
class AddResult:
    items: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    overflow: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added)

    @property
    def skipped(self) -> int:
        return len(self.duplicates) + len(self.missing) + len(self.overflow)


class CardStore:
    """卡片引用列表。所有修改都先成功落盘，再更新内存状态。"""

    def __init__(self, path=None, limit: int = MAX_ITEMS):
        self.path = Path(path) if path is not None else STORE_PATH
        self.limit = max(1, int(limit))
        self.items: list[str] = load_items(self.path)[: self.limit]

    def reload(self) -> list[str]:
        self.items = load_items(self.path)[: self.limit]
        return list(self.items)

    def _commit(self, items: list[str]) -> None:
        self.items = save_items(items, self.path)[: self.limit]

    def contains(self, path: str) -> bool:
        path = normalize_path(path)
        if not path:
            return False
        key = path_key(path)
        return any(path_key(item) == key for item in self.items)

    def add(self, paths: Iterable) -> AddResult:
        """加入存在且不在卡片中的路径；新加入的项目排在前面。"""
        result = AddResult(items=list(self.items))
        existing = {path_key(item) for item in self.items}
        seen_new: set[str] = set()
        candidates: list[str] = []
        for value in paths or ():
            path = normalize_path(value)
            if not path or not _exists(path):
                result.missing.append(str(value))
                continue
            key = path_key(path)
            if key in existing or key in seen_new:
                result.duplicates.append(path)
                continue
            seen_new.add(key)
            candidates.append(path)
        room = max(0, self.limit - len(self.items))
        result.added = candidates[:room]
        result.overflow = candidates[room:]
        if result.added:
            self._commit(list(result.added) + list(self.items))
        result.items = list(self.items)
        return result

    def remove(self, path: str) -> bool:
        path = normalize_path(path)
        if not path:
            return False
        key = path_key(path)
        new_items = [item for item in self.items if path_key(item) != key]
        if len(new_items) == len(self.items):
            return False
        self._commit(new_items)
        return True

    def clear(self) -> int:
        count = len(self.items)
        if count:
            self._commit([])
        return count
