# -*- coding: utf-8 -*-
"""应用启动器（launcher）配置的读写辅助。

Dock 的固定应用和主页的应用启动器共用 config.json 的 launcher 列表；设置页和
拖放到 Dock 的固定操作都通过这里写入，避免两处逻辑不一致。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from ..core.config import DATA_DIR, cfg, expand
from .desktop_card import _move_path, path_is_on_desktop, system_desktop_roots

APP_EXTENSIONS = {
    ".exe", ".lnk", ".url", ".bat", ".cmd", ".msc", ".appref-ms",
}

DOCK_LIBRARY_DIR = DATA_DIR / "dock_items"


@dataclass
class DropResult:
    """拖到 Dock 的结果；桌面上的程序/快捷方式会被移动并改写启动项路径。"""

    added: int = 0
    updated: int = 0
    moved: int = 0
    duplicates: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated)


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


def _unique_target(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stem, suffix = os.path.splitext(name)
    target = directory / name
    index = 2
    while target.exists():
        target = directory / f"{stem} ({index}){suffix}"
        index += 1
        if index > 100_000:
            raise OSError(f"无法为 {name} 生成唯一的收纳文件名")
    return target


def pin_dropped(
    paths: Iterable,
    *,
    desktop_roots: Iterable | None = None,
    library_dir=None,
) -> DropResult:
    """固定拖到 Dock 的应用；直接来自桌面的项目会移入 Dock 收纳目录。

    只接受程序/快捷方式。桌面上的源文件移动成功后，launcher 中原本指向桌面
    的同一项会改写为新路径；移动失败则不新增也不改写，避免桌面图标仍然留在
    原处却显示“已固定”。其他位置的路径保持原样，只记录引用。
    """
    roots = (
        [expand(str(root)) for root in desktop_roots if str(root or "").strip()]
        if desktop_roots is not None
        else system_desktop_roots()
    )
    library = Path(library_dir) if library_dir is not None else DOCK_LIBRARY_DIR
    result = DropResult()
    raw = cfg.get("launcher") or []
    raw = list(raw) if isinstance(raw, list) else []
    index_by_key: dict[str, int] = {}
    for index, item in enumerate(raw):
        if isinstance(item, dict):
            key = path_key(item.get("path"))
            if key and key not in index_by_key:
                index_by_key[key] = index
    moved_pairs: list[tuple[Path, Path]] = []
    changed = False
    try:
        for value in paths or ():
            text = expand(str(value or "")).strip()
            if not text or not is_pinnable_app(text):
                continue
            source = Path(os.path.normpath(os.path.abspath(text)))
            key = path_key(str(source))
            if path_is_on_desktop(str(source), roots):
                name = display_name(str(source))
                try:
                    target = _unique_target(library, source.name)
                    _move_path(source, target)
                except OSError as exc:
                    result.failed.append((str(source), str(exc)))
                    continue
                moved_pairs.append((source, target))
                result.moved += 1
                stored = str(target).replace("\\", "/")
                existing_index = index_by_key.get(key)
                if existing_index is not None:
                    item = dict(raw[existing_index])
                    item["path"] = stored
                    raw[existing_index] = item
                    index_by_key.pop(key, None)
                    index_by_key[path_key(stored)] = existing_index
                    result.updated += 1
                else:
                    raw.append({"name": name, "path": stored})
                    index_by_key[path_key(stored)] = len(raw) - 1
                    result.added += 1
                changed = True
                continue
            if key in index_by_key:
                result.duplicates += 1
                continue
            raw.append({"name": display_name(str(source)), "path": str(source).replace("\\", "/")})
            index_by_key[key] = len(raw) - 1
            result.added += 1
            changed = True
        if changed:
            cfg.set("launcher", raw)
    except BaseException:
        # 配置落盘失败时把刚移动的文件还原，避免桌面图标消失但 Dock 没记住。
        for original, target in reversed(moved_pairs):
            try:
                if target.exists() and not original.exists():
                    _move_path(target, original)
            except OSError:
                pass
        raise
    return result


def is_dock_library_item(value, *, library_dir=None) -> bool:
    """是否为 Dock 收纳目录里的应用文件；只有这些项目支持拖回桌面。"""
    text = expand(str(value or "")).strip()
    if not text or text.lower().startswith("shell:"):
        return False
    try:
        library = Path(library_dir) if library_dir is not None else DOCK_LIBRARY_DIR
        source = os.path.normpath(os.path.abspath(text))
        folder = os.path.normpath(os.path.abspath(str(library)))
        if path_key(os.path.dirname(source)) != path_key(folder):
            return False
        return os.path.isfile(source)
    except (OSError, ValueError):
        return False


def return_to_desktop(
    value,
    *,
    desktop_root=None,
    library_dir=None,
) -> Path:
    """把从 Dock 收纳目录拖出的应用移回桌面，并从 launcher 中移除。

    仅处理位于 Dock 收纳目录内的文件；目标桌面已有同名项目时自动生成新名字，
    不会覆盖旧文件。移动失败或配置写入失败时保持原状（文件仍在收纳目录且
    固定项保留）。
    """
    library = Path(library_dir) if library_dir is not None else DOCK_LIBRARY_DIR
    text = expand(str(value or "")).strip()
    if not text or not is_dock_library_item(text, library_dir=library):
        raise OSError("这个固定项不在 Dock 收纳目录中")
    source = Path(os.path.normpath(os.path.abspath(text)))
    if desktop_root is not None:
        root = Path(expand(str(desktop_root)))
    else:
        candidates = [Path(item) for item in system_desktop_roots() if str(item or "").strip()]
        root = next((item for item in candidates if item.is_dir()), None)
        if root is None:
            raise OSError("找不到桌面目录")
    if not root.is_dir():
        raise OSError(f"桌面目录不存在：{root}")
    target = _unique_target(root, source.name)
    _move_path(source, target)
    key = path_key(str(source))
    raw = cfg.get("launcher") or []
    raw = list(raw) if isinstance(raw, list) else []
    kept = [
        item for item in raw
        if not (isinstance(item, dict) and path_key(item.get("path")) == key)
    ]
    try:
        if len(kept) != len(raw):
            cfg.set("launcher", kept)
    except BaseException:
        # 配置没能保存时把文件放回收纳目录，避免图标消失但 Dock 还留着失效项。
        try:
            if target.exists() and not source.exists():
                _move_path(target, source)
        except OSError:
            pass
        raise
    return target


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
