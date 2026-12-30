# -*- coding: utf-8 -*-
"""桌面图标显示切换与双击桌面手势。

双击通过轻量定时轮询鼠标左键状态识别，不安装全局鼠标钩子（避免每次鼠标移动
都进入 Python 回调造成卡顿）。检测到双击后异步判断落点：必须是桌面背景
（Progman/WorkerW），并且没有点中桌面图标，才向桌面的 SHELLDLL_DefView 发送
Windows 自带的“显示桌面图标”命令（0x7402）。
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

from PySide6 import QtCore

from ..core.config import cfg

WM_COMMAND = 0x0111
IDM_SHOW_DESKTOP_ICONS = 0x7402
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
    _u.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _u.GetAsyncKeyState.restype = ctypes.c_short
    _u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _u.GetCursorPos.restype = wintypes.BOOL
    _u.GetSystemMetrics.argtypes = [ctypes.c_int]
    _u.GetSystemMetrics.restype = ctypes.c_int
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
    _u.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    _u.EnumWindows.restype = wintypes.BOOL
else:  # pragma: no cover
    _u = _k = None
    LVHITTESTINFO = None
    WNDENUMPROC = None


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
    double_clicked = QtCore.Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_down: tuple[float, int, int] | None = None
        self._double_ms = 500
        self._double_w = 4
        self._double_h = 4
        self._left_down = False
        self._timer = QtCore.QTimer(self)
        self._timer.setTimerType(QtCore.Qt.TimerType.PreciseTimer)
        self._timer.setInterval(12)
        self._timer.timeout.connect(self._poll_mouse)

    # ------------------------------------------------------------------ 配置/轮询生命周期
    def double_click_enabled(self) -> bool:
        return bool(cfg.get("desktop.double_click_hide_icons", True))

    def start(self):
        self.reload_config()

    def stop(self):
        self._stop_listener()

    def reload_config(self):
        self._apply_enabled()

    def set_double_click_enabled(self, on: bool):
        cfg.set("desktop.double_click_hide_icons", bool(on))
        self._apply_enabled()

    def _apply_enabled(self):
        if self.double_click_enabled():
            self._start_listener()
        else:
            self._stop_listener()

    def _start_listener(self):
        if os.name != "nt" or _u is None:
            return
        try:
            self._double_ms = int(_u.GetDoubleClickTime() or 500)
            self._double_w = max(1, int(_u.GetSystemMetrics(36) or 4))
            self._double_h = max(1, int(_u.GetSystemMetrics(37) or 4))
            self._last_down = None
            self._left_down = bool(int(_u.GetAsyncKeyState(0x01)) & 0x8000)
            self._timer.start()
        except Exception:  # noqa: BLE001
            self._stop_listener()

    def _stop_listener(self):
        self._timer.stop()
        self._left_down = False
        self._last_down = None

    def _poll_mouse(self):
        """轻量读取鼠标左键状态；只有按下事件才进入双击判断。"""
        if _u is None or not self.double_click_enabled():
            return
        try:
            # GetAsyncKeyState 低位：自上次读取后是否发生过按下（可捕获两次轮询
            # 之间非常短的点击）；高位：当前是否仍按住。
            state = int(_u.GetAsyncKeyState(0x01))
            down = bool(state & 0x8000)
            pressed = bool(state & 0x0001) or (down and not self._left_down)
            self._left_down = down
            if not pressed:
                return
            point = wintypes.POINT()
            if not _u.GetCursorPos(ctypes.byref(point)):
                return
            x, y = int(point.x), int(point.y)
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

    def blank_desktop_rect(
        self,
        bounds: QtCore.QRect,
        width: int = 460,
        height: int = 230,
        margin: int = 24,
    ) -> QtCore.QRect:
        """在 bounds 内找一块完整落在桌面背景、且不压住图标的空白区域。

        仅供教程高亮建议落点；找不到（桌面被窗口遮挡等）时返回空矩形。
        """
        if _u is None or bounds.width() < 200 or bounds.height() < 140:
            return QtCore.QRect()
        w = max(120, min(int(width), bounds.width() - 2 * margin - 16))
        h = max(90, min(int(height), bounds.height() - 2 * margin - 16))
        left = bounds.left() + margin + w // 2
        top = bounds.top() + margin + h // 2
        right = bounds.right() - margin - w // 2
        bottom = bounds.bottom() - margin - h // 2
        if right < left or bottom < top:
            return QtCore.QRect()
        defview, listview, _root = self._find_desktop_windows()
        if not defview:
            return QtCore.QRect()
        try:
            icons_visible = bool(listview and _u.IsWindowVisible(listview))
        except Exception:  # noqa: BLE001
            icons_visible = False
        step_x = max(56, w // 3)
        step_y = max(48, h // 3)
        xs = list(range(left, right + 1, step_x))
        ys = list(range(top, bottom + 1, step_y))
        if xs and xs[-1] != right:
            xs.append(right)
        if ys and ys[-1] != bottom:
            ys.append(bottom)
        cx0, cy0 = bounds.center().x(), bounds.center().y()
        candidates = sorted(
            ((x, y) for y in ys for x in xs),
            key=lambda p: (p[0] - cx0) ** 2 + (p[1] - cy0) ** 2,
        )
        offsets = (
            (0.0, 0.0),
            (-0.42, -0.42),
            (0.42, -0.42),
            (-0.42, 0.42),
            (0.42, 0.42),
        )
        for cx, cy in candidates:
            blank = True
            for fx, fy in offsets:
                x, y = int(cx + w * fx), int(cy + h * fy)
                if not point_on_desktop(x, y):
                    blank = False
                    break
                if icons_visible and self._point_hits_icon(listview, x, y):
                    blank = False
                    break
            if blank:
                return QtCore.QRect(int(cx - w / 2), int(cy - h / 2), w, h)
        return QtCore.QRect()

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
        after = self._send_toggle(defview)
        if after is not None:
            self.double_clicked.emit(bool(after))
