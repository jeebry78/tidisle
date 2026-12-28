# -*- coding: utf-8 -*-
"""桌面卡片：桌面上常驻的液态玻璃小岛，悬停后展开成收纳卡片。

收起时是一个可见的圆角小胶囊，按住小岛或展开后的标题栏可以自由拖动，
位置按屏幕和相对坐标保存。窗口是一个透明分层窗口，形状由弹簧驱动，从小岛
长成圆角卡片；内容由普通 Qt 控件组成，但只在卡片完全展开后显示。卡片数据
来自 ``CardStore``，只保存文件/文件夹/快捷方式的路径引用，不会移动或删除原文件。
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import time
from ctypes import wintypes
from typing import Callable

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.config import cfg
from ..services.desktop_card import CardStore
from .anim import Spring, clamp, lerp, smooth
from .glass import Backdrop
from .motion import Motion, reduced_motion
from .theme import G, W, icon_font, theme, ui_font
from .widgets import Card, Hoverable, IconButton, Label, ScrollArea, Themed, painter

Qt = QtCore.Qt

CARD_W = 344
CARD_H = 388
SHADOW = 26
PILL_W, PILL_H = 156.0, 42.0
EDGE_MARGIN = 8
RADIUS = 24.0
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 16, 14, 12
GRID_COLS = 4
CELL_H = 88
ICON_PX = 46
DEFAULT_HOVER_MS = 110
DEFAULT_COLLAPSE_MS = 260

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000

if os.name == "nt":
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
else:  # pragma: no cover - 项目只发布 Windows 版本
    user32 = None

_icon_provider: QtWidgets.QFileIconProvider | None = None
_icon_cache: dict[tuple, QtGui.QPixmap | None] = {}
_HIDDEN_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".csv",
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".mp4", ".mkv", ".avi", ".mov",
    ".mp3", ".wav", ".flac", ".zip", ".rar", ".7z", ".exe", ".msi",
}


def _file_icon(path: str, size: int = ICON_PX) -> QtGui.QPixmap | None:
    global _icon_provider
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return None
    key = (os.path.normcase(path), mtime, size)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        if _icon_provider is None:
            _icon_provider = QtWidgets.QFileIconProvider()
        pm = _icon_provider.icon(QtCore.QFileInfo(path)).pixmap(size, size)
    except Exception:  # noqa: BLE001
        pm = QtGui.QPixmap()
    out = None if pm.isNull() else pm
    if len(_icon_cache) > 600:
        _icon_cache.clear()
    _icon_cache[key] = out
    return out


def _display_name(path: str) -> str:
    name = os.path.basename(os.path.normpath(path))
    if not name:
        name = path
    stem, ext = os.path.splitext(name)
    lower = ext.lower()
    hide = lower in (".lnk", ".url") or (lower in _HIDDEN_EXTENSIONS and not os.path.isdir(path))
    if hide and stem:
        return stem
    return name


class _EmptyState(Hoverable):
    """空卡片提示；整块可点击添加，拖放会落到窗口本身。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName("添加文件或文件夹")
        self.setAccessibleDescription("单击选择要添加到桌面卡片的文件或文件夹")
        self.setToolTip("单击添加文件或文件夹")
        self.setAcceptDrops(False)
        self.setMinimumHeight(120)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if r.width() < 20 or r.height() < 20:
            return
        hv = clamp(self._hover.x, 0.0, 1.0)
        pen = QtGui.QPen(theme.text3(0.34 + 0.22 * hv), 1.2, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(theme.card(0.30 + 0.18 * hv))
        p.drawRoundedRect(r, 14, 14)
        cx = r.center().x()
        cy = r.center().y() - 38
        circle = QtCore.QRectF(cx - 25, cy - 25, 50, 50)
        accent = QtGui.QColor(theme.accent)
        accent.setAlphaF(0.16 + 0.14 * hv)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawEllipse(circle)
        p.setPen(theme.accent)
        p.setFont(icon_font(22))
        p.drawText(circle, Qt.AlignmentFlag.AlignCenter, G.ADD)
        p.setPen(theme.text2(0.96 + 0.04 * hv))
        p.setFont(ui_font(12.5, W.DemiBold))
        p.drawText(
            QtCore.QRectF(r.left() + 8, cy + 34, r.width() - 16, 24),
            Qt.AlignmentFlag.AlignCenter,
            "把文件、文件夹或快捷方式拖到这里",
        )
        p.setPen(theme.text3(0.95))
        p.setFont(ui_font(10.8))
        p.drawText(
            QtCore.QRectF(r.left() + 8, cy + 60, r.width() - 16, 20),
            Qt.AlignmentFlag.AlignCenter,
            "只保存路径引用，不移动原文件",
        )
        p.end()


class _HeaderHandle(QtWidgets.QWidget, Themed):
    """卡片标题栏：自绘标题、数量和拖动点；按住可拖动整个卡片。"""

    def __init__(self, card: "DesktopCard", parent=None):
        super().__init__(parent)
        self.card = card
        self.title = "桌面卡片"
        self.count_text = "空"
        self._pressing = False
        self.setFixedHeight(32)
        self.setAcceptDrops(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("按住拖动卡片")
        self.setAccessibleName("拖动桌面卡片")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addStretch(1)
        self.add_btn = IconButton(G.ADD, 28, 13, "添加到桌面卡片", self)
        self.gear_btn = IconButton(G.GEAR, 28, 13, "打开桌面卡片设置", self)
        lay.addWidget(self.add_btn)
        lay.addWidget(self.gear_btn)
        self._hook_theme()

    def set_count(self, text: str):
        self.count_text = text or "空"
        self.setAccessibleName(f"拖动桌面卡片，{self.count_text}")
        self.setAccessibleDescription("按住可拖动桌面卡片；鼠标停在小岛上会展开卡片")
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        title_font = ui_font(15.5, W.Bold)
        title_fm = QtGui.QFontMetrics(title_font)
        title_w = title_fm.horizontalAdvance(self.title)
        p.setFont(title_font)
        p.setPen(theme.text())
        p.drawText(
            QtCore.QRectF(0, 0, title_w + 2, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.title,
        )
        count_font = ui_font(10.8)
        count_fm = QtGui.QFontMetrics(count_font)
        count_w = count_fm.horizontalAdvance(self.count_text)
        count_x = title_w + 4
        p.setFont(count_font)
        p.setPen(theme.text3())
        p.drawText(
            QtCore.QRectF(count_x, 0, count_w + 4, self.height() - 1),
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
            self.count_text,
        )
        # 6 个点提示可以按住拖动
        gx = count_x + count_w + 12
        cy = self.height() / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.text3(0.52))
        for col in (0, 1):
            for row in (-1, 0, 1):
                p.drawEllipse(QtCore.QPointF(gx + col * 4.0, cy + row * 4.0), 1.25, 1.25)
        p.end()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(e)
            return
        self._pressing = True
        self.card._drag_press(e.globalPosition().toPoint())
        e.accept()

    def mouseMoveEvent(self, e):
        if self._pressing and (e.buttons() & Qt.MouseButton.LeftButton):
            self.card._drag_move(e.globalPosition().toPoint())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pressing and e.button() == Qt.MouseButton.LeftButton:
            self._pressing = False
            self.card._drag_release()
            e.accept()
            return
        self._pressing = False
        super().mouseReleaseEvent(e)


class _CardItem(Hoverable):
    """网格里的一个文件条目。单击打开，可拖出（复制引用），右键更多操作。"""

    def __init__(self, path: str, card: "DesktopCard", parent=None):
        super().__init__(parent)
        self.path = path
        self.card = card
        self.display = _display_name(path)
        self.missing = not os.path.exists(path)
        self._icon = None if self.missing else _file_icon(path)
        self._drag_origin: QtCore.QPoint | None = None
        self._dragging = False
        self.setAcceptDrops(False)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setFixedHeight(CELL_H)
        self.setMinimumWidth(58)
        self.setAccessibleName(self.display)
        self.setAccessibleDescription(
            "文件不存在，无法打开" if self.missing else "单击打开，右键可复制路径或从卡片移除"
        )
        super().setToolTip(("文件不存在：\n" if self.missing else "") + path)
        self.setCursor(
            Qt.CursorShape.ArrowCursor if self.missing else Qt.CursorShape.PointingHandCursor
        )

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hv = clamp(self._hover.x, 0.0, 1.0)
        if hv > 0.01:
            col = theme.hover()
            col.setAlphaF(col.alphaF() * hv)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(r, 14, 14)
        press = clamp(self._press.x, 0.0, 1.0)
        if press > 0.01:
            col = theme.track()
            col.setAlphaF(col.alphaF() * 0.55 * press)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(r, 14, 14)

        ix = (self.width() - ICON_PX) / 2.0
        iy = 8.0
        if self.missing:
            rr = QtCore.QRectF(ix + 3, iy + 3, ICON_PX - 6, ICON_PX - 6)
            p.setPen(QtGui.QPen(theme.text3(0.48), 1.2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rr, 10, 10)
            p.setPen(theme.text3(0.80))
            p.setFont(ui_font(20, W.Bold, num=True))
            p.drawText(rr, Qt.AlignmentFlag.AlignCenter, "?")
        elif self._icon is not None:
            p.setOpacity(0.98)
            p.drawPixmap(QtCore.QPointF(ix, iy), self._icon)
            p.setOpacity(1.0)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.card(0.4))
            p.drawRoundedRect(QtCore.QRectF(ix + 3, iy + 3, ICON_PX - 6, ICON_PX - 6), 10, 10)

        p.setFont(ui_font(11.0, W.Medium))
        p.setPen(theme.text3() if self.missing else theme.text(0.95))
        fm = QtGui.QFontMetrics(p.font())
        title = fm.elidedText(self.display, Qt.TextElideMode.ElideMiddle, max(20, self.width() - 4))
        p.drawText(
            QtCore.QRectF(2, 58, self.width() - 4, 24),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            title,
        )
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = e.globalPosition().toPoint()
            self._dragging = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (
            (e.buttons() & Qt.MouseButton.LeftButton)
            and self._drag_origin is not None
            and not self._dragging
            and not self.missing
        ):
            distance = (e.globalPosition().toPoint() - self._drag_origin).manhattanLength()
            if distance >= QtWidgets.QApplication.startDragDistance():
                self._dragging = True
                self._start_drag()
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._dragging:
            self._dragging = False
            self._drag_origin = None
            self._press.to(0)
            self._kick()
            e.accept()
            return
        self._drag_origin = None
        super().mouseReleaseEvent(e)

    def _start_drag(self):
        drag = QtGui.QDrag(self)
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(self.path)])
        drag.setMimeData(mime)
        self.card.locks.add("drag")
        try:
            drag.exec(QtCore.Qt.DropAction.CopyAction)
        finally:
            self.card.locks.discard("drag")
            self.card._show_status("已拖出文件 · 原文件仍保留")
            self.card._kick()

    def contextMenuEvent(self, e):
        e.accept()
        self.card._show_item_menu(self, e.globalPos())


