# -*- coding: utf-8 -*-
"""应用启动器（launcher）配置的读写辅助。

Dock 的固定应用和主页的应用启动器共用 config.json 的 launcher 列表；设置页和
拖放到 Dock 的固定操作都通过这里写入，避免两处逻辑不一致。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from ..core.config import cfg, expand

APP_EXTENSIONS = {
    ".exe", ".lnk", ".url", ".bat", ".cmd", ".msc", ".appref-ms",
}


def items() -> list[dict]:
    raw = cfg.get("launcher") or []
    if not isinstance(raw, list):
        return []
    return [
        item for item in raw
        if isinstance(item, dict) and str(item.get("path") or "").strip()
    ]


def path_key(value) -> str | None:
    text = expand(str(value or "")).strip()
    if not text:
        return None
    if text.lower().startswith("shell:"):
        return text.lower()
    return os.path.normcase(os.path.normpath(os.path.abspath(text)))


def is_pinnable_app(value) -> bool:
    """是否是可固定到 Dock 的程序或快捷方式。"""
    text = expand(str(value or "")).strip()
    if not text or text.lower().startswith("shell:"):
        return False
    try:
        normalized = os.path.normpath(os.path.abspath(text))
        if not os.path.isfile(normalized):
            return False
        return Path(normalized).suffix.lower() in APP_EXTENSIONS
    except (OSError, ValueError):
        return False


def display_name(value) -> str:
    text = expand(str(value or "")).strip()
    if text.lower().startswith("shell:"):
        return text
    base = os.path.basename(os.path.normpath(text))
    stem = os.path.splitext(base)[0]
    return stem or base or "应用"


def add_paths(paths: Iterable, *, allow_any: bool = False) -> int:
    """把路径追加为固定应用；返回新增数量。

    ``allow_any=False``（拖放到 Dock）只接受程序/快捷方式；``allow_any=True``
    （设置页文件选择器）允许任意已存在的文件或目录。已存在或重复的路径会跳过。
    """
    raw = cfg.get("launcher") or []
    raw = list(raw) if isinstance(raw, list) else []
    existing = {
        key
        for item in raw
        if isinstance(item, dict)
        for key in [path_key(item.get("path"))]
        if key
    }
    added = 0
    for value in paths or ():
        text = expand(str(value or "")).strip()
        if not text:
            continue
        if text.lower().startswith("shell:"):
            normalized = text
        else:
            try:
                if not os.path.exists(text):
                    continue
                normalized = os.path.normpath(os.path.abspath(text))
            except (OSError, ValueError):
                continue
            if not allow_any and not is_pinnable_app(normalized):
                continue
        key = path_key(normalized)
        if not key or key in existing:
            continue
        stored = normalized if normalized.lower().startswith("shell:") else normalized.replace("\\", "/")
        raw.append({"name": display_name(normalized), "path": stored})
        existing.add(key)
        added += 1
    if added:
        cfg.set("launcher", raw)
    return added


def remove_at(index: int) -> bool:
    valid = items()
    if not (0 <= index < len(valid)):
        return False
    key = path_key(valid[index].get("path"))
    raw = cfg.get("launcher") or []
    if not isinstance(raw, list) or not key:
        return False
    kept = [
        item for item in raw
        if not (isinstance(item, dict) and path_key(item.get("path")) == key)
    ]
    if len(kept) == len(raw):
        return False
    cfg.set("launcher", kept)
    return True
