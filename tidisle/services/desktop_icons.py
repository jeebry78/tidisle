# -*- coding: utf-8 -*-
"""桌面图标显示切换与双击桌面手势。

双击事件用 WH_MOUSE_LL 观察，不拦截鼠标消息；检测到双击后异步判断落点：
必须是桌面背景（Progman/WorkerW），并且没有点中桌面图标，才向桌面的
SHELLDLL_DefView 发送 Windows 自带的“显示桌面图标”命令（0x7402）。
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

from PySide6 import QtCore

from ..core.config import cfg

WM_LBUTTONDOWN = 0x0201
WM_COMMAND = 0x0111
IDM_SHOW_DESKTOP_ICONS = 0x7402
WH_MOUSE_LL = 14
GA_ROOT = 2
LVM_HITTEST = 0x1000 + 18

PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT_RESERVE = 0x3000
PAGE_READWRITE = 0x04
MEM_RELEASE = 0x8000

if os.name == "nt":  # pragma: no branch - 项目只发布 Windows 版本
    _u = ctypes.WinDLL("user32", use_last_error=True)
    _k = ctypes.WinDLL("kernel32", use_last_error=True)
    _u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u.GetWindowThreadProcessId.restype = wintypes.DWORD
    _u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    _u.FindWindowExW.restype = wintypes.HWND
    _u.WindowFromPoint.argtypes = [wintypes.POINT]
    _u.WindowFromPoint.restype = wintypes.HWND
    _u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _u.GetAncestor.restype = wintypes.HWND
    _u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u.GetClassNameW.restype = ctypes.c_int
    _u.IsWindowVisible.argtypes = [wintypes.HWND]
    _u.IsWindowVisible.restype = wintypes.BOOL
    _u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u.SendMessageW.restype = ctypes.c_ssize_t
    _u.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _u.ScreenToClient.restype = wintypes.BOOL
    _u.GetDoubleClickTime.restype = wintypes.UINT
    _u.GetSystemMetrics.argtypes = [ctypes.c_int]
    _u.GetSystemMetrics.restype = ctypes.c_int
    _u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _u.CallNextHookEx.restype = ctypes.c_ssize_t
    _u.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    _u.UnhookWindowsHookEx.restype = wintypes.BOOL
    _k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _k.GetModuleHandleW.restype = wintypes.HMODULE
    _k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k.OpenProcess.restype = wintypes.HANDLE
    _k.CloseHandle.argtypes = [wintypes.HANDLE]
    _k.VirtualAllocEx.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD
    ]
    _k.VirtualAllocEx.restype = wintypes.LPVOID
    _k.VirtualFreeEx.argtypes = [wintypes.HANDLE, wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD]
    _k.VirtualFreeEx.restype = wintypes.BOOL
    _k.WriteProcessMemory.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCVOID,
        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
    ]
    _k.WriteProcessMemory.restype = wintypes.BOOL
    _k.ReadProcessMemory.argtypes = [
        wintypes.HANDLE, wintypes.LPCVOID, wintypes.LPVOID,
        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
    ]
    _k.ReadProcessMemory.restype = wintypes.BOOL

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("pt", wintypes.POINT),
            ("mouseData", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class LVHITTESTINFO(ctypes.Structure):
        _fields_ = [
            ("pt", wintypes.POINT),
            ("flags", wintypes.UINT),
            ("iItem", ctypes.c_int),
            ("iSubItem", ctypes.c_int),
            ("iGroup", ctypes.c_int),
            ("iGroupHit", ctypes.c_int),
        ]

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    HOOKPROC = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
    )
    _u.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _u.SetWindowsHookExW.restype = ctypes.c_void_p
    _u.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    _u.EnumWindows.restype = wintypes.BOOL
else:  # pragma: no cover
    _u = _k = None
    MSLLHOOKSTRUCT = LVHITTESTINFO = None
    WNDENUMPROC = HOOKPROC = None


def _class_name(hwnd) -> str:
    if _u is None or not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    try:
        _u.GetClassNameW(hwnd, buf, 256)
    except Exception:  # noqa: BLE001
        return ""
    return buf.value


def point_on_desktop(screen_x: int, screen_y: int) -> bool:
    """屏幕坐标是否位于桌面背景（包括桌面图标区域）上。"""
    if _u is None:
        return False
    try:
        hit = _u.WindowFromPoint(wintypes.POINT(int(screen_x), int(screen_y)))
        if not hit:
            return False
        root = _u.GetAncestor(hit, GA_ROOT) or hit
        return _class_name(root) in ("Progman", "WorkerW")
    except Exception:  # noqa: BLE001
        return False


class DesktopIconsService(QtCore.QObject):
    """双击桌面空白处切换桌面图标显示。"""

    changed = QtCore.Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hook = None
        self._hook_proc = None
        self._last_down: tuple[float, int, int] | None = None
        self._double_ms = 500
        self._double_w = 4
        self._double_h = 4

    # ------------------------------------------------------------------ 配置/hook 生命周期
    def double_click_enabled(self) -> bool:
        return bool(cfg.get("desktop.double_click_hide_icons", True))

    def start(self):
        self.reload_config()

    def stop(self):
        self._uninstall_hook()

    def reload_config(self):
        if self.double_click_enabled():
            self._install_hook()
        else:
            self._uninstall_hook()

    def set_double_click_enabled(self, on: bool):
        cfg.set("desktop.double_click_hide_icons", bool(on))
        if self.double_click_enabled():
            self._install_hook()
        else:
            self._uninstall_hook()

    def _install_hook(self):
        if os.name != "nt" or self._hook:
            return
        try:
            self._double_ms = int(_u.GetDoubleClickTime() or 500)
            self._double_w = max(1, int(_u.GetSystemMetrics(36) or 4))
            self._double_h = max(1, int(_u.GetSystemMetrics(37) or 4))
            self._last_down = None

            def proc(code, wparam, lparam):
                try:
                    if code == 0 and wparam == WM_LBUTTONDOWN:
                        info = ctypes.cast(
                            lparam, ctypes.POINTER(MSLLHOOKSTRUCT)
                        ).contents
                        x, y = int(info.pt.x), int(info.pt.y)
                        now = time.monotonic()
                        prev = self._last_down
                        if (
                            prev is not None
                            and now - prev[0] <= self._double_ms / 1000.0
                            and abs(x - prev[1]) <= self._double_w
                            and abs(y - prev[2]) <= self._double_h
                        ):
                            self._last_down = None
                            QtCore.QTimer.singleShot(
                                0, lambda px=x, py=y: self._on_double_click(px, py)
                            )
                        else:
                            self._last_down = (now, x, y)
                except Exception:  # noqa: BLE001
                    pass
                return _u.CallNextHookEx(self._hook, code, wparam, lparam)

            self._hook_proc = HOOKPROC(proc)
            self._hook = _u.SetWindowsHookExW(
                WH_MOUSE_LL, self._hook_proc, _k.GetModuleHandleW(None), 0
            )
            if not self._hook:
                self._hook_proc = None
                self._last_down = None
        except Exception:  # noqa: BLE001
            self._hook = None
            self._hook_proc = None
            self._last_down = None

    def _uninstall_hook(self):
        if self._hook and _u is not None:
            try:
                _u.UnhookWindowsHookEx(self._hook)
            except Exception:  # noqa: BLE001
                pass
        self._hook = None
        self._hook_proc = None
        self._last_down = None

    # ------------------------------------------------------------------ 桌面窗口与图标
    @staticmethod
    def _find_desktop_windows():
        """返回 (SHELLDLL_DefView, SysListView32, 顶层桌面窗口)。"""
        if _u is None:
            return None, None, None
        tops: list[int] = []

        def collect(hwnd, _lparam):
            tops.append(int(hwnd))
            return True

        try:
            _u.EnumWindows(WNDENUMPROC(collect), 0)
        except Exception:  # noqa: BLE001
            return None, None, None
        for top in tops:
            try:
                defview = _u.FindWindowExW(top, None, "SHELLDLL_DefView", None)
                if not defview:
                    child = None
                    while True:
                        child = _u.FindWindowExW(top, child, None, None)
                        if not child:
                            break
                        defview = _u.FindWindowExW(child, None, "SHELLDLL_DefView", None)
                        if defview:
                            break
                if not defview:
                    continue
                listview = _u.FindWindowExW(defview, None, "SysListView32", None)
                return defview, listview, top
            except Exception:  # noqa: BLE001
                continue
        return None, None, None

    def icons_hidden(self) -> bool:
        if _u is None:
            return False
        _defview, listview, _root = self._find_desktop_windows()
        if listview:
            try:
                return not bool(_u.IsWindowVisible(listview))
            except Exception:  # noqa: BLE001
                pass
        if os.name == "nt":
            try:
                import winreg

                path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                    value, _kind = winreg.QueryValueEx(key, "HideIcons")
                return bool(value)
            except OSError:
                pass
        return False

    def _point_hits_icon(self, listview, screen_x: int, screen_y: int) -> bool:
        """用 LVM_HITTEST 判断屏幕点是否落在桌面图标/标签上；不确定时保守返回 True。"""
        if not listview or _u is None or _k is None:
            return True
        hproc = None
        ptr = None
        try:
            point = wintypes.POINT(int(screen_x), int(screen_y))
            _u.ScreenToClient(listview, ctypes.byref(point))
            pid = wintypes.DWORD(0)
            _u.GetWindowThreadProcessId(listview, ctypes.byref(pid))
            hproc = _k.OpenProcess(
                PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_QUERY_INFORMATION,
                False,
                pid.value,
            )
            if not hproc:
                return True
            ptr = _k.VirtualAllocEx(hproc, None, 64, MEM_COMMIT_RESERVE, PAGE_READWRITE)
            if not ptr:
                return True
            info = LVHITTESTINFO()
            info.pt = point
            written = ctypes.c_size_t(0)
            if not _k.WriteProcessMemory(
                hproc, ptr, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(written)
            ):
                return True
            _u.SendMessageW(listview, LVM_HITTEST, 0, ptr)
            read = ctypes.c_size_t(0)
            if not _k.ReadProcessMemory(
                hproc, ptr, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(read)
            ):
                return True
            blank = info.iItem < 0 and info.flags in (0, 1)
            return not blank
        except Exception:  # noqa: BLE001
            return True
        finally:
            if ptr and hproc:
                try:
                    _k.VirtualFreeEx(hproc, ptr, 0, MEM_RELEASE)
                except Exception:  # noqa: BLE001
                    pass
            if hproc:
                try:
                    _k.CloseHandle(hproc)
                except Exception:  # noqa: BLE001
                    pass

    def toggle_icons(self) -> bool | None:
        if _u is None:
            return None
        defview, _listview, _root = self._find_desktop_windows()
        if not defview:
            return None
        return self._send_toggle(defview)

    def set_icons_hidden(self, hidden: bool) -> bool | None:
        if self.icons_hidden() == bool(hidden):
            return bool(hidden)
        return self.toggle_icons()

    def _send_toggle(self, defview) -> bool | None:
        before = self.icons_hidden()
        try:
            _u.SendMessageW(defview, WM_COMMAND, IDM_SHOW_DESKTOP_ICONS, 0)
        except Exception:  # noqa: BLE001
            return None
        after = self.icons_hidden()
        if after != before:
            self.changed.emit(bool(after))
        return after

    # ------------------------------------------------------------------ 双击手势
    def _on_double_click(self, screen_x: int, screen_y: int):
        if not self.double_click_enabled() or _u is None:
            return
        defview, listview, _root = self._find_desktop_windows()
        if not defview:
            return
        try:
            hit = _u.WindowFromPoint(wintypes.POINT(int(screen_x), int(screen_y)))
            if not hit:
                return
            root = _u.GetAncestor(hit, GA_ROOT) or hit
            if _class_name(root) not in ("Progman", "WorkerW"):
                return
            if listview and bool(_u.IsWindowVisible(listview)):
                if self._point_hits_icon(listview, screen_x, screen_y):
                    return
        except Exception:  # noqa: BLE001
            return
        self._send_toggle(defview)