class DesktopCard(QtWidgets.QWidget):
    """桌面收纳卡片窗口。"""

    items_changed = QtCore.Signal(int)
    settings_requested = QtCore.Signal()

    def __init__(
        self,
        store: CardStore | None = None,
        *,
        screen: QtGui.QScreen | None = None,
        cursor_fn: Callable[[], QtCore.QPoint] | None = None,
    ):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setWindowTitle("Tidisle 桌面卡片")
        self.setAccessibleName("桌面卡片")
        self.setAccessibleDescription("桌面上的收纳小岛，悬停展开成卡片；只保存文件引用，不移动原文件")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self.store = store if store is not None else CardStore()
        self._cursor = cursor_fn or (lambda: QtGui.QCursor.pos())
        self._scr = self._pick_initial_screen(screen)
        self.edge = "right"
        self.pos_frac = 0.5
        self._anchor = self._load_anchor()
        self.expanded = False
        self._fs_hidden = False
        self._drag_active = False
        self._window_dragging = False
        self._drag_candidate = False
        self._drag_origin = QtCore.QPoint(0, 0)
        self._drag_start_origin = QtCore.QPoint(0, 0)
        self._last_drag_pos = QtCore.QPoint(0, 0)
        self._cursor_overridden = False
        self._hover_suppressed = False
        self._snapping = False
        self._snap_start_origin = QtCore.QPoint(0, 0)
        self._snap_final_anchor = QtCore.QPointF()
        self._snap_edge = "right"
        self._snap_pos = 0.5
        self._snap_normal = QtCore.QPointF()
        self._snap_tangent = QtCore.QPointF()
        self._snap_D_vec = QtCore.QPointF()
        self._snap_D_normal = 0.0
        self._snap_gap: Spring | None = None
        self._snap_along: Spring | None = None
        self._snap_squash = 0.0
        self._snap_content_transform: tuple | None = None
        self._hover_since: float | None = None
        self._out_since: float | None = None
        self._built_signature: tuple | None = None
        self._tiles: list[_CardItem] = []
        self._active_menu: QtWidgets.QMenu | None = None
        self._card_w, self._card_h = float(CARD_W), float(CARD_H)
        self._pill_local = QtCore.QRectF()
        self._card_local = QtCore.QRectF()
        self._pill_global = QtCore.QRectF()
        self._target_global = QtCore.QRectF()
        self._window_rect = QtCore.QRect()
        self._win_origin = QtCore.QPoint(0, 0)
        self._shape_rect = QtCore.QRectF()
        self.path = QtGui.QPainterPath()
        self.locks: set[str] = set()
        self._last = time.perf_counter()

        self._progress = Spring(0.0, *Motion.CARD_ENTER_SPRING, eps=0.0015)
        self._timer = QtCore.QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(Motion.FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self._poll = QtCore.QTimer(self, interval=25, timeout=self._poll_hover)
        self._bd_timer = QtCore.QTimer(self, interval=40, timeout=self._request_backdrop)
        self._status_timer = QtCore.QTimer(self, singleShot=True, interval=2600, timeout=self._reset_status)

        self.backdrop = Backdrop()
        self.backdrop.ready.connect(self._on_backdrop)
        self._build_content()
        self._relayout()
        self._rebuild_items()
        theme.changed.connect(self.update)
        self._connect_screen_events()
        app = QtGui.QGuiApplication.instance()
        if app is not None:
            try:
                app.screenRemoved.connect(self._on_screen_removed)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ 配置与屏幕
    @staticmethod
    def _cfg_ms(key: str, default: int) -> int:
        try:
            return max(0, int(cfg.get(key, default)))
        except (TypeError, ValueError):
            return int(default)

    def enabled(self) -> bool:
        return bool(cfg.get("desktop_card.enabled", True))

    def _pick_initial_screen(self, preferred):
        screens = list(QtGui.QGuiApplication.screens())
        name = str(cfg.get("desktop_card.screen_name", "") or "")
        if name:
            for scr in screens:
                if scr.name() == name:
                    return scr
        if preferred is not None:
            return preferred
        return QtGui.QGuiApplication.primaryScreen() or (screens[0] if screens else None)

    def _clamp_anchor(self, point: QtCore.QPointF, scr=None) -> QtCore.QPointF:
        scr = scr or self._scr
        if scr is None:
            return QtCore.QPointF(point)
        avail = scr.availableGeometry()
        lo_x, hi_x = avail.left() + PILL_W / 2.0, avail.right() + 1 - PILL_W / 2.0
        lo_y, hi_y = avail.top() + PILL_H / 2.0, avail.bottom() + 1 - PILL_H / 2.0
        x = avail.left() + avail.width() / 2.0 if lo_x > hi_x else clamp(point.x(), lo_x, hi_x)
        y = avail.top() + avail.height() / 2.0 if lo_y > hi_y else clamp(point.y(), lo_y, hi_y)
        return QtCore.QPointF(x, y)

    def _anchor_from_edge(self, edge: str, pos: float, scr=None) -> QtCore.QPointF:
        scr = scr or self._scr
        if scr is None:
            return QtCore.QPointF()
        avail = scr.availableGeometry()
        frac = clamp(float(pos), 0.0, 1.0)
        if edge in ("left", "right"):
            x = avail.left() + PILL_W / 2.0 if edge == "left" else avail.right() + 1 - PILL_W / 2.0
            y = avail.top() + frac * avail.height()
        else:
            y = avail.top() + PILL_H / 2.0 if edge == "top" else avail.bottom() + 1 - PILL_H / 2.0
            x = avail.left() + frac * avail.width()
        return self._clamp_anchor(QtCore.QPointF(x, y), scr)

    def _snap_anchor_to_edge(self, point: QtCore.QPointF, scr=None):
        """把浮动中的小岛吸到最近的工作区边缘，返回（坐标, 边, 沿边比例）。"""
        scr = scr or self._scr
        if scr is None:
            return QtCore.QPointF(point), self.edge, self.pos_frac
        avail = scr.availableGeometry()
        point = self._clamp_anchor(point, scr)
        left = point.x() - PILL_W / 2.0
        right = left + PILL_W
        top = point.y() - PILL_H / 2.0
        bottom = top + PILL_H
        gaps = {
            "top": top - avail.top(),
            "bottom": avail.bottom() + 1 - bottom,
            "left": left - avail.left(),
            "right": avail.right() + 1 - right,
        }
        # 横向胶囊贴在上下边更自然；左右边稍提高代价，但靠得很近时仍会吸附。
        weights = {"top": 1.0, "bottom": 1.0, "left": 1.35, "right": 1.35}
        edge = min(gaps, key=lambda key: gaps[key] * weights[key])
        if edge == "top":
            snapped = QtCore.QPointF(point.x(), avail.top() + PILL_H / 2.0)
        elif edge == "bottom":
            snapped = QtCore.QPointF(point.x(), avail.bottom() + 1 - PILL_H / 2.0)
        elif edge == "left":
            snapped = QtCore.QPointF(avail.left() + PILL_W / 2.0, point.y())
        else:
            snapped = QtCore.QPointF(avail.right() + 1 - PILL_W / 2.0, point.y())
        snapped = self._clamp_anchor(snapped, scr)
        if edge in ("left", "right"):
            pos = (snapped.y() - avail.top()) / max(1, avail.height())
        else:
            pos = (snapped.x() - avail.left()) / max(1, avail.width())
        return snapped, edge, clamp(pos, 0.0, 1.0)

    def _load_anchor(self) -> QtCore.QPointF:
        edge = cfg.get("desktop_card.edge", "right")
        if edge not in ("top", "bottom", "left", "right"):
            edge = "right"
        try:
            pos = float(cfg.get("desktop_card.pos", 0.5))
        except (TypeError, ValueError):
            pos = 0.5
        self.edge = edge
        self.pos_frac = clamp(pos, 0.0, 1.0)
        return self._anchor_from_edge(self.edge, self.pos_frac)

    def _connect_screen_events(self):
        if self._scr is None:
            return
        for signal_name in ("availableGeometryChanged", "geometryChanged"):
            signal = getattr(self._scr, signal_name, None)
            if signal is not None:
                try:
                    signal.connect(self._on_screen_geometry_changed)
                except Exception:  # noqa: BLE001
                    pass

    def _disconnect_screen_events(self, scr):
        if scr is None:
            return
        for signal_name in ("availableGeometryChanged", "geometryChanged"):
            signal = getattr(scr, signal_name, None)
            if signal is not None:
                try:
                    signal.disconnect(self._on_screen_geometry_changed)
                except Exception:  # noqa: BLE001
                    pass

    def _set_screen(self, screen) -> bool:
        if screen is None or screen is self._scr:
            return False
        self._disconnect_screen_events(self._scr)
        self._scr = screen
        self._connect_screen_events()
        return True

    def _on_screen_geometry_changed(self, *args):
        if self._window_dragging:
            return
        if self._snapping:
            self._cancel_window_drag()
        self._anchor = self._anchor_from_edge(self.edge, self.pos_frac)
        self._relayout()

    def _on_screen_removed(self, screen):
        if screen is not self._scr:
            return
        self._cancel_window_drag()
        self._set_screen(QtGui.QGuiApplication.primaryScreen())
        self._anchor = self._anchor_from_edge(self.edge, self.pos_frac)
        self._relayout()

    def _card_rect_for_anchor(self, anchor: QtCore.QPointF, scr=None):
        scr = scr or self._scr
        if scr is None:
            return QtCore.QRectF(), 0.0, 0.0
        avail = scr.availableGeometry()
        card_w = min(float(CARD_W), float(max(220, avail.width() - 2 * EDGE_MARGIN)))
        card_h = min(float(CARD_H), float(max(220, avail.height() - 2 * EDGE_MARGIN)))
        card_x = clamp(
            anchor.x() - card_w / 2.0,
            avail.left() + EDGE_MARGIN,
            avail.right() + 1 - EDGE_MARGIN - card_w,
        )
        card_y = clamp(
            anchor.y() - card_h / 2.0,
            avail.top() + EDGE_MARGIN,
            avail.bottom() + 1 - EDGE_MARGIN - card_h,
        )
        return QtCore.QRectF(card_x, card_y, card_w, card_h), card_w, card_h

    def _relayout(self):
        scr = self._scr
        if scr is None:
            return
        self._anchor = self._clamp_anchor(self._anchor, scr)
        anchor = self._anchor
        target, card_w, card_h = self._card_rect_for_anchor(anchor, scr)
        self._card_w, self._card_h = card_w, card_h
        pill = QtCore.QRectF(
            anchor.x() - PILL_W / 2.0,
            anchor.y() - PILL_H / 2.0,
            PILL_W,
            PILL_H,
        )
        union = target.united(pill).adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW).toAlignedRect()
        self._pill_global = QtCore.QRectF(pill)
        self._target_global = QtCore.QRectF(target)
        self._window_rect = QtCore.QRect(union)
        offset = QtCore.QPointF(union.topLeft())
        self._pill_local = pill.translated(-offset)
        self._card_local = target.translated(-offset)
        self._win_origin = union.topLeft()
        if self.width() != union.width() or self.height() != union.height():
            self.setFixedSize(union.size())
        if self.pos() != union.topLeft():
            self.move(union.topLeft())
        self._update_shape()
        self._content.setGeometry(self._content_rect())
        if self.isVisible():
            self._request_backdrop(urgent=True)

    def _content_rect(self) -> QtCore.QRect:
        rect = self._card_local.adjusted(
            MARGIN_X, MARGIN_TOP, -MARGIN_X, -MARGIN_BOTTOM
        )
        return rect.toAlignedRect()

    def _save_anchor_config(self):
        if self._scr is None:
            return
        screens = list(QtGui.QGuiApplication.screens())
        try:
            index = screens.index(self._scr)
        except ValueError:
            index = 0
        cfg.set("desktop_card.screen_name", self._scr.name(), save=False)
        cfg.set("desktop_card.screen", index, save=False)
        cfg.set("desktop_card.edge", self.edge, save=False)
        cfg.set("desktop_card.pos", round(clamp(self.pos_frac, 0.0, 1.0), 6), save=False)
        try:
            cfg.save()
        except OSError:
            pass

    def reset_position(self):
        """把卡片吸附到当前显示器右侧中央并保存。"""
        self._cancel_window_drag()
        self.edge = "right"
        self.pos_frac = 0.5
        self._anchor = self._anchor_from_edge(self.edge, self.pos_frac)
        self._relayout()
        self._save_anchor_config()
        self.update()

    # ------------------------------------------------------------------ 界面搭建
    def _build_content(self):
        self._content = QtWidgets.QWidget(self)
        self._content.setAcceptDrops(False)
        root = QtWidgets.QVBoxLayout(self._content)
        root.setContentsMargins(MARGIN_X, MARGIN_TOP, MARGIN_X, MARGIN_BOTTOM)
        root.setSpacing(8)

        self._header = _HeaderHandle(self, self._content)
        self._add_btn = self._header.add_btn
        self._add_btn.clicked.connect(self._show_add_menu)
        self._gear_btn = self._header.gear_btn
        self._gear_btn.clicked.connect(lambda: self.settings_requested.emit())
        root.addWidget(self._header)

        self._panel = Card(self._content, radius=18, alpha=0.55)
        self._panel.setAcceptDrops(False)
        panel_lay = QtWidgets.QVBoxLayout(self._panel)
        panel_lay.setContentsMargins(6, 6, 6, 6)
        panel_lay.setSpacing(0)
        self._scroll = ScrollArea(self._panel)
        self._scroll.setAcceptDrops(False)
        self._scroll.viewport().setAcceptDrops(False)
        self._scroll.inner.setAcceptDrops(False)
        self._scroll.setAccessibleName("卡片项目")
        self._grid_layout = QtWidgets.QGridLayout(self._scroll.inner)
        self._grid_layout.setContentsMargins(0, 0, 0, 0)
        self._grid_layout.setHorizontalSpacing(6)
        self._grid_layout.setVerticalSpacing(6)
        for column in range(GRID_COLS):
            self._grid_layout.setColumnStretch(column, 1)
        self._empty = _EmptyState(self._panel)
        self._empty.clicked.connect(self._show_add_menu)
        panel_lay.addWidget(self._scroll, 1)
        panel_lay.addWidget(self._empty, 1)
        root.addWidget(self._panel, 1)

        self._status = Label("", 10.5, W.Normal, level=3, parent=self._content)
        self._status.setMinimumWidth(1)
        self._status.setAccessibleName("卡片提示")
        root.addWidget(self._status)
        self._content.hide()

    def _rebuild_items(self):
        items = list(self.store.items)
        self._built_signature = tuple((p, os.path.exists(p)) for p in items)
        while self._grid_layout.count():
            layout_item = self._grid_layout.takeAt(0)
            widget = layout_item.widget()
            if widget is not None:
                widget.deleteLater()
        for row in range(64):
            self._grid_layout.setRowStretch(row, 0)
        self._tiles = []
        for index, path in enumerate(items):
            tile = _CardItem(path, self, self._scroll.inner)
            tile.clicked.connect(lambda p=path: self._open_path(p))
            self._grid_layout.addWidget(tile, index // GRID_COLS, index % GRID_COLS)
            self._tiles.append(tile)
        rows = (len(items) + GRID_COLS - 1) // GRID_COLS
        self._grid_layout.setRowStretch(rows, 1)
        self._scroll.setVisible(bool(items))
        self._empty.setVisible(not items)
        self._refresh_chrome()
        self._status.setText(self._default_hint())

    def _count_string(self) -> str:
        return f"{len(self.store.items)} 项" if self.store.items else "空"

    def _refresh_chrome(self):
        text = self._count_string()
        self._header.set_count(text)
        self.setToolTip(f"桌面卡片 · {text}\n按住拖动，悬停展开")

    def _default_hint(self) -> str:
        if self.store.items:
            return "拖入添加 · 单击打开 · 右键更多"
        return "点击空白区域或右上角 + 添加文件或文件夹"

    def _ensure_items_current(self):
        signature = tuple((p, os.path.exists(p)) for p in self.store.items)
        if signature != self._built_signature:
            self._rebuild_items()

    # ------------------------------------------------------------------ 形状、绘制
    def _update_shape(self):
        if self._pill_local.isEmpty() or self._card_local.isEmpty():
            return
        p = clamp(self._progress.x, 0.0, 1.2)
        a, b = self._pill_local, self._card_local
        rect = QtCore.QRectF(
            lerp(a.x(), b.x(), p),
            lerp(a.y(), b.y(), p),
            lerp(a.width(), b.width(), p),
            lerp(a.height(), b.height(), p),
        )
        self._snap_content_transform = None
        if (
            self._snapping
            and self._snap_squash > 0.01
            and not self.expanded
            and p < 0.05
        ):
            squash = min(22.0, max(0.0, self._snap_squash))
            edge = self._snap_edge
            if edge in ("left", "right"):
                nw = max(rect.width() * 0.68, rect.width() - squash)
                nh = rect.height() + squash * 0.55
                x = rect.right() - nw if edge == "right" else rect.left()
                y = rect.center().y() - nh / 2.0
                ax = rect.right() if edge == "right" else rect.left()
                ay = rect.center().y()
            else:
                nh = max(rect.height() * 0.55, rect.height() - squash * 0.6)
                nw = rect.width() + squash * 0.9
                x = rect.center().x() - nw / 2.0
                y = rect.bottom() - nh if edge == "bottom" else rect.top()
                ax = rect.center().x()
                ay = rect.bottom() if edge == "bottom" else rect.top()
            self._snap_content_transform = (
                nw / max(1.0, rect.width()),
                nh / max(1.0, rect.height()),
                ax,
                ay,
            )
            rect = QtCore.QRectF(x, y, nw, nh)
        radius = lerp(PILL_H / 2.0, RADIUS, smooth(clamp(p, 0.0, 1.0)))
        radius = min(radius, rect.width() / 2.0, rect.height() / 2.0)
        self._shape_rect = rect
        self.path = QtGui.QPainterPath()
        self.path.addRoundedRect(rect, radius, radius)

    def _inside(self, gp: QtCore.QPoint) -> bool:
        gf = QtCore.QPointF(gp)
        if self.expanded or self._progress.x > 0.02:
            return self._target_global.adjusted(-8, -8, 8, 8).contains(gf)
        return self._pill_global.adjusted(-10, -10, 10, 10).contains(gf)

    def paintEvent(self, e):
        if self.path.isEmpty():
            return
        p = painter(self)
        path = self.path
        lift = 1.0 if not self._window_dragging else 1.35
        sp = path.translated(0, 2.0 if not self._window_dragging else 3.0)
        for width, alpha in ((18, 5), (10, 9), (4, 14)):
            p.strokePath(sp, QtGui.QPen(QtGui.QColor(0, 0, 0, int(alpha * lift)), width))

        need = path.boundingRect().translated(QtCore.QPointF(self._win_origin)).toAlignedRect()
        state = self.backdrop.state
        brush = None
        if state[0] is not None and state[1].contains(need):
            brush = self.backdrop.brush_for(state, self._win_origin)
        if brush is not None:
            p.fillPath(path, brush)
        else:
            fallback = (
                QtGui.QColor(36, 36, 42, 232)
                if theme.dark
                else QtGui.QColor(239, 241, 246, 232)
            )
            p.fillPath(path, fallback)
        p.fillPath(path, theme.tint_brush(self._shape_rect))
        if theme.pal_name == "dark":
            p.fillPath(path, QtGui.QColor(0, 0, 0, 30))
        bb = self._shape_rect
        gloss = QtGui.QLinearGradient(0, bb.top(), 0, bb.bottom())
        gloss.setColorAt(0, QtGui.QColor(255, 255, 255, 40 if not theme.dark else 20))
        gloss.setColorAt(0.45, QtGui.QColor(255, 255, 255, 0))
        gloss.setColorAt(1, QtGui.QColor(255, 255, 255, 10))
        p.fillPath(path, gloss)
        p.strokePath(path, QtGui.QPen(theme.outline(), 1.6))
        rim = QtGui.QLinearGradient(0, bb.top(), 0, bb.bottom())
        rim.setColorAt(0, theme.rim_top())
        rim.setColorAt(1, theme.rim_bottom())
        p.strokePath(path, QtGui.QPen(QtGui.QBrush(rim), 1.0))
        if self._drag_active:
            accent = QtGui.QColor(theme.accent)
            accent.setAlphaF(0.9)
            p.strokePath(path, QtGui.QPen(accent, 2.0))
        pp = clamp(self._progress.x, 0.0, 1.0)
        if pp < 0.60 and not self._content.isVisible():
            pill_alpha = 1.0 - smooth(clamp(pp / 0.55, 0.0, 1.0))
            self._paint_pill_content(p, pill_alpha)
        p.end()

    def _paint_pill_content(self, p: QtGui.QPainter, alpha: float):
        if alpha <= 0.01:
            return
        rect = self._pill_local
        if rect.isEmpty():
            return
        p.save()
        p.setOpacity(max(0.0, min(1.0, alpha)))
        p.setClipPath(self.path)
        transform = self._snap_content_transform
        if transform is not None:
            sx, sy, ax, ay = transform
            p.translate(ax, ay)
            p.scale(max(0.01, sx), max(0.01, sy))
            p.translate(-ax, -ay)
        cy = rect.center().y()
        x = rect.left() + 13.0
        p.setFont(icon_font(17))
        p.setPen(theme.accent)
        p.drawText(
            QtCore.QRectF(x, rect.top(), 20, rect.height()),
            Qt.AlignmentFlag.AlignCenter,
            G.FOLDER,
        )
        x += 21.0
        title_font = ui_font(12.2, W.DemiBold)
        title_w = QtGui.QFontMetrics(title_font).horizontalAdvance("桌面卡片")
        p.setFont(title_font)
        p.setPen(theme.text(0.96))
        p.drawText(
            QtCore.QRectF(x, rect.top(), title_w + 2, rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            "桌面卡片",
        )
        x += title_w + 6.0
        count_text = self._count_string()
        count_font = ui_font(10.4)
        count_w = QtGui.QFontMetrics(count_font).horizontalAdvance(count_text)
        p.setFont(count_font)
        p.setPen(theme.text3(0.95))
        p.drawText(
            QtCore.QRectF(x, rect.top(), count_w + 2, rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            count_text,
        )
        gx = rect.right() - 14.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.text3(0.5))
        for col in (0, 1):
            for row in (-1, 0, 1):
                p.drawEllipse(QtCore.QPointF(gx + col * 4.0, cy + row * 4.5), 1.35, 1.35)
        p.restore()

    # ------------------------------------------------------------------ 动画与悬停
    def _kick(self):
        if not self.isVisible():
            return
        if not self._timer.isActive():
            self._last = time.perf_counter()
            self._timer.start()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self._last)
        self._last = now
        self._progress.step(dt)
        if self._snapping:
            self._step_snap(dt)
        self._update_shape()
        ready = self.expanded and not self._content.isVisible() and (
            self._progress.x >= 1.0
            or (self._progress.rest and self._progress.target >= 1.0)
        )
        if ready:
            self._ensure_items_current()
            self._content.show()
            self._content.raise_()
        self.update()
        if self._progress.rest and not self._snapping:
            self._timer.stop()

    # ------------------------------------------------------------------ 吸附回弹
    def _start_snap(self, delta: QtCore.QPointF, edge: str, final_anchor: QtCore.QPointF, pos: float):
        normal_map = {
            "right": (1.0, 0.0),
            "left": (-1.0, 0.0),
            "bottom": (0.0, 1.0),
            "top": (0.0, -1.0),
        }
        nx, ny = normal_map.get(edge, (1.0, 0.0))
        self._snap_normal = QtCore.QPointF(nx, ny)
        self._snap_tangent = QtCore.QPointF(-ny, nx)
        self._snap_D_vec = QtCore.QPointF(delta)
        self._snap_D_normal = delta.x() * nx + delta.y() * ny
        along = delta.x() * (-ny) + delta.y() * nx
        self._snap_edge = edge
        self._snap_pos = pos
        self._snap_final_anchor = QtCore.QPointF(final_anchor)
        self._snap_start_origin = QtCore.QPoint(self.pos())
        self._snap_squash = 0.0
        self._snap_content_transform = None
        self._snap_gap = Spring(self._snap_D_normal, *Motion.CARD_SNAP_GAP_SPRING, eps=0.6)
        self._snap_along = Spring(along, *Motion.CARD_SNAP_ALONG_SPRING, eps=0.6)
        self._snap_gap.to(0.0, *Motion.CARD_SNAP_GAP_SPRING)
        self._snap_along.to(0.0, *Motion.CARD_SNAP_ALONG_SPRING)
        self._snapping = True
        self.locks.add("snap")
        self._hover_suppressed = True
        self._kick()

    def _step_snap(self, dt: float):
        if self._snap_gap is None or self._snap_along is None:
            self._finish_snap_now()
            return
        self._snap_gap.step(dt)
        self._snap_along.step(dt)
        gap = self._snap_gap.x
        along = self._snap_along.x
        if self._snap_D_normal > 0 and gap < 0:
            gap_disp = 0.0
            self._snap_squash = min(22.0, -gap)
        else:
            gap_disp = gap
            self._snap_squash = 0.0
        shift_x = (
            self._snap_D_vec.x()
            - self._snap_normal.x() * gap_disp
            - self._snap_tangent.x() * along
        )
        shift_y = (
            self._snap_D_vec.y()
            - self._snap_normal.y() * gap_disp
            - self._snap_tangent.y() * along
        )
        origin = self._snap_start_origin + QtCore.QPoint(round(shift_x), round(shift_y))
        if origin != self.pos():
            self.move(origin)
        self._sync_global_rects()
        self._request_backdrop()
        if self._snap_gap.rest and self._snap_along.rest:
            self._finish_snap_now()

    def _finish_snap_now(self):
        if not self._snapping:
            return
        self._snapping = False
        self._snap_squash = 0.0
        self._snap_content_transform = None
        self.locks.discard("snap")
        self._anchor = QtCore.QPointF(self._snap_final_anchor)
        self.edge = self._snap_edge
        self.pos_frac = self._snap_pos
        self._hover_suppressed = True
        self._relayout()
        self.setCursor(Qt.CursorShape.ArrowCursor if self.expanded else Qt.CursorShape.OpenHandCursor)
        self.update()

    @staticmethod
    def _left_button_down() -> bool:
        if user32 is not None:
            try:
                return bool(user32.GetAsyncKeyState(0x01) & 0x8000)
            except Exception:  # noqa: BLE001
                pass
        return bool(QtWidgets.QApplication.mouseButtons() & Qt.MouseButton.LeftButton)

    def _poll_hover(self):
        if not self.isVisible() or self._fs_hidden or not self.enabled():
            self._hover_since = self._out_since = None
            return
        try:
            gp = self._cursor()
        except Exception:  # noqa: BLE001
            return
        inside = self._inside(gp)
        now = time.monotonic()
        if not inside:
            self._hover_suppressed = False
        if inside:
            self._out_since = None
            if not self.expanded:
                if (
                    self._hover_suppressed
                    or self._window_dragging
                    or self._drag_candidate
                    or self.locks
                    or self._left_button_down()
                ):
                    self._hover_since = None
                    return
                if self._hover_since is None:
                    self._hover_since = now
                elif (now - self._hover_since) * 1000.0 >= self._cfg_ms(
                    "desktop_card.hover_expand_ms", DEFAULT_HOVER_MS
                ):
                    self._hover_since = None
                    self.expand()
        else:
            self._hover_since = None
            if self.expanded:
                if self.locks or self._window_dragging:
                    self._out_since = None
                    return
                if self._out_since is None:
                    self._out_since = now
                elif (now - self._out_since) * 1000.0 >= self._cfg_ms(
                    "desktop_card.collapse_delay_ms", DEFAULT_COLLAPSE_MS
                ):
                    self._out_since = None
                    self.collapse()

    def expand(self):
        if self._fs_hidden or not self.enabled() or self._window_dragging:
            return
        if self.expanded:
            self._kick()
            return
        self.expanded = True
        self._out_since = None
        self._status.setText(self._default_hint())
        self._progress.to(1.0, *Motion.CARD_ENTER_SPRING)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._request_backdrop(urgent=True)
        self._kick()

    def collapse(self):
        if not self.expanded:
            return
        self.expanded = False
        self._hover_since = None
        self._out_since = None
        self._progress.to(0.0, *Motion.CARD_EXIT_SPRING)
        self._content.hide()
        self._status_timer.stop()
        self._status.setText(self._default_hint())
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._kick()

    def _reset_status(self):
        if self._drag_active:
            return
        self._status.setText(self._default_hint())

    def _show_status(self, text: str, ms: int = 2600):
        self._status.setText(text)
        self._status_timer.start(max(600, int(ms)))

    # ------------------------------------------------------------------ 背景截图
    def _request_backdrop(self, urgent: bool = False):
        if not self.isVisible() or self._fs_hidden or self._scr is None:
            return
        self._win_origin = self.mapToGlobal(QtCore.QPoint(0, 0))
        grect = QtCore.QRect(self._win_origin, self.size()).adjusted(-120, -120, 120, 120)
        need = self.path.boundingRect().translated(QtCore.QPointF(self._win_origin)).toAlignedRect()
        if self._window_dragging or self._snapping or not self._progress.rest:
            interval = 1.0 / 30.0
        elif self.expanded:
            try:
                fps = max(2.0, float(cfg.get("island.blur_fps", 8) or 8))
            except (TypeError, ValueError):
                fps = 8.0
            interval = 1.0 / fps
        else:
            interval = 1.0 / 2.0
        covered = not need.isEmpty() and self.backdrop.covers(need)
        self.backdrop.request(
            self._scr,
            grect,
            interval,
            urgent=urgent or not covered,
        )

    def _on_backdrop(self, changed: bool):
        if changed and self.isVisible():
            self.update()

    # ------------------------------------------------------------------ 生命周期
    def start(self):
        self._relayout()
        if self.enabled():
            self.show()
            self._apply_noactivate()

    def _apply_noactivate(self):
        if user32 is None:
            return
        try:
            hwnd = int(self.winId())
            ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE)
        except Exception:  # noqa: BLE001
            pass

    def _set_activatable(self, on: bool):
        if user32 is None:
            return
        try:
            hwnd = int(self.winId())
            ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            if on:
                user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE)
                self.activateWindow()
            else:
                user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE)
        except Exception:  # noqa: BLE001
            pass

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
        self.setCursor(Qt.CursorShape.ArrowCursor if self.expanded else Qt.CursorShape.OpenHandCursor)
        self._kick()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._cancel_window_drag()
        for timer in (self._timer, self._poll, self._bd_timer, self._status_timer):
            timer.stop()
        self._drag_active = False
        self.locks.clear()
        self.expanded = False
        self._hover_suppressed = False
        self._hover_since = self._out_since = None
        self._progress.snap(0.0)
        self._content.hide()
        self._anchor = self._anchor_from_edge(self.edge, self.pos_frac)
        self._relayout()
        self._update_shape()
        self.update()

    def closeEvent(self, e):
        self._cancel_window_drag()
        for timer in (self._timer, self._poll, self._bd_timer, self._status_timer):
            timer.stop()
        self.backdrop.stop()
        super().closeEvent(e)

    def set_enabled(self, on: bool):
        cfg.set("desktop_card.enabled", bool(on))
        if on:
            if not self._fs_hidden:
                self._relayout()
                self.show()
                self._apply_noactivate()
        else:
            self.collapse()
            self.hide()

    def set_fullscreen_hidden(self, hidden: bool):
        if hidden == self._fs_hidden:
            return
        self._fs_hidden = bool(hidden)
        if hidden:
            self.collapse()
            self.hide()
        elif self.enabled():
            self.show()
            self._kick()

    # ------------------------------------------------------------------ 自由拖动
    def _can_start_window_drag(self, global_pos: QtCore.QPoint) -> bool:
        if self._fs_hidden or not self.enabled():
            return False
        if self._drag_active or any(lock in self.locks for lock in ("dialog", "menu", "drag", "snap")):
            return False
        local = QtCore.QPointF(self.mapFromGlobal(global_pos))
        return self.path.contains(local)

    def _drag_press(self, global_pos: QtCore.QPoint):
        if self._window_dragging or self._drag_candidate:
            return
        if not self._can_start_window_drag(global_pos):
            return
        self._drag_candidate = True
        self._drag_origin = QtCore.QPoint(global_pos)
        self._last_drag_pos = QtCore.QPoint(global_pos)
        self._drag_start_origin = QtCore.QPoint(self.pos())
        self._hover_since = self._out_since = None

    def _begin_window_drag(self):
        self._window_dragging = True
        self._hover_suppressed = True
        self.locks.add("window")
        if not self._cursor_overridden:
            QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.ClosedHandCursor)
            self._cursor_overridden = True
        self._hover_since = self._out_since = None

    def _sync_global_rects(self):
        self._win_origin = QtCore.QPoint(self.pos())
        origin = QtCore.QPointF(self._win_origin)
        self._pill_global = self._pill_local.translated(origin)
        self._target_global = self._card_local.translated(origin)
        self._anchor = self._pill_global.center()

    def _drag_move(self, global_pos: QtCore.QPoint):
        if not self._drag_candidate:
            return
        self._last_drag_pos = QtCore.QPoint(global_pos)
        delta = global_pos - self._drag_origin
        if not self._window_dragging:
            threshold = max(4, QtWidgets.QApplication.startDragDistance())
            if delta.manhattanLength() < threshold:
                return
            self._begin_window_drag()
        target = self._drag_start_origin + delta
        if target != self.pos():
            self.move(target)
        self._sync_global_rects()
        screen = QtGui.QGuiApplication.screenAt(global_pos)
        if screen is not None and screen is not self._scr:
            self._set_screen(screen)
        self._request_backdrop()

    def _finish_window_drag(self):
        expanded = self.expanded
        screen = QtGui.QGuiApplication.screenAt(self._last_drag_pos)
        if screen is not None:
            self._set_screen(screen)
        candidate = self._target_global.center() if expanded else self._anchor
        final_anchor, edge, pos = self._snap_anchor_to_edge(candidate, self._scr)
        self.edge = edge
        self.pos_frac = pos
        self._window_dragging = False
        self._save_anchor_config()
        self._hover_suppressed = True
        self.setCursor(Qt.CursorShape.ArrowCursor if expanded else Qt.CursorShape.OpenHandCursor)
        if expanded:
            final_target, final_w, final_h = self._card_rect_for_anchor(final_anchor, self._scr)
            size_changed = (
                abs(final_w - self._card_w) > 0.5 or abs(final_h - self._card_h) > 0.5
            )
            current_ref = self._target_global.center()
            final_ref = final_target.center()
        else:
            size_changed = False
            current_ref = self._anchor
            final_ref = final_anchor
        delta = final_ref - current_ref
        if reduced_motion() or size_changed or (abs(delta.x()) + abs(delta.y())) < 0.75:
            self._anchor = final_anchor
            self._relayout()
            return
        self._start_snap(delta, edge, final_anchor, pos)

    def _drag_release(self):
        if not self._drag_candidate and not self._window_dragging:
            return
        started = self._window_dragging
        self._drag_candidate = False
        self._drag_origin = QtCore.QPoint(0, 0)
        if started:
            self._finish_window_drag()
        if self._cursor_overridden:
            QtWidgets.QApplication.restoreOverrideCursor()
            self._cursor_overridden = False
        self.locks.discard("window")
        self._kick()
        self.update()

    def _cancel_window_drag(self):
        self._drag_candidate = False
        self._window_dragging = False
        self._drag_origin = QtCore.QPoint(0, 0)
        self.locks.discard("window")
        if self._snapping:
            self._snapping = False
            self._snap_squash = 0.0
            self._snap_content_transform = None
            self.locks.discard("snap")
        if self._cursor_overridden:
            try:
                QtWidgets.QApplication.restoreOverrideCursor()
            except Exception:  # noqa: BLE001
                pass
            self._cursor_overridden = False

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            before = self._drag_candidate
            self._drag_press(e.globalPosition().toPoint())
            if self._drag_candidate and not before:
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_candidate and (e.buttons() & Qt.MouseButton.LeftButton):
            self._drag_move(e.globalPosition().toPoint())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag_candidate and e.button() == Qt.MouseButton.LeftButton:
            self._drag_release()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def reload_config(self):
        self._cancel_window_drag()
        chosen = self._pick_initial_screen(self._scr)
        if chosen is not None:
            self._set_screen(chosen)
        self._anchor = self._load_anchor()
        self.expanded = False
        self._hover_suppressed = False
        self._hover_since = self._out_since = None
        self._progress.snap(0.0)
        self._content.hide()
        self._relayout()
        if not self.enabled() or self._fs_hidden:
            self.hide()
        else:
            self.show()
            self._apply_noactivate()
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._kick()

    # ------------------------------------------------------------------ 数据操作
    def add_paths(self, paths):
        try:
            result = self.store.add(paths)
        except OSError as exc:
            self._show_status(f"保存卡片失败：{exc}", 4200)
            return None
        if result.changed:
            self._after_store_change()
        self._report_add_result(result)
        return result

    def _report_add_result(self, result):
        if result.added:
            text = f"已添加 {len(result.added)} 项"
            if result.skipped:
                text += f"（跳过 {result.skipped} 项）"
            self._show_status(text)
        elif result.overflow:
            self._show_status(f"卡片已满，最多保存 {self.store.limit} 项", 3600)
        elif result.duplicates and not result.missing:
            self._show_status("这些项目已在卡片中")
        elif result.missing:
            self._show_status("未找到可添加的文件")
        else:
            self._show_status("没有可添加的项目")

    def remove_path(self, path: str) -> bool:
        try:
            removed = self.store.remove(path)
        except OSError as exc:
            self._show_status(f"保存卡片失败：{exc}", 4200)
            return False
        if removed:
            self._after_store_change()
            self._show_status("已从卡片移除，原文件仍保留")
        else:
            self._show_status("卡片中没有该项目")
        return removed

    def clear_items(self) -> int:
        try:
            count = self.store.clear()
        except OSError as exc:
            self._show_status(f"保存卡片失败：{exc}", 4200)
            return 0
        if count:
            self._after_store_change()
            self._show_status(f"已清空卡片中的 {count} 项，原文件未删除", 3600)
        return count

    def _after_store_change(self):
        self._refresh_chrome()
        if self._content.isVisible():
            self._rebuild_items()
        else:
            self._built_signature = None
        self.items_changed.emit(len(self.store.items))
        self.update()

    # ------------------------------------------------------------------ 菜单
    def _popup_menu(self, menu: QtWidgets.QMenu, pos: QtCore.QPoint):
        self._active_menu = menu
        self.locks.add("menu")

        def closed():
            self.locks.discard("menu")
            if self._active_menu is menu:
                self._active_menu = None
            self._kick()

        menu.aboutToHide.connect(closed)
        menu.popup(pos)

    def _show_add_menu(self):
        from .pages.system import styled_menu

        menu = styled_menu(self)
        menu.addAction("添加文件…").triggered.connect(lambda _=False: self._pick_files())
        menu.addAction("添加文件夹…").triggered.connect(lambda _=False: self._pick_folder())
        pos = self._add_btn.mapToGlobal(
            QtCore.QPoint(self._add_btn.width() - 150, self._add_btn.height() + 6)
        )
        self._popup_menu(menu, pos)

    def _show_item_menu(self, tile: _CardItem, pos: QtCore.QPoint):
        from .pages.system import styled_menu

        menu = styled_menu(self)
        if os.path.exists(tile.path):
            menu.addAction("打开").triggered.connect(lambda _=False, p=tile.path: self._open_path(p))
            menu.addAction("在资源管理器中显示").triggered.connect(
                lambda _=False, p=tile.path: self._reveal_in_explorer(p)
            )
        else:
            action = menu.addAction("文件已不存在")
            action.setEnabled(False)
        menu.addAction("复制路径").triggered.connect(lambda _=False, p=tile.path: self._copy_path(p))
        menu.addSeparator()
        menu.addAction("从卡片移除").triggered.connect(
            lambda _=False, p=tile.path: self.remove_path(p)
        )
        self._popup_menu(menu, pos)

    def _show_blank_menu(self, pos: QtCore.QPoint):
        from .pages.system import styled_menu

        menu = styled_menu(self)
        menu.addAction("添加文件…").triggered.connect(lambda _=False: self._pick_files())
        menu.addAction("添加文件夹…").triggered.connect(lambda _=False: self._pick_folder())
        menu.addSeparator()
        menu.addAction("桌面卡片设置…").triggered.connect(lambda _=False: self.settings_requested.emit())
        menu.addAction("回到右侧中央").triggered.connect(lambda _=False: self.reset_position())
        if self.store.items:
            menu.addSeparator()
            menu.addAction(f"清空卡片（{len(self.store.items)} 项）…").triggered.connect(
                lambda _=False: self._confirm_clear()
            )
        self._popup_menu(menu, pos)

    def contextMenuEvent(self, e):
        if self._drag_active:
            e.accept()
            return
        self._show_blank_menu(e.globalPos())
        e.accept()

    # ------------------------------------------------------------------ 打开与文件操作
    def _open_path(self, path: str):
        if not os.path.exists(path):
            self._built_signature = None
            if self._content.isVisible():
                self._ensure_items_current()
            self._show_status("文件已不存在，可从卡片移除")
            return
        try:
            ok = QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            self._show_status("无法打开该项目")

    @staticmethod
    def _reveal_in_explorer(path: str):
        try:
            subprocess.Popen(["explorer.exe", "/select,", os.path.normpath(path)])
        except OSError:
            try:
                QtGui.QDesktopServices.openUrl(
                    QtCore.QUrl.fromLocalFile(os.path.dirname(os.path.normpath(path)))
                )
            except Exception:  # noqa: BLE001
                pass

    def _copy_path(self, path: str):
        clipboard = QtWidgets.QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(path)
            self._show_status("已复制路径")

    def _dialog_start(self) -> str:
        try:
            desktop = QtCore.QStandardPaths.writableLocation(
                QtCore.QStandardPaths.StandardLocation.DesktopLocation
            )
            if desktop and os.path.isdir(desktop):
                return desktop
        except Exception:  # noqa: BLE001
            pass
        return os.path.expanduser("~")

    def _run_dialog(self, opener):
        self.locks.add("dialog")
        self._set_activatable(True)
        try:
            return opener()
        finally:
            self._set_activatable(False)
            self.locks.discard("dialog")
            self._kick()

    def _pick_files(self):
        start = self._dialog_start()

        def pick():
            files, _ = QtWidgets.QFileDialog.getOpenFileNames(
                self, "添加到桌面卡片", start, "所有文件 (*.*)"
            )
            return files

        files = self._run_dialog(pick)
        if files:
            self.add_paths(files)

    def _pick_folder(self):
        start = self._dialog_start()

        def pick():
            return QtWidgets.QFileDialog.getExistingDirectory(
                self,
                "添加文件夹到桌面卡片",
                start,
                QtWidgets.QFileDialog.Option.ShowDirsOnly,
            )

        folder = self._run_dialog(pick)
        if folder:
            self.add_paths([folder])

    def _confirm_clear(self):
        count = len(self.store.items)
        if not count:
            return
        self.locks.add("dialog")
        self._set_activatable(True)
        try:
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Tidisle")
            box.setIcon(QtWidgets.QMessageBox.Icon.Question)
            box.setText(f"清空卡片中的 {count} 个项目？")
            box.setInformativeText("只会移除卡片里的引用，不会删除或移动原文件。")
            clear = box.addButton("清空", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            box.addButton("取消", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is clear:
                self.clear_items()
        finally:
            self._set_activatable(False)
            self.locks.discard("dialog")
            self._kick()

    # ------------------------------------------------------------------ 拖放
    @staticmethod
    def _drop_paths(mime) -> list[str]:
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

    def dragEnterEvent(self, e):
        paths = self._drop_paths(e.mimeData())
        if not paths:
            e.ignore()
            return
        if self._snapping:
            self._finish_snap_now()
        e.acceptProposedAction()
        self._drag_active = True
        self.locks.add("drag")
        self._show_status("松开鼠标，添加到卡片", 8000)
        self.expand()
        self.update()

    def dragMoveEvent(self, e):
        if self._drop_paths(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._drag_active = False
        self.locks.discard("drag")
        self._status_timer.stop()
        self._status.setText(self._default_hint())
        self.update()
        self._kick()

    def dropEvent(self, e):
        paths = self._drop_paths(e.mimeData())
        self._drag_active = False
        self.locks.discard("drag")
        if not paths:
            e.ignore()
            self.update()
            return
        e.acceptProposedAction()
        self.add_paths(paths)
        self.update()
        self._kick()
