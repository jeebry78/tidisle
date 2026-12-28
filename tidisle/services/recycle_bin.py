# -*- coding: utf-8 -*-
"""Windows 回收站操作：静默移入回收站、清空回收站。"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400

SHERB_NOCONFIRMATION = 0x00000001
SHERB_NOPROGRESSUI = 0x00000002
SHERB_NOSOUND = 0x00000004

_shell32 = ctypes.windll.shell32


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.c_void_p),
    ]


_shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
_shell32.SHFileOperationW.restype = ctypes.c_int
_shell32.SHEmptyRecycleBinW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.DWORD]
_shell32.SHEmptyRecycleBinW.restype = ctypes.c_long


def _shfile_operation(operation: SHFILEOPSTRUCTW) -> int:
    return int(_shell32.SHFileOperationW(ctypes.byref(operation)))


def _shempty_recycle_bin(hwnd, flags: int) -> int:
    return int(_shell32.SHEmptyRecycleBinW(wintypes.HWND(hwnd or 0), None, flags))


def _shell_error(error_code: int) -> str:
    return f"Shell 错误 0x{int(error_code) & 0xFFFFFFFF:08X}"


def normalize_paths(paths) -> list[str]:
    """规整并去重，只保留存在的文件/文件夹；拒绝磁盘根目录等危险对象。"""
    clean: list[str] = []
    seen: set[str] = set()
    for value in paths or ():
        try:
            text = str(value or "").strip()
            if not text or "\x00" in text:
                continue
            path = os.path.normpath(os.path.abspath(os.path.expandvars(os.path.expanduser(text))))
            if not os.path.exists(path):
                continue
            # 不允许把整个磁盘根目录拖进回收站。
            if os.path.dirname(path) == path:
                continue
            key = os.path.normcase(path)
            if key in seen:
                continue
            seen.add(key)
            clean.append(path)
        except (OSError, ValueError):
            continue
    return clean


def recycle_paths(paths) -> tuple[int, str | None]:
    """把文件/文件夹静默移入回收站；返回 (成功数量, 错误信息)。"""
    clean = normalize_paths(paths)
    if not clean:
        return 0, "没有可移到回收站的项目"
    source = ctypes.create_unicode_buffer("\0".join(clean) + "\0")
    operation = SHFILEOPSTRUCTW()
    operation.hwnd = None
    operation.wFunc = FO_DELETE
    operation.pFrom = ctypes.cast(source, ctypes.c_void_p)
    operation.pTo = None
    operation.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
    operation.fAnyOperationsAborted = False
    result = _shfile_operation(operation)
    if result != 0:
        return 0, _shell_error(result)
    if operation.fAnyOperationsAborted:
        return 0, "操作已取消"
    return len(clean), None


def empty_recycle_bin(hwnd=0, *, confirm: bool = False) -> tuple[bool, str | None]:
    """清空回收站。confirm=True 时显示 Windows 原生确认/进度界面。"""
    flags = 0 if confirm else (
        SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
    )
    result = _shempty_recycle_bin(hwnd, flags)
    if result == 0:
        return True, None
    return False, _shell_error(result)
