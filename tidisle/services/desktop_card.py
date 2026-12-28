# -*- coding: utf-8 -*-
"""桌面卡片的数据层：保存文件、文件夹和快捷方式的路径。

从桌面直接拖入卡片的项目会移动到卡片自己的收纳目录，所以桌面不再保留；
通过文件选择器添加的路径（包括其他位置）只保存引用。数据以 JSON 原子写入
``data/desktop_card.json``；失效引用会保留，方便移动硬盘等临时离线后重新接回。
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from ..core.config import DATA_DIR

STORE_PATH = DATA_DIR / "desktop_card.json"
MAX_ITEMS = 120
LIBRARY_DIR_NAME = "desktop_card_items"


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


def system_desktop_roots() -> list[str]:
    """当前用户的桌面和公共桌面；支持注册表重定向（如 OneDrive 桌面）。"""
    roots: list[str] = []
    if os.name == "nt":
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _ = winreg.QueryValueEx(key, "Desktop")
            roots.append(os.path.expandvars(str(value)))
        except (OSError, ValueError):
            pass
        if not roots:
            profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
            roots.append(os.path.join(profile, "Desktop"))
        public = os.environ.get("PUBLIC")
        if public:
            roots.append(os.path.join(public, "Desktop"))
    else:
        roots.append(os.path.join(os.path.expanduser("~"), "Desktop"))
    clean: list[str] = []
    seen: set[str] = set()
    for root in roots:
        path = normalize_path(root)
        if not path:
            continue
        key = path_key(path)
        if key in seen:
            continue
        seen.add(key)
        clean.append(path)
    return clean


def path_is_on_desktop(path, roots: Iterable | None = None) -> bool:
    """项目是否直接位于桌面目录（不含桌面下的深层文件）。"""
    normalized = normalize_path(path)
    if not normalized:
        return False
    parent_key = path_key(os.path.dirname(normalized))
    if roots is None:
        roots = system_desktop_roots()
    for root in roots:
        root_path = normalize_path(root)
        if root_path and path_key(root_path) == parent_key:
            return True
    return False


def _is_cross_device(exc: OSError) -> bool:
    return getattr(exc, "winerror", None) == 17 or exc.errno in (errno.EXDEV, 17)


def _move_path(src: Path, dst: Path) -> None:
    """移动文件/文件夹；目标必须不存在，跨盘时先完整复制再删除源。"""
    if not src.exists():
        raise FileNotFoundError(str(src))
    if dst.exists():
        raise FileExistsError(str(dst))
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dst)
        return
    except OSError as exc:
        if not _is_cross_device(exc):
            raise
    tmp = dst.parent / (".tidisle-move-" + uuid.uuid4().hex)
    if src.is_dir():
        try:
            shutil.copytree(src, tmp, symlinks=True)
            os.rename(tmp, dst)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        # 完整副本已经落到目标目录；清理源目录时个别文件被占用则保留副本，
        # 宁可让桌面留下少量残余，也不能把完整副本删掉。
        shutil.rmtree(src, ignore_errors=True)
        return
    try:
        shutil.copy2(src, tmp)
        os.rename(tmp, dst)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    try:
        src.unlink()
    except OSError:
        # 源文件无法删除（被占用、只读等）时撤销副本，确保原文件仍在原处。
        try:
            dst.unlink()
        except OSError:
            pass
        raise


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
    moved: list[tuple[str, str]] = field(default_factory=list)       # (桌面原路径, 收纳后路径)
    converted: list[tuple[str, str]] = field(default_factory=list)   # 原有引用改为收纳路径
    move_failed: list[tuple[str, str]] = field(default_factory=list) # (原路径, 错误)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.converted)

    @property
    def skipped(self) -> int:
        return (
            len(self.duplicates)
            + len(self.missing)
            + len(self.overflow)
            + len(self.move_failed)
        )


class CardStore:
    """卡片引用列表。所有修改都先成功落盘，再更新内存状态。"""

    def __init__(
        self,
        path=None,
        limit: int = MAX_ITEMS,
        *,
        desktop_roots: Iterable | None = None,
        library_dir=None,
    ):
        self.path = Path(path) if path is not None else STORE_PATH
        self.limit = max(1, int(limit))
        self.library = (
            Path(library_dir) if library_dir is not None else self.path.parent / LIBRARY_DIR_NAME
        )
        self._desktop_roots = (
            [normalize_path(root) for root in desktop_roots if normalize_path(root)]
            if desktop_roots is not None
            else None
        )
        self.items: list[str] = load_items(self.path)[: self.limit]

    def desktop_roots(self) -> list[str]:
        if self._desktop_roots is not None:
            return list(self._desktop_roots)
        return system_desktop_roots()

    def is_managed(self, path: str) -> bool:
        """路径是否位于卡片收纳目录。"""
        normalized = normalize_path(path)
        library = normalize_path(self.library)
        if not normalized or not library:
            return False
        try:
            return os.path.commonpath([path_key(normalized), path_key(library)]) == path_key(library)
        except ValueError:
            return False

    def _unique_target(self, name: str, is_dir: bool) -> Path:
        self.library.mkdir(parents=True, exist_ok=True)
        if is_dir or not os.path.splitext(name)[1]:
            stem, suffix = name, ""
        else:
            stem, suffix = os.path.splitext(name)
        target = self.library / name
        index = 2
        while target.exists():
            target = self.library / f"{stem} ({index}){suffix}"
            index += 1
            if index > 100_000:
                raise OSError(f"无法为 {name} 生成唯一的收纳文件名")
        return target

    def _move_to_library(self, path: str) -> str:
        src = Path(path)
        target = self._unique_target(src.name, src.is_dir())
        _move_path(src, target)
        stored = normalize_path(target)
        if not stored:
            raise OSError(f"无法记录收纳路径：{target}")
        return stored

    def _rollback_moves(self, moved: list[tuple[str, str]]) -> None:
        for original, stored in reversed(moved):
            try:
                if not os.path.exists(original):
                    _move_path(Path(stored), Path(original))
            except OSError:
                pass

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

    def add(self, paths: Iterable, *, move_desktop: bool = False) -> AddResult:
        """加入存在且不在卡片中的路径；新加入的项目排在前面。

        ``move_desktop=True``（仅用于拖放）时，直接来自桌面的项目会移动到卡片
        收纳目录，失败的项目留在原处不进入卡片；其他路径和文件选择器添加的路径
        只保存引用。已经在卡片中的桌面引用再次拖入时，会转换为收纳路径。
        所有移动会统一提交一次存储，提交失败则回滚移动。
        """
        result = AddResult(items=list(self.items))
        items_after = list(self.items)
        existing = {path_key(item): index for index, item in enumerate(self.items)}
        seen_new: set[str] = set()
        candidates: list[str] = []
        roots = self.desktop_roots() if move_desktop else []
        moved: list[tuple[str, str]] = []
        moved_new: list[tuple[str, str]] = []
        converted: list[tuple[str, str]] = []
        added: list[str] = []
        for value in paths or ():
            path = normalize_path(value)
            if not path or not _exists(path):
                result.missing.append(str(value))
                continue
            key = path_key(path)
            if key in seen_new:
                result.duplicates.append(path)
                continue
            if key in existing:
                if (
                    move_desktop
                    and path_is_on_desktop(path, roots)
                    and not self.is_managed(path)
                ):
                    try:
                        stored = self._move_to_library(path)
                    except OSError as exc:
                        result.move_failed.append((path, str(exc)))
                        seen_new.add(key)
                        continue
                    moved.append((path, stored))
                    converted.append((path, stored))
                    items_after[existing[key]] = stored
                    seen_new.add(key)
                    seen_new.add(path_key(stored))
                else:
                    result.duplicates.append(path)
                    seen_new.add(key)
                continue
            seen_new.add(key)
            candidates.append(path)
        room = max(0, self.limit - len(items_after))
        accepted = candidates[:room]
        result.overflow = candidates[room:]
        try:
            commit_moves = list(moved)
            for path in accepted:
                if (
                    move_desktop
                    and path_is_on_desktop(path, roots)
                    and not self.is_managed(path)
                ):
                    try:
                        stored = self._move_to_library(path)
                    except OSError as exc:
                        result.move_failed.append((path, str(exc)))
                        continue
                    moved.append((path, stored))
                    moved_new.append((path, stored))
                    commit_moves.append((path, stored))
                    added.append(stored)
                else:
                    added.append(path)
            if added or converted:
                self._commit(added + items_after)
        except BaseException:
            self._rollback_moves(commit_moves)
            raise
        result.added = added
        result.moved = moved_new
        result.converted = converted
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
