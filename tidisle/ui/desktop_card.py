# -*- coding: utf-8 -*-
"""桌面卡片：贴在屏幕边缘、平时隐藏、鼠标移上去展开的液态玻璃收纳卡片。

窗口本身是一个固定的透明分层窗口，形状由弹簧驱动，从一条 6 像素细边长成
圆角卡片；内容由普通 Qt 控件组成，但只在卡片完全展开后显示。卡片数据来自
``CardStore``，只保存文件/文件夹/快捷方式的路径引用，不会移动或删除原文件。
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
from .motion import Motion
from .theme import G, W, icon_font, theme, ui_font
from .widgets import Card, Hoverable, IconButton, Label, ScrollArea, painter

Qt = QtCore.Qt

CARD_W = 344
CARD_H = 388
SHADOW = 26
TAB_W, TAB_H = 6.0, 92.0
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
        self.setAccessibleDescription("贴边隐藏的桌面收纳卡片，只保存文件引用，不移动原文件")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.store = store if store is not None else CardStore()
        self._cursor = cursor_fn or (lambda: QtGui.QCursor.pos())
        self._scr = screen or QtGui.QGuiApplication.primaryScreen()
        self.edge = self._configured_edge()
        self.expanded = False
        self._fs_hidden = False
        self._drag_active = False
        self._hover_since: float | None = None
        self._out_since: float | None = None
        self._built_signature: tuple | None = None
        self._tiles: list[_CardItem] = []
        self._active_menu: QtWidgets.QMenu | None = None
        self._card_w, self._card_h = float(CARD_W), float(CARD_H)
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
        self._connect_screen()
        app = QtGui.QGuiApplication.instance()
        if app is not None:
            try:
                app.screenRemoved.connect(self._on_screen_removed)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ 配置与屏幕
    @staticmethod
    def _configured_edge() -> str:
        edge = cfg.get("desktop_card.edge", "right")
        return edge if edge in ("left", "right") else "right"

    @staticmethod
    def _cfg_ms(key: str, default: int) -> int:
        try:
            return max(0, int(cfg.get(key, default)))
        except (TypeError, ValueError):
            return int(default)

    def enabled(self) -> bool:
        return bool(cfg.get("desktop_card.enabled", True))

    def _connect_screen(self):
        if self._scr is None:
            return
        for signal_name in ("availableGeometryChanged", "geometryChanged"):
            signal = getattr(self._scr, signal_name, None)
            if signal is not None:
                try:
                    signal.connect(self._on_screen_geometry_changed)
                except Exception:  # noqa: BLE001
                    pass

    def _on_screen_geometry_changed(self, *args):
        self._relayout()

    def _on_screen_removed(self, screen):
        if screen is not self._scr:
            return
        self._scr = QtGui.QGuiApplication.primaryScreen()
        self._connect_screen()
        self._relayout()

    def _relayout(self):
        scr = self._scr
        if scr is None:
            return
        avail = scr.availableGeometry()
        card_w = min(float(CARD_W), float(max(220, avail.width() - SHADOW - 8)))
        card_h = min(float(CARD_H), float(max(220, avail.height() - 2 * SHADOW - 16)))
        win_w = int(round(card_w + SHADOW))
        win_h = int(round(card_h + 2 * SHADOW))
        try:
            pos = float(cfg.get("desktop_card.pos", 0.5))
        except (TypeError, ValueError):
            pos = 0.5
        pos = clamp(pos, 0.0, 1.0)
        anchor = avail.top() + pos * avail.height()
        win_y = int(round(anchor - win_h / 2.0))
        win_y = max(avail.top(), min(win_y, avail.bottom() + 1 - win_h))
        win_x = avail.left() if self.edge == "left" else avail.right() + 1 - win_w
        self._card_w, self._card_h = card_w, card_h
        self.setFixedSize(win_w, win_h)
        self.move(win_x, win_y)
        self._win_origin = QtCore.QPoint(win_x, win_y)
        self._update_shape()
        self._content.setGeometry(self._content_rect())
        if self.isVisible():
            self._request_backdrop(urgent=True)

    def _full_card_rect(self) -> QtCore.QRectF:
        x = SHADOW if self.edge == "right" else 0.0
        return QtCore.QRectF(x, SHADOW, self._card_w, self._card_h)

    def _content_rect(self) -> QtCore.QRect:
        rect = self._full_card_rect().adjusted(
            MARGIN_X, MARGIN_TOP, -MARGIN_X, -MARGIN_BOTTOM
        )
        return rect.toAlignedRect()

    def _full_card_hit(self) -> QtCore.QRectF:
        return self._full_card_rect().adjusted(-8, -10, 8, 10)

    # ------------------------------------------------------------------ 界面搭建
    def _build_content(self):
        self._content = QtWidgets.QWidget(self)
        self._content.setAcceptDrops(False)
        root = QtWidgets.QVBoxLayout(self._content)
        root.setContentsMargins(MARGIN_X, MARGIN_TOP, MARGIN_X, MARGIN_BOTTOM)
        root.setSpacing(8)

        header = QtWidgets.QWidget(self._content)
        header.setFixedHeight(32)
        header.setAcceptDrops(False)
        hl = QtWidgets.QHBoxLayout(header)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(4)
        title = Label("桌面卡片", 15.5, W.Bold, parent=header)
        self._count_label = Label("", 10.8, W.Normal, level=3, parent=header)
        self._count_label.setAccessibleName("卡片项目数量")
        self._add_btn = IconButton(G.ADD, 28, 13, "添加到桌面卡片", header)
        self._add_btn.clicked.connect(self._show_add_menu)
        self._gear_btn = IconButton(G.GEAR, 28, 13, "打开桌面卡片设置", header)
        self._gear_btn.clicked.connect(lambda: self.settings_requested.emit())
        hl.addWidget(title)
        hl.addWidget(self._count_label, 0, Qt.AlignmentFlag.AlignBottom)
        hl.addStretch(1)
        hl.addWidget(self._add_btn)
        hl.addWidget(self._gear_btn)
        root.addWidget(header)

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
        self._count_label.setText(f"{len(items)} 项" if items else "空")
        self._status.setText(self._default_hint())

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
        p = clamp(self._progress.x, 0.0, 1.2)
        cur_w = max(1.0, lerp(TAB_W, self._card_w, p))
        cur_h = max(1.0, lerp(TAB_H, self._card_h, p))
        x = (self.width() - cur_w) if self.edge == "right" else 0.0
        y = (self.height() - cur_h) / 2.0
        self._shape_rect = QtCore.QRectF(x, y, cur_w, cur_h)
        radius = lerp(TAB_W / 2.0, RADIUS, smooth(clamp(p, 0.0, 1.0)))
        radius = min(radius, cur_w / 2.0, cur_h / 2.0)
        self.path = QtGui.QPainterPath()
        self.path.addRoundedRect(self._shape_rect, radius, radius)

    def _inside(self, gp: QtCore.QPoint) -> bool:
        lp = QtCore.QPointF(gp - self._win_origin)
        if self.expanded or self._progress.x > 0.02:
            return self._full_card_hit().contains(lp)
        tab = QtCore.QRectF(
            (self.width() - TAB_W) if self.edge == "right" else 0.0,
            (self.height() - TAB_H) / 2.0,
            TAB_W,
            TAB_H,
        ).adjusted(-12, -18, 12, 18)
        return tab.contains(lp)

    def paintEvent(self, e):
        if self.path.isEmpty():
            return
        p = painter(self)
        path = self.path
        if not self.expanded and self._progress.rest:
            p.fillPath(path, theme.accent)
            glow = QtGui.QColor(theme.accent)
            glow.setAlphaF(0.22)
            p.strokePath(path, QtGui.QPen(glow, 3.0))
            p.end()
            return

        sp = path.translated(0, 2.0)
        for width, alpha in ((18, 5), (10, 9), (4, 14)):
            p.strokePath(sp, QtGui.QPen(QtGui.QColor(0, 0, 0, alpha), width))

        win_rect = QtCore.QRect(self._win_origin, self.size())
        state = self.backdrop.state
        brush = None
        if state[0] is not None and state[1].contains(win_rect):
            brush = self.backdrop.brush_for(state, self._win_origin)
        if brush is not None:
            p.fillPath(path, brush)
        else:
            p.fillPath(path, QtGui.QColor(128, 128, 128, 150))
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
        p.end()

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
        if self._progress.rest:
            self._timer.stop()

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
        if inside:
            self._out_since = None
            if not self.expanded:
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
                if self.locks:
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
        if self._fs_hidden or not self.enabled():
            return
        if self.expanded:
            self._kick()
            return
        self.expanded = True
        self._out_since = None
        self._status.setText(self._default_hint())
        self._progress.to(1.0, *Motion.CARD_ENTER_SPRING)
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
        grect = QtCore.QRect(self._win_origin, self.size())
        if not self._progress.rest:
            interval = 1.0 / 30.0
        elif self.expanded:
            try:
                fps = max(2.0, float(cfg.get("island.blur_fps", 8) or 8))
            except (TypeError, ValueError):
                fps = 8.0
            interval = 1.0 / fps
        else:
            interval = 1.0 / 2.0
        self.backdrop.request(
            self._scr,
            grect,
            interval,
            urgent=urgent or not self.backdrop.covers(grect),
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
        self._kick()

    def hideEvent(self, e):
        super().hideEvent(e)
        for timer in (self._timer, self._poll, self._bd_timer, self._status_timer):
            timer.stop()
        self._drag_active = False
        self.locks.clear()
        self.expanded = False
        self._hover_since = self._out_since = None
        self._progress.snap(0.0)
        self._content.hide()
        self._update_shape()
        self.update()

    def closeEvent(self, e):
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

    def set_edge(self, edge: str):
        edge = edge if edge in ("left", "right") else "right"
        if edge == self.edge:
            return
        cfg.set("desktop_card.edge", edge)
        self.edge = edge
        self.expanded = False
        self._hover_since = self._out_since = None
        self._progress.snap(0.0)
        self._content.hide()
        self._relayout()
        self.update()

    def reload_config(self):
        self.edge = self._configured_edge()
        self.expanded = False
        self._progress.snap(0.0)
        self._content.hide()
        self._relayout()
        if not self.enabled() or self._fs_hidden:
            self.hide()
        else:
            self.show()
            self._apply_noactivate()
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
