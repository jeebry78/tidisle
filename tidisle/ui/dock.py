# -*- coding: utf-8 -*-
"""底部 Dock：液态玻璃快捷栏。

固定应用沿用 ``launcher`` 配置。鼠标指向的图标单独弹性放大，点击启动或聚焦已有窗口；
运行中的应用下方有指示点。默认自动隐藏到底部，只留一条极简提示，鼠标靠近屏幕
底部居中区域时滑出，移开后收回。窗口位置固定在屏幕底部，背景通过毛玻璃线程抓取。
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from typing import Callable

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.config import cfg, expand
from ..services import launcher, recycle_bin
from ..services.desktop_icons import point_on_desktop
from .anim import Spring, clamp
from .glass import Backdrop
from .motion import Motion
from .pages.home import file_icon, launcher_pixmap, resolve_appx
from .theme import W, ui_font, theme
from .widgets import painter

Qt = QtCore.Qt

DOCK_ICON = 44.0
DOCK_SLOT = 58.0
DOCK_PAD_X = 14.0
DOCK_BODY_H = 64.0
DOCK_TOP_PAD = 64.0
DOCK_SIDE_PAD = 22.0
DOCK_BOTTOM_GAP = 10.0
DOCK_HIDE_VISIBLE = 4.0
DOCK_HIDE_DELAY_MS = 360
DOCK_RUNNING_MS = 1800
DOCK_HOT_HEIGHT = 38.0
DOCK_MAG_STRENGTH = 0.48
DOCK_MIN_SCALE = 0.35

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000

if os.name == "nt":
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
else:  # pragma: no cover - 项目只发布 Windows 版本
    user32 = None


class _DockEntry:
    __slots__ = ("item", "name", "path", "args", "exe", "icon")

    def __init__(self, item: dict, path: str, exe: str | None):
        self.item = item
        self.path = path
        self.name = str(item.get("name") or os.path.basename(os.path.normpath(path)) or "应用")
        args = item.get("args") or []
        self.args = args.split() if isinstance(args, str) else list(args)
        self.exe = exe
        self.icon: QtGui.QPixmap | None = None


def _entry_exe(item: dict, path: str) -> str | None:
    explicit = str(item.get("exe") or "").strip()
    if explicit:
        return os.path.basename(expand(explicit)).lower() or None
    probe = path
    if probe:
        info = QtCore.QFileInfo(probe)
        try:
            if info.exists() and info.isSymLink():
                target = info.symLinkTarget()
                if target.lower().endswith(".exe"):
                    probe = target
        except Exception:  # noqa: BLE001
            pass
    if probe.lower().endswith(".exe"):
        return os.path.basename(probe).lower() or None
    return None


def _default_open(item: dict):
    from ..core.bg import launch

    args = item.get("args") or []
    if isinstance(args, str):
        args = args.split()
    launch(expand(item.get("path", "")), list(args))


class _DragGhost(QtWidgets.QWidget):
    """从 Dock 拖回桌面时跟随指针的小图标。"""

    def __init__(self, pixmap: QtGui.QPixmap | None, name: str):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.pixmap = pixmap
        self.name = name
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(78, 78)

    def paintEvent(self, e):
        p = painter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        r = QtCore.QRectF(self.rect()).adjusted(8, 8, -8, -8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 55))
        p.drawRoundedRect(r.translated(0, 3), 18, 18)
        p.setBrush(QtGui.QColor(32, 33, 38, 215))
        p.drawRoundedRect(r, 18, 18)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 52), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 18, 18)
        inner = r.adjusted(11, 11, -11, -11)
        if self.pixmap is not None and not self.pixmap.isNull():
            p.drawPixmap(inner.toRect(), self.pixmap)
        else:
            p.setPen(QtGui.QColor(255, 255, 255, 235))
            p.setFont(ui_font(22.0, W.Bold))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, (self.name or "?")[:1])
        p.end()


class Dock(QtWidgets.QWidget):
    """屏幕底部居中的液态玻璃快捷栏；支持拖入固定、拖回桌面和悬停放大。"""

    settings_requested = QtCore.Signal()
    items_changed = QtCore.Signal(int)
    launcher_changed = QtCore.Signal()
    apps_pinned = QtCore.Signal(int)
    notice = QtCore.Signal(str)

    def __init__(
        self,
        *,
        open_fn: Callable[[dict], None] | None = None,
        running_fn: Callable[[], set[str] | list[str]] | None = None,
        screen: QtGui.QScreen | None = None,
        cursor_fn: Callable[[], QtCore.QPoint] | None = None,
    ):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnBottomHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setWindowTitle("Tidisle 底部 Dock")
        self.setAccessibleName("底部 Dock")
        self.setAccessibleDescription("桌面底部的液态玻璃快捷栏，悬停放大图标，点击启动应用，可拖回桌面")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        self._open = open_fn or _default_open
        self._running_fn = running_fn or (lambda: set())
        self._cursor = cursor_fn or (lambda: QtGui.QCursor.pos())
        self._scr = screen or QtGui.QGuiApplication.primaryScreen()
        self._entries: list[_DockEntry] = []
        self._mag: list[Spring] = []
        self._hover_i = -1
        self._press_i = -1
        self._mouse_down = False
        self._drag_i = -1
        self._drag_ghost: _DragGhost | None = None
        self._press_global = QtCore.QPoint()
        self._press = Spring(0.0, 600.0, 0.62, 0.004)
        show_now = not self.auto_hide()
        self._reveal = Spring(
            1.0 if show_now else 0.0,
            *Motion.DOCK_REVEAL_SPRING,
            eps=0.002,
        )
        self._hide_since: float | None = None
        self._menu_open = False
        self._running: set[str] = set()
        self._running_at = 0.0
        self._last = time.perf_counter()
        self._icon_px = DOCK_ICON
        self._slot_px = DOCK_SLOT
        self._layout_scale = 1.0
        self._body_rect = QtCore.QRectF()
        self._win_origin = QtCore.QPoint(0, 0)
        self._anim = QtCore.QTimer(self)
        self._anim.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim.setInterval(Motion.FRAME_MS)
        self._anim.timeout.connect(self._tick)
        self._poll = QtCore.QTimer(self, interval=28, timeout=self._poll_cursor)
        self._bd_timer = QtCore.QTimer(self, interval=80, timeout=self._request_backdrop)
        self.backdrop = Backdrop()
        self.backdrop.ready.connect(self._on_backdrop)
        theme.changed.connect(self.update)
        self._connect_screen_events()
        app = QtGui.QGuiApplication.instance()
        if app is not None:
            try:
                app.screenRemoved.connect(self._on_screen_removed)
            except Exception:  # noqa: BLE001
                pass
        self._rebuild_entries()
        self._layout()

    # ------------------------------------------------------------------ 配置与屏幕
    def enabled(self) -> bool:
        return bool(cfg.get("dock.enabled", True))

    def auto_hide(self) -> bool:
        return bool(cfg.get("dock.auto_hide", True))

    @staticmethod
    def _cfg_ms(key: str, default: int) -> int:
        try:
            return max(0, int(cfg.get(key, default)))
        except (TypeError, ValueError):
            return int(default)

    def _hide_delay_ms(self) -> int:
        return self._cfg_ms("dock.hide_delay_ms", DOCK_HIDE_DELAY_MS)

    def _pick_screen(self, preferred=None):
        screens = list(QtGui.QGuiApplication.screens())
        name = str(cfg.get("dock.screen_name", "") or "")
        if name:
            for scr in screens:
                if scr.name() == name:
                    return scr
        if preferred is not None and preferred in screens:
            return preferred
        return QtGui.QGuiApplication.primaryScreen() or (screens[0] if screens else None)

    def _connect_screen_events(self):
        if self._scr is None:
            return
        for name in ("availableGeometryChanged", "geometryChanged"):
            sig = getattr(self._scr, name, None)
            if sig is not None:
                try:
                    sig.connect(self._on_screen_geometry_changed)
                except Exception:  # noqa: BLE001
                    pass

    def _disconnect_screen_events(self, scr):
        if scr is None:
            return
        for name in ("availableGeometryChanged", "geometryChanged"):
            sig = getattr(scr, name, None)
            if sig is not None:
                try:
                    sig.disconnect(self._on_screen_geometry_changed)
                except Exception:  # noqa: BLE001
                    pass

    def _switch_screen(self, screen):
        if screen is None or screen is self._scr:
            return
        self._disconnect_screen_events(self._scr)
        self._scr = screen
        self._connect_screen_events()

    def _on_screen_geometry_changed(self, *args):
        self._layout()
        if self.isVisible():
            self._request_backdrop(urgent=True)

    def _on_screen_removed(self, screen):
        if screen is not self._scr:
            return
        self._switch_screen(self._pick_screen(QtGui.QGuiApplication.primaryScreen()))
        self._layout()

    # ------------------------------------------------------------------ 内容与布局
    def _launcher_items(self) -> list[dict]:
        raw = cfg.get("launcher") or []
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict) and str(item.get("path") or "").strip()]

    def _rebuild_entries(self):
        self._abort_drag_out()
        self._set_hover(-1)
        self._entries = []
        self._mag = []
        self._press_i = -1
        self._press.snap(0.0)
        for item in self._launcher_items():
            path = expand(item.get("path", ""))
            entry = _DockEntry(item, path, _entry_exe(item, path))
            self._entries.append(entry)
            self._mag.append(Spring(1.0, 420.0, 0.76, 0.002))
            self._load_icon(entry)
        self.setAccessibleDescription(
            f"桌面底部的液态玻璃快捷栏，共 {len(self._entries)} 个固定应用；悬停放大，点击启动"
        )
        self.items_changed.emit(len(self._entries))

    def _load_icon(self, entry: _DockEntry):
        spec = str(entry.item.get("icon", "") or "")
        if spec.startswith("appx:"):
            def done(path: str):
                pm = file_icon(path, 128)
                if pm is None:
                    return
                try:
                    entry.icon = pm
                    self.update()
                except RuntimeError:
                    pass

            resolve_appx(spec, done)
            return
        entry.icon = launcher_pixmap(entry.item, 128, entry.path)

    def _layout(self):
        scr = self._scr
        if scr is None:
            return
        avail = scr.availableGeometry()
        n = len(self._entries)
        if n:
            max_inner = max(120.0, avail.width() - 2 * DOCK_SIDE_PAD - 80.0)
            scale = clamp(max_inner / (n * DOCK_SLOT), DOCK_MIN_SCALE, 1.0)
            self._layout_scale = scale
            self._slot_px = DOCK_SLOT * scale
            self._icon_px = DOCK_ICON * scale
            body_w = n * self._slot_px + 2 * DOCK_PAD_X * scale
        else:
            self._layout_scale = 1.0
            self._slot_px = 0.0
            self._icon_px = DOCK_ICON
            body_w = 184.0
        win_w = body_w + 2 * DOCK_SIDE_PAD
        win_h = DOCK_TOP_PAD + DOCK_BODY_H
        x = avail.x() + max(0, (avail.width() - win_w) // 2)
        bottom = avail.y() + avail.height() - DOCK_BOTTOM_GAP
        y = max(avail.y(), bottom - win_h)
        self._body_rect = QtCore.QRectF(DOCK_SIDE_PAD, DOCK_TOP_PAD, body_w, DOCK_BODY_H)
        if self.width() != win_w or self.height() != win_h:
            self.setFixedSize(int(win_w), int(win_h))
        if self.pos() != QtCore.QPoint(int(x), int(y)):
            self.move(int(x), int(y))
        self._win_origin = QtCore.QPoint(int(x), int(y))

    # ------------------------------------------------------------------ 显示控制
    def start(self):
        self.reload_config()

    def reload_config(self):
        chosen = self._pick_screen(self._scr)
        if chosen is not self._scr:
            self._switch_screen(chosen)
        self._rebuild_entries()
        self._layout()
        if not self.enabled():
            self.hide()
            self.update()
            return
        if not self.isVisible():
            self.show()
            self._apply_noactivate()
        if not self.auto_hide():
            self._hide_since = None
            if self._reveal.target < 0.5:
                self._reveal.to(1.0, *Motion.DOCK_REVEAL_SPRING)
        else:
            self._running_at = 0.0
            self._poll_cursor()
        self._request_backdrop(urgent=True)
        self._kick()
        self.update()

    def set_enabled(self, on: bool):
        cfg.set("dock.enabled", bool(on))
        self.reload_config()

    def set_auto_hide(self, on: bool):
        cfg.set("dock.auto_hide", bool(on))
        self._hide_since = None
        if not self.auto_hide():
            if self._reveal.target < 0.5:
                self._reveal.to(1.0, *Motion.DOCK_REVEAL_SPRING)
            self._running_at = 0.0
        else:
            self._running_at = 0.0
            self._poll_cursor()
        self._kick()
        self.update()

    def _apply_noactivate(self):
        if user32 is None:
            return
        try:
            hwnd = int(self.winId())
            ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 生命周期
    def showEvent(self, e):
        super().showEvent(e)
        self._apply_noactivate()
        self._win_origin = self.mapToGlobal(QtCore.QPoint(0, 0))
        self.backdrop.hwnd = int(self.winId())
        self.backdrop.self_exclude = True
        self.backdrop.start()
        self._poll.start()
        self._bd_timer.start()
        self._request_backdrop(urgent=True)
        self._poll_cursor()
        self._kick()

    def hideEvent(self, e):
        super().hideEvent(e)
        for timer in (self._anim, self._poll, self._bd_timer):
            timer.stop()
        self._hide_since = None
        self._menu_open = False
        self._mouse_down = False
        self._press_i = -1
        self._press.snap(0.0)
        self._abort_drag_out()

    def closeEvent(self, e):
        self._abort_drag_out()
        for timer in (self._anim, self._poll, self._bd_timer):
            timer.stop()
        self.backdrop.stop()
        super().closeEvent(e)

    # ------------------------------------------------------------------ 显示/悬停状态
    def _slide_offset(self) -> float:
        shown = clamp(self._reveal.x, 0.0, 1.0)
        return (1.0 - shown) * (DOCK_BODY_H - DOCK_HIDE_VISIBLE)

    def _visible_body(self) -> QtCore.QRectF:
        return self._body_rect.translated(0.0, self._slide_offset())

    def _hidden_handle(self) -> bool:
        return self.auto_hide() and self._reveal.x < 0.015

    def _stay_global(self) -> QtCore.QRectF:
        origin = QtCore.QPointF(self._win_origin)
        return QtCore.QRectF(
            origin.x() + DOCK_SIDE_PAD - 18.0,
            origin.y(),
            self._body_rect.width() + 36.0,
            self.height() + DOCK_BOTTOM_GAP,
        )

    def _hot_zone(self) -> QtCore.QRectF:
        if self._scr is None:
            return QtCore.QRectF()
        avail = self._scr.availableGeometry()
        width = max(160.0, self._body_rect.width() + 72.0)
        cx = avail.x() + avail.width() / 2.0
        bottom = avail.y() + avail.height()
        return QtCore.QRectF(cx - width / 2.0, bottom - DOCK_HOT_HEIGHT, width, DOCK_HOT_HEIGHT)

    def _hover_index_at(self, global_pos: QtCore.QPoint) -> int:
        if not self._entries or self._slot_px <= 0:
            return -1
        gp = QtCore.QPointF(global_pos)
        # 只把鼠标真正落在图标矩形内的图标算作悬停：上方名称提示、槽位间空隙和
        # Dock 背景都不算。放大后图标会互相覆盖，此时优先保持当前图标。
        hits = [i for i in range(len(self._entries)) if self._icon_rect_global(i).contains(gp)]
        if not hits:
            return -1
        if self._hover_i in hits:
            return self._hover_i

        def dist2(i: int) -> float:
            center = self._icon_center_global(i)
            return (center.x() - gp.x()) ** 2 + (center.y() - gp.y()) ** 2

        return min(hits, key=dist2)

    def _icon_center_global(self, index: int) -> QtCore.QPointF:
        body = self._visible_body()
        left = body.left() + DOCK_PAD_X * self._layout_scale
        cx = left + self._slot_px * (index + 0.5)
        cy = body.center().y()
        if 0 <= index < len(self._mag):
            scale = clamp(self._mag[index].x, 0.75, 1.7)
            cy -= max(0.0, scale - 1.0) * 18.0
        return QtCore.QPointF(self._win_origin.x() + cx, self._win_origin.y() + cy)

    def _icon_rect_global(self, index: int) -> QtCore.QRectF:
        center = self._icon_center_global(index)
        scale = 1.0
        if 0 <= index < len(self._mag):
            scale = clamp(self._mag[index].x, 0.75, 1.7)
        size = self._icon_px * scale
        return QtCore.QRectF(
            center.x() - size / 2.0,
            center.y() - size / 2.0,
            size,
            size,
        )

    def _set_hover(self, index: int):
        if index == self._hover_i:
            return
        self._hover_i = index
        for j, spring in enumerate(self._mag):
            target = 1.0 + DOCK_MAG_STRENGTH if index >= 0 and j == index else 1.0
            spring.to(target, *Motion.DOCK_MAG_SPRING)
        self._kick()
        self.update()

    def has_hovered_icon(self) -> bool:
        """教程用：鼠标当前是否指向某个 Dock 图标。"""
        return self._hover_i >= 0

    def tutorial_target_rect(self) -> QtCore.QRectF:
        """教程高亮：Dock 滑出时是本体，自动隐藏时是最底部的唤出区域。"""
        if self._scr is None or not self.enabled():
            return QtCore.QRectF()
        if self.isVisible() and self._reveal.x > 0.5:
            body = self._visible_body().translated(QtCore.QPointF(self._win_origin))
            return body.intersected(QtCore.QRectF(self._scr.geometry()))
        return QtCore.QRectF(self._hot_zone())

    def set_tutorial_raised(self, raised: bool):
        """仅教程期间临时提到最前，教程结束立刻放回桌面最底层。"""
        if user32 is None or not self.isVisible():
            return
        try:
            user32.SetWindowPos(
                int(self.winId()),
                ctypes.c_void_p(-1 if raised else 1),   # HWND_TOPMOST / HWND_BOTTOM
                0, 0, 0, 0,
                0x0001 | 0x0002 | 0x0010,                # NOSIZE | NOMOVE | NOACTIVATE
            )
        except Exception:  # noqa: BLE001
            pass

    def _refresh_running(self, force: bool = False):
        now = time.monotonic()
        if not force and now - self._running_at < DOCK_RUNNING_MS / 1000.0:
            return
        self._running_at = now
        try:
            values = self._running_fn() or ()
        except Exception:  # noqa: BLE001
            values = ()
        names = set()
        for value in values:
            text = str(value or "").strip()
            if text:
                names.add(os.path.basename(text).lower())
        if names != self._running:
            self._running = names
            self.update()

    def _poll_cursor(self):
        if not self.isVisible() or not self.enabled():
            self._set_hover(-1)
            self._hide_since = None
            return
        try:
            gp = self._cursor()
        except Exception:  # noqa: BLE001
            return
        now = time.monotonic()
        point = QtCore.QPointF(gp)
        if self.auto_hide():
            shown_target = self._reveal.target >= 0.5
            if shown_target:
                inside = (
                    self._stay_global().contains(point)
                    or self._hot_zone().contains(point)
                    or self._menu_open
                )
                if inside:
                    self._hide_since = None
                elif not self._mouse_down:
                    if self._hide_since is None:
                        self._hide_since = now
                    elif (now - self._hide_since) * 1000.0 >= self._hide_delay_ms():
                        self._hide_since = None
                        self._reveal.to(0.0, *Motion.DOCK_REVEAL_SPRING)
                        self._running_at = 0.0
                        self._kick()
            else:
                self._hide_since = None
                if self._hot_zone().contains(point):
                    self._reveal.to(1.0, *Motion.DOCK_REVEAL_SPRING)
                    self._running_at = 0.0
                    self._request_backdrop(urgent=True)
                    self._kick()
        else:
            self._hide_since = None
            if self._reveal.target < 0.5:
                self._reveal.to(1.0, *Motion.DOCK_REVEAL_SPRING)
                self._kick()
        if self._reveal.target >= 0.5 and self._reveal.x > 0.58:
            self._set_hover(self._hover_index_at(gp))
        else:
            self._set_hover(-1)
        if self._reveal.target >= 0.5:
            self._refresh_running()
        if self._drag_i >= 0:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if self._hover_i >= 0 else Qt.CursorShape.ArrowCursor
            )

    # ------------------------------------------------------------------ 交互
    def _activate(self, index: int):
        if not (0 <= index < len(self._entries)):
            return
        item = dict(self._entries[index].item)
        if not item.get("exe") and self._entries[index].exe:
            item["exe"] = self._entries[index].exe
        try:
            self._open(item)
        except Exception:  # noqa: BLE001
            import traceback

            traceback.print_exc()

    # ------------------------------------------------------------------ 拖回桌面
    def _discard_drag_ghost(self):
        ghost = self._drag_ghost
        self._drag_ghost = None
        if ghost is not None:
            ghost.hide()
            ghost.deleteLater()

    def _abort_drag_out(self):
        self._drag_i = -1
        self._discard_drag_ghost()

    def _move_drag_ghost(self, gp: QtCore.QPoint):
        ghost = self._drag_ghost
        if ghost is None:
            return
        x = gp.x() - ghost.width() // 2
        y = gp.y() - ghost.height() - 4
        scr = QtGui.QGuiApplication.screenAt(gp) or self._scr
        if scr is not None:
            avail = scr.availableGeometry()
            x = max(avail.left(), min(x, avail.right() - ghost.width() + 1))
            y = max(avail.top(), min(y, avail.bottom() - ghost.height() + 1))
        ghost.move(int(x), int(y))

    def _begin_drag_out(self, index: int, gp: QtCore.QPoint):
        if self._drag_i != -1 or not (0 <= index < len(self._entries)):
            return
        entry = self._entries[index]
        if not launcher.is_dock_library_item(entry.path):
            self._drag_i = -2          # 标记已越过阈值但不可拖出，避免重复检查
            self.notice.emit("只有从桌面移入 Dock 的应用可以拖回桌面")
            return
        self._drag_i = index
        self._set_hover(-1)
        self._discard_drag_ghost()
        ghost = _DragGhost(entry.icon, entry.name)
        self._drag_ghost = ghost
        self._move_drag_ghost(gp)
        ghost.show()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self._kick()

    def _finish_drag_out(self, gp: QtCore.QPoint):
        index = self._drag_i
        self._drag_i = -1
        self._press_i = -1
        self._mouse_down = False
        self._discard_drag_ghost()
        self._press.to(0.0, *Motion.PRESS_SPRING[:2])
        self._kick()
        self._poll_cursor()
        if not (0 <= index < len(self._entries)):
            return
        entry = self._entries[index]
        if not point_on_desktop(gp.x(), gp.y()):
            self.notice.emit("拖到桌面松手即可放回桌面")
            return
        try:
            launcher.return_to_desktop(entry.path)
        except Exception:  # noqa: BLE001
            self.notice.emit(f"未能移回桌面：{entry.name}")
            return
        self.reload_config()
        self.launcher_changed.emit()
        self.notice.emit(f"已将 {entry.name} 放回桌面")
        self._kick()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._poll_cursor()
            gp = e.globalPosition().toPoint()
            if self._reveal.x >= 0.78:
                index = self._hover_index_at(gp)
                if index >= 0:
                    self._mouse_down = True
                    self._press_i = index
                    self._press_global = gp
                    self._press.to(1.0, *Motion.PRESS_SPRING[:2])
                    self._kick()
                    e.accept()
                    return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        gp = e.globalPosition().toPoint()
        if self._mouse_down and self._press_i >= 0 and self._drag_i == -1:
            if (gp - self._press_global).manhattanLength() >= QtWidgets.QApplication.startDragDistance():
                self._begin_drag_out(self._press_i, gp)
        if self._drag_i >= 0:
            self._move_drag_ghost(gp)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()
            return
        self._poll_cursor()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        gp = e.globalPosition().toPoint()
        if e.button() == Qt.MouseButton.LeftButton and self._drag_i >= 0:
            self._finish_drag_out(gp)
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton and self._press_i >= 0:
            index = self._hover_index_at(gp)
            pressed = self._press_i
            self._press_i = -1
            self._drag_i = -1
            self._mouse_down = False
            self._press.to(0.0, *Motion.PRESS_SPRING[:2])
            self._kick()
            if index == pressed:
                self._activate(pressed)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def leaveEvent(self, e):
        self._set_hover(-1)
        super().leaveEvent(e)

    def contextMenuEvent(self, e):
        from .pages.system import styled_menu

        menu = styled_menu(self)
        index = self._hover_index_at(e.globalPos())
        if self._is_recycle_index(index):
            menu.addAction("打开回收站").triggered.connect(
                lambda _=False, i=index: self._activate(i)
            )
            menu.addAction("清空回收站…").triggered.connect(
                lambda _=False: QtCore.QTimer.singleShot(0, self._empty_recycle_bin)
            )
            menu.addSeparator()
        menu.addAction("Dock 设置…").triggered.connect(
            lambda _=False: self.settings_requested.emit()
        )
        auto = menu.addAction("自动隐藏")
        auto.setCheckable(True)
        auto.setChecked(self.auto_hide())
        auto.triggered.connect(self.set_auto_hide)
        menu.addSeparator()
        menu.addAction("隐藏底部 Dock").triggered.connect(
            lambda _=False: self.set_enabled(False)
        )
        self._menu_open = True
        menu.aboutToHide.connect(self._menu_closed)
        menu.popup(e.globalPos())
        e.accept()

    def _is_recycle_index(self, index: int) -> bool:
        if not (0 <= index < len(self._entries)):
            return False
        entry = self._entries[index]
        path = str(entry.path or "").strip().lower()
        return path == "shell:recyclebinfolder" or str(entry.item.get("icon", "")) == "builtin:recycle_bin"

    def _empty_recycle_bin(self, *, confirm: bool = True):
        if confirm:
            # Dock 是无焦点工具窗口，确认框单独作为置顶对话框，避免继承无焦点属性。
            box = QtWidgets.QMessageBox()
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            box.setWindowTitle("清空回收站")
            box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            box.setText("确定要永久清空回收站吗？")
            box.setInformativeText("清空后无法恢复。")
            clear = box.addButton("清空", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton("取消", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel)
            box.exec()
            if box.clickedButton() is not clear:
                return
        ok, error = recycle_bin.empty_recycle_bin(int(self.winId()), confirm=False)
        if ok:
            self.notice.emit("回收站已清空")
        else:
            self.notice.emit(f"未能清空回收站：{error}")

    def _menu_closed(self):
        self._menu_open = False
        self._hide_since = None
        self._poll_cursor()
        self._kick()

    # ------------------------------------------------------------------ 拖放固定应用
    @staticmethod
    def _local_drop_paths(mime) -> list[str]:
        if mime is None or not mime.hasUrls():
            return []
        paths: list[str] = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            local = url.toLocalFile()
            if local:
                paths.append(local)
        return paths

    @classmethod
    def _drag_paths(cls, mime) -> list[str]:
        return [path for path in cls._local_drop_paths(mime) if launcher.is_pinnable_app(path)]

    def _drop_recycle_at(self, e) -> bool:
        try:
            gp = self.mapToGlobal(e.position().toPoint())
            return self._is_recycle_index(self._hover_index_at(gp))
        except Exception:  # noqa: BLE001
            return False

    def _reveal_for_drag(self):
        if self.auto_hide() and self._reveal.target < 0.5:
            self._reveal.to(1.0, *Motion.DOCK_REVEAL_SPRING)
            self._running_at = 0.0
            self._request_backdrop(urgent=True)
            self._kick()

    def _accept_drag(self, e) -> bool:
        paths = self._local_drop_paths(e.mimeData())
        if not paths:
            e.ignore()
            return False
        if self._drop_recycle_at(e):
            actions = e.possibleActions()
            if actions & Qt.DropAction.MoveAction:
                e.setDropAction(Qt.DropAction.MoveAction)
            elif actions & Qt.DropAction.CopyAction:
                e.setDropAction(Qt.DropAction.CopyAction)
            else:
                e.ignore()
                return False
            e.accept()
            self._reveal_for_drag()
            return True
        apps = [path for path in paths if launcher.is_pinnable_app(path)]
        if not apps:
            # 自动隐藏时先接受拖入以触发 Dock 滑出；滑出后真正落在回收站图标上
            # 才会执行回收，其他位置松手仍然忽略。
            if self.auto_hide() and self._reveal.target < 0.5 and (
                e.possibleActions() & Qt.DropAction.CopyAction
            ):
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
                self._reveal_for_drag()
                return True
            e.ignore()
            return False
        # 非回收站区域：Dock 只固定启动项，绝不接受“移动”，否则 Explorer 可能删掉桌面源文件。
        if not (e.possibleActions() & Qt.DropAction.CopyAction):
            e.ignore()
            return False
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        self._reveal_for_drag()
        return True

    def dragEnterEvent(self, e):
        self._accept_drag(e)

    def dragMoveEvent(self, e):
        self._accept_drag(e)

    def dragLeaveEvent(self, e):
        e.accept()
        self._poll_cursor()

    def dropEvent(self, e):
        paths = self._local_drop_paths(e.mimeData())
        if not paths:
            e.ignore()
            return
        if self._drop_recycle_at(e):
            actions = e.possibleActions()
            if actions & Qt.DropAction.MoveAction:
                e.setDropAction(Qt.DropAction.MoveAction)
            elif actions & Qt.DropAction.CopyAction:
                e.setDropAction(Qt.DropAction.CopyAction)
            else:
                e.ignore()
                return
            e.accept()
            self._reveal.to(1.0, *Motion.DOCK_REVEAL_SPRING)
            count, error = recycle_bin.recycle_paths(paths)
            if error:
                self.notice.emit(f"未能移到回收站：{error}")
            else:
                self.notice.emit(f"已移到回收站：{count} 项")
            self._kick()
            return
        paths = [path for path in paths if launcher.is_pinnable_app(path)]
        if not paths:
            e.ignore()
            return
        if not (e.possibleActions() & Qt.DropAction.CopyAction):
            e.ignore()
            return
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        self._reveal.to(1.0, *Motion.DOCK_REVEAL_SPRING)
        try:
            result = launcher.pin_dropped(paths)
        except Exception as exc:  # noqa: BLE001
            self.notice.emit(f"未能固定应用：{exc}")
            self._kick()
            return
        if result.changed:
            self.reload_config()
            self.launcher_changed.emit()
            self.apps_pinned.emit(result.added + result.updated)
        elif not result.failed:
            self.notice.emit("这些应用已经在 Dock 中")
        if result.failed:
            names = "、".join(
                launcher.display_name(path) for path, _reason in result.failed[:2]
            )
            suffix = " 等" if len(result.failed) > 2 else ""
            self.notice.emit(f"未能移入 Dock：{names}{suffix}")
        self._kick()

    def _kick(self):
        if not self.isVisible():
            return
        if not self._anim.isActive():
            self._last = time.perf_counter()
            self._anim.start()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self._last)
        self._last = now
        self._reveal.step(dt)
        self._press.step(dt)
        for spring in self._mag:
            spring.step(dt)
        self.update()
        if (
            self._reveal.rest
            and self._press.rest
            and all(spring.rest for spring in self._mag)
        ):
            self._anim.stop()

    # ------------------------------------------------------------------ 绘制与毛玻璃
    def _request_backdrop(self, urgent: bool = False):
        if not self.isVisible() or self._scr is None:
            return
        if self._hidden_handle() and self._reveal.target < 0.5:
            # 隐藏时只画底部提示条，不需要玻璃底；真正滑出时再立即抓取。
            return
        self._win_origin = self.mapToGlobal(QtCore.QPoint(0, 0))
        grect = QtCore.QRect(self._win_origin, self.size()).adjusted(-80, -80, 80, 80)
        need = self.path_need().intersected(self._scr.geometry())
        if self._reveal.target > 0.5 or not self.auto_hide():
            interval = 1.0 / 24.0 if not self._reveal.rest else 0.25
        else:
            interval = 0.6
        covered = not need.isEmpty() and self.backdrop.covers(need)
        self.backdrop.request(
            self._scr,
            grect,
            interval,
            urgent=urgent or not covered,
        )

    def path_need(self) -> QtCore.QRect:
        if self._hidden_handle():
            handle = QtCore.QRectF(
                (self.width() - 48.0) / 2.0,
                self.height() - 4.0,
                48.0,
                4.0,
            )
            return handle.translated(QtCore.QPointF(self._win_origin)).toAlignedRect()
        return self._visible_body().translated(QtCore.QPointF(self._win_origin)).toAlignedRect()

    def _on_backdrop(self, changed: bool):
        if changed:
            self.update()

    def _paint_glass(self, p: QtGui.QPainter, path: QtGui.QPainterPath, rect: QtCore.QRectF):
        origin = QtCore.QPointF(self._win_origin)
        need = path.boundingRect().translated(origin).toAlignedRect()
        if self._scr is not None:
            need = need.intersected(self._scr.geometry())
        state = self.backdrop.state
        brush = None
        if state[0] is not None and state[1].contains(need):
            brush = self.backdrop.brush_for(state, self._win_origin)
        if brush is not None:
            p.fillPath(path, brush)
        else:
            fallback = (
                QtGui.QColor(34, 34, 40, 226)
                if theme.dark
                else QtGui.QColor(238, 240, 246, 226)
            )
            p.fillPath(path, fallback)
        p.fillPath(path, theme.tint_brush(rect))
        if theme.pal_name == "dark":
            p.fillPath(path, QtGui.QColor(0, 0, 0, 26))
        gloss = QtGui.QLinearGradient(0, rect.top(), 0, rect.bottom())
        gloss.setColorAt(0, QtGui.QColor(255, 255, 255, 40 if not theme.dark else 20))
        gloss.setColorAt(0.46, QtGui.QColor(255, 255, 255, 0))
        gloss.setColorAt(1, QtGui.QColor(255, 255, 255, 12))
        p.fillPath(path, gloss)
        p.strokePath(path, QtGui.QPen(theme.outline(), 1.5))
        rim = QtGui.QLinearGradient(0, rect.top(), 0, rect.bottom())
        rim.setColorAt(0, theme.rim_top())
        rim.setColorAt(1, theme.rim_bottom())
        p.strokePath(path, QtGui.QPen(QtGui.QBrush(rim), 1.0))

    def paintEvent(self, e):
        p = painter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        if self._hidden_handle():
            w = min(48.0, self.width() - 20.0)
            handle = QtCore.QRectF((self.width() - w) / 2.0, self.height() - 4.0, w, 4.0)
            p.setPen(Qt.PenStyle.NoPen)
            accent = QtGui.QColor(theme.accent)
            accent.setAlphaF(0.92)
            p.setBrush(accent)
            p.drawRoundedRect(handle, 2.0, 2.0)
            p.end()
            return
        body = self._visible_body()
        radius = min(30.0, body.height() / 2.0)
        path = QtGui.QPainterPath()
        path.addRoundedRect(body, radius, radius)
        # 柔和阴影：几层半透明描边
        sp = path.translated(0.0, 2.0)
        for width, alpha in ((18, 5), (10, 10), (4, 15)):
            p.strokePath(sp, QtGui.QPen(QtGui.QColor(0, 0, 0, alpha), width))
        self._paint_glass(p, path, body)

        n = len(self._entries)
        if n == 0:
            p.setFont(ui_font(12.0, W.Medium))
            p.setPen(theme.text2(0.9))
            p.drawText(body, Qt.AlignmentFlag.AlignCenter, "固定应用为空")
            p.end()
            return

        # 先画所有图标，悬停的图标最后画，保证放大时压在邻居上面。
        order = list(range(n))
        if 0 <= self._hover_i < n:
            order.remove(self._hover_i)
            order.append(self._hover_i)
        for index in order:
            self._paint_icon(p, body, index)
        for index, entry in enumerate(self._entries):
            if entry.exe and entry.exe in self._running:
                body_left = body.left() + DOCK_PAD_X * self._layout_scale
                dot_x = body_left + self._slot_px * (index + 0.5)
                dot_y = body.bottom() - 4.5
                dot_r = max(1.7, 2.2 * self._layout_scale)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.accent)
                p.drawEllipse(QtCore.QPointF(dot_x, dot_y), dot_r, dot_r)
        if 0 <= self._hover_i < n and self._reveal.x > 0.65:
            self._paint_tooltip(p, body, self._hover_i)
        p.end()

    def _paint_icon(self, p: QtGui.QPainter, body: QtCore.QRectF, index: int):
        entry = self._entries[index]
        body_left = body.left() + DOCK_PAD_X * self._layout_scale
        cx = body_left + self._slot_px * (index + 0.5)
        scale = 1.0
        if index < len(self._mag):
            scale = clamp(self._mag[index].x, 0.75, 1.7)
        if index == self._press_i:
            scale *= 1.0 - 0.075 * clamp(self._press.x, 0.0, 1.0)
        lift = max(0.0, scale - 1.0) * 18.0
        cy = body.center().y() - lift
        size = self._icon_px * scale
        if index == self._hover_i and self._reveal.x > 0.55:
            p.setPen(Qt.PenStyle.NoPen)
            hover = QtGui.QColor(theme.hover())
            hover.setAlphaF(min(1.0, hover.alphaF() + 0.02))
            p.setBrush(hover)
            well = QtCore.QRectF(cx - size * 0.60, cy - size * 0.60, size * 1.20, size * 1.20)
            p.drawRoundedRect(well, size * 0.27, size * 0.27)
        ir = QtCore.QRectF(cx - size / 2.0, cy - size / 2.0, size, size)
        if entry.icon is not None:
            p.drawPixmap(ir.toRect(), entry.icon)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.card(1.0))
            p.drawRoundedRect(ir, size * 0.24, size * 0.24)
            p.setFont(ui_font(max(10.0, self._icon_px * 0.38), W.Bold))
            p.setPen(theme.text(0.86))
            p.drawText(ir, Qt.AlignmentFlag.AlignCenter, entry.name[:1] or "?")

    def _paint_tooltip(self, p: QtGui.QPainter, body: QtCore.QRectF, index: int):
        name = self._entries[index].name
        font = ui_font(11.5, W.DemiBold)
        p.setFont(font)
        fm = QtGui.QFontMetrics(font)
        max_w = max(70.0, self.width() - 16.0)
        text = fm.elidedText(name, Qt.TextElideMode.ElideRight, int(max_w - 24.0))
        text_w = fm.horizontalAdvance(text)
        tip_w = max(42.0, text_w + 22.0)
        tip_h = 24.0
        cx = body.left() + DOCK_PAD_X * self._layout_scale + self._slot_px * (index + 0.5)
        tip_x = clamp(cx - tip_w / 2.0, 4.0, max(4.0, self.width() - tip_w - 4.0))
        tip_y = max(4.0, body.top() - 46.0)
        tip = QtCore.QRectF(tip_x, tip_y, tip_w, tip_h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 50))
        p.drawRoundedRect(tip.translated(0, 2.0), 12.0, 12.0)
        p.setBrush(QtGui.QColor(24, 24, 30, 225))
        p.drawRoundedRect(tip, 12.0, 12.0)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 36), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(tip, 12.0, 12.0)
        p.setPen(QtGui.QColor(255, 255, 255, 240))
        p.drawText(tip, Qt.AlignmentFlag.AlignCenter, text)
