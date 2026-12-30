# -*- coding: utf-8 -*-
"""首次启动的新手实操教程。

不抢焦点的玻璃指引牌配合全屏聚光灯，一步一步给出任务，并观察灵动岛、桌面卡片、
Dock、桌面图标和设置窗口的真实状态；用户亲手完成当前操作后才自动进入下一步。
指引牌会自动贴到当前目标旁边，也可以拖动顶部把它挪开。
"""
from __future__ import annotations

import math
import time

from PySide6 import QtCore, QtGui, QtWidgets

from .anim import clamp
from .branding import app_icon
from .glass import Backdrop
from .motion import play_window_entrance, reduced_motion
from .settings_window import _AccentButton, _BrandBadge, _WrappedLabel
from .theme import G, W, icon_font, theme, ui_font
from .widgets import IconButton, Label, PillButton, Themed, painter

Qt = QtCore.Qt


STEPS = [
    {
        "key": "welcome",
        "glyph": G.HOME,
        "title": "欢迎来到 Tidisle",
        "body": "把常用功能和资讯收进一个会呼吸的桌面小岛。\n\n"
                "接下来用一两分钟，亲手完成 7 个小操作，就能熟悉它的主要玩法。",
        "action": None,
        "primary": "开始体验",
        "primary_glyph": G.NEXT,
    },
    {
        "key": "island",
        "glyph": G.EYE,
        "title": "唤醒灵动岛",
        "body": "把鼠标移到灵动岛（屏幕边缘的小胶囊）上，让它展开。\n\n"
                "如果它已经展开，先把鼠标移开让它收起，再重新移上去。",
        "action": "island_expand",
    },
    {
        "key": "wheel",
        "glyph": G.SLIDERS,
        "title": "滚轮切换小岛视图",
        "body": "把鼠标放在灵动岛顶部滚动滚轮，切换小岛收起后显示的视图（时间、小形象、音乐）。\n\n"
                "不用先收起灵动岛，展开时也能直接滚动切换；如果没反应，把鼠标移到它顶部再滚一次。",
        "action": "compact_wheel",
    },
    {
        "key": "card",
        "glyph": G.FOLDER,
        "title": "展开桌面卡片",
        "body": "找到「桌面卡片」小胶囊（贴着屏幕边缘），把鼠标移上去展开它。\n\n"
                "教程会暂时把它显示在最前面。平时它固定在桌面最底层，只在桌面露出时可见。"
                "如果没有看到卡片，可在「设置 → 桌面卡片」中开启。",
        "action": "card_expand",
    },
    {
        "key": "drag",
        "glyph": G.POINTER,
        "title": "拖动并吸附卡片",
        "body": "先展开桌面卡片，再按住卡片顶部的标题栏拖动，拖向任意一边后松手。\n\n"
                "它会收成跟随鼠标的胶囊，松手后吸附到最近的屏幕边缘并记住位置。",
        "action": "card_drag",
    },
    {
        "key": "dock",
        "glyph": G.MONITOR,
        "title": "让 Dock 图标放大",
        "body": "把鼠标移到屏幕底部的 Dock，指向任意一个图标，让它单独放大。\n\n"
                "看不到 Dock 时，先把鼠标移到屏幕底部中间让它滑出；"
                "如果 Dock 已关闭，可在「设置 → 底部 Dock」中开启，或先跳过这一步。",
        "action": "dock_hover",
    },
    {
        "key": "desktop_icons",
        "glyph": G.WINDOWS,
        "title": "双击桌面隐藏图标",
        "body": "在桌面空白处双击鼠标左键，隐藏桌面图标；再双击一次即可恢复显示。\n\n"
                "双击图标本身仍会正常打开应用。如果桌面被窗口遮挡，先按 Win+D 回到桌面；"
                "双击无反应时，可在「设置 → 外观」开启该手势，或先跳过这一步。",
        "action": "desktop_double_click",
    },
    {
        "key": "settings",
        "glyph": G.GEAR,
        "title": "打开设置",
        "body": "先把灵动岛展开，再点击右上角的齿轮；或右键灵动岛 / 托盘图标选择「设置…」。\n\n"
                "主题、外观、灵动岛、桌面卡片、Dock、开机自启和更新都在这里调整。",
        "action": "settings_open",
    },
    {
        "key": "done",
        "glyph": G.CHECK,
        "title": "全部完成",
        "body": "你已经了解了灵动岛、滚轮切换、桌面卡片、拖动吸附、Dock 和双击隐藏桌面图标的玩法。\n\n"
                "想再练一次，可以右键灵动岛或托盘图标 →「新手教程…」，"
                "或在设置窗口底部重新打开。",
        "action": None,
        "primary": "完成",
        "primary_glyph": G.CHECK,
    },
]


class TutorialController(QtCore.QObject):
    """教程步骤状态机；不依赖具体窗口类，状态由外部 getter 提供。"""

    changed = QtCore.Signal()
    finished = QtCore.Signal(bool)

    def __init__(self, state: dict, parent=None):
        super().__init__(parent)
        self.steps = STEPS
        self.state = state or {}
        self.index = 0
        self._running = False
        self._wheel_seen = False
        self._desktop_seen = False
        self._drag_seen = False
        self._armed: bool | None = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._poll)

    @property
    def total(self) -> int:
        return len(self.steps)

    def current(self) -> dict:
        return self.steps[min(self.index, self.total - 1)]

    def start(self):
        self.index = 0
        self._running = True
        self._enter()
        self._timer.start()
        self.changed.emit()

    def stop(self):
        self._running = False
        self._timer.stop()

    def _enter(self):
        self._wheel_seen = False
        self._desktop_seen = False
        self._drag_seen = False
        self._armed = None

    def _action(self) -> str | None:
        return self.current().get("action") if self._running else None

    def _read(self, key: str) -> bool:
        getter = self.state.get(key)
        if not callable(getter):
            return bool(getter)
        try:
            return bool(getter())
        except Exception:  # noqa: BLE001
            return False

    def _poll(self):
        if not self._running:
            return
        action = self._action()
        if not action:
            return
        if action == "compact_wheel":
            if self._wheel_seen:
                self._advance()
            return
        if action == "desktop_double_click":
            if self._desktop_seen:
                self._advance()
            return
        if action == "card_drag":
            dragging = self._read("card_dragging")
            if dragging:
                self._drag_seen = True
            elif self._drag_seen:
                self._advance()
            return
        if action == "settings_open":
            if self._read("settings_open"):
                self._advance()
            return
        key = {
            "island_expand": "island_expanded",
            "card_expand": "card_expanded",
            "dock_hover": "dock_hover",
        }.get(action)
        if key is None:
            return
        value = self._read(key)
        if self._armed is None:
            # 进入这一步时已经满足状态，也要先离开再重新做一次，避免跳过实操。
            self._armed = not value
        if self._armed:
            if value:
                self._advance()
        elif not value:
            self._armed = True

    def note_wheel(self, *_):
        """灵动岛滚轮信号；只在对应步骤里算作完成。"""
        if self._action() == "compact_wheel":
            self._wheel_seen = True
            self._poll()

    def note_desktop_icons(self, *_):
        """桌面图标因双击手势切换后调用；只在对应步骤里算作完成。"""
        if self._action() == "desktop_double_click":
            self._desktop_seen = True
            self._poll()

    def advance(self):
        """点击“开始体验 / 完成”或跳过时进入下一步。"""
        if self._running:
            self._advance()

    def skip_step(self):
        if self._running and self._action():
            self._advance()

    def _advance(self):
        if not self._running:
            return
        self.index += 1
        if self.index >= self.total:
            self.finish(True)
            return
        self._enter()
        self.changed.emit()

    def finish(self, completed: bool):
        if not self._running:
            return
        self._running = False
        self._timer.stop()
        self.finished.emit(bool(completed))


class _StepIcon(QtWidgets.QWidget, Themed):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._glyph = G.HOME
        self.setFixedSize(56, 56)
        self._hook_theme()

    def set_glyph(self, glyph: str):
        if glyph != self._glyph:
            self._glyph = glyph
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        accent = QtGui.QColor(theme.accent)
        bg = QtGui.QColor(accent)
        bg.setAlphaF(0.14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 17, 17)
        border = QtGui.QColor(accent)
        border.setAlphaF(0.26)
        p.setPen(QtGui.QPen(border, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 17, 17)
        p.setFont(icon_font(23))
        p.setPen(accent)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._glyph)
        p.end()


class _ProgressDots(QtWidgets.QWidget, Themed):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.index = 0
        self.total = 0
        self.setFixedHeight(8)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self._hook_theme()

    def set_progress(self, index: int, total: int):
        if index != self.index or total != self.total:
            self.index, self.total = index, total
            self.update()

    def paintEvent(self, e):
        if self.total <= 0:
            return
        p = painter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        gap = 6.0
        r = QtCore.QRectF(self.rect())
        seg_w = max(4.0, (r.width() - gap * (self.total - 1)) / self.total)
        for i in range(self.total):
            x = r.left() + i * (seg_w + gap)
            segment = QtCore.QRectF(x, r.center().y() - 2.0, seg_w, 4.0)
            color = QtGui.QColor(theme.accent) if i <= self.index else QtGui.QColor(theme.track())
            if i < self.index:
                color.setAlphaF(0.55)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(segment, 2, 2)
        p.end()


class _Header(QtWidgets.QWidget):
    def __init__(self, window: "TutorialWindow"):
        super().__init__(window)
        self._window = window
        self._drag: QtCore.QPoint | None = None
        self.setFixedHeight(34)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(_BrandBadge(26))
        title = Label("Tidisle 新手教程", 13, W.DemiBold, level=1)
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(title)
        lay.addStretch(1)
        self.step_label = Label("", 11.5, W.Normal, level=3)
        self.step_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.step_label)
        close = IconButton(G.CLOSE, 28, 12, "关闭教程", self)
        close.clicked.connect(window.close)
        lay.addWidget(close)

    def set_step(self, index: int, total: int):
        self.step_label.setText(f"{index} / {total}")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self._window.move(e.globalPosition().toPoint() - self._drag)
            self._window._request_backdrop(urgent=True)
            self._window.update()
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag = None
        super().mouseReleaseEvent(e)


class TutorialOverlay(QtWidgets.QWidget):
    """全屏聚光灯：压暗其余区域、高亮目标、绘制箭头和滚轮动画。鼠标完全穿透。"""

    HIGHLIGHT_PAD = 12.0

    def __init__(self, card_window):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self._card = card_window
        self._target = QtCore.QRectF()
        self._step_key = ""
        self._t0 = time.monotonic()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)

    def set_context(self, target: QtCore.QRectF, step_key: str):
        self._target = QtCore.QRectF(target) if target is not None else QtCore.QRectF()
        self._step_key = str(step_key or "")
        self.update()

    def show_for_screen(self, screen):
        if screen is None:
            return
        geo = screen.geometry()
        changed = not self.isVisible() or self.geometry() != geo
        if self.geometry() != geo:
            self.setGeometry(geo)
        if not self.isVisible():
            self.show()
        if not self._timer.isActive():
            self._t0 = time.monotonic()
            self._timer.start()
        if changed:
            self.raise_()

    def hide_overlay(self):
        self._timer.stop()
        self.hide()

    def closeEvent(self, e):
        self._timer.stop()
        super().closeEvent(e)

    def paintEvent(self, e):
        if self._target.isEmpty() or not self.isVisible():
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        origin = QtCore.QPointF(self.geometry().topLeft())
        screen = QtCore.QRectF(self.rect())
        target = self._target.translated(-origin).intersected(screen.adjusted(1, 1, -1, -1))
        if target.isEmpty():
            p.end()
            return
        pad = self.HIGHLIGHT_PAD
        hole = target.adjusted(-pad, -pad, pad, pad).intersected(screen.adjusted(2, 2, -2, -2))
        radius = min(22.0, max(10.0, min(hole.width(), hole.height()) / 2.0))

        path = QtGui.QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        path.addRect(screen)
        path.addRoundedRect(hole, radius, radius)
        p.fillPath(path, QtGui.QColor(5, 8, 16, 126))

        accent = QtGui.QColor(theme.accent)
        phase = (math.sin((time.monotonic() - self._t0) * 2.8) + 1.0) * 0.5
        p.setBrush(Qt.BrushStyle.NoBrush)
        glow = QtGui.QColor(accent)
        glow.setAlphaF(0.20 + 0.14 * phase)
        p.setPen(QtGui.QPen(glow, 12.0 + 5.0 * phase))
        p.drawRoundedRect(hole, radius, radius)
        p.setPen(QtGui.QPen(accent, 2.4))
        p.drawRoundedRect(hole, radius, radius)
        rim = QtGui.QColor(255, 255, 255, 100)
        p.setPen(QtGui.QPen(rim, 1.0))
        p.drawRoundedRect(hole.adjusted(-1.2, -1.2, 1.2, 1.2), radius + 1.2, radius + 1.2)

        card = None
        if self._card is not None and self._card.isVisible():
            card = QtCore.QRectF(self._card.frameGeometry()).translated(-origin)
            self._draw_arrow(p, card, hole, accent)
            if self._step_key == "wheel":
                self._draw_wheel_hint(p, target, card, accent)
            elif self._step_key == "desktop_icons":
                self._draw_double_click_hint(p, target, accent)
        p.end()

    @staticmethod
    def _draw_arrow(p: QtGui.QPainter, card: QtCore.QRectF, target: QtCore.QRectF, color: QtGui.QColor):
        gap = 8.0
        if card.top() >= target.bottom():
            x = clamp(target.center().x(), card.left() + 26.0, card.right() - 26.0)
            start = QtCore.QPointF(x, card.top())
            end = QtCore.QPointF(x, target.bottom() + gap)
        elif card.bottom() <= target.top():
            x = clamp(target.center().x(), card.left() + 26.0, card.right() - 26.0)
            start = QtCore.QPointF(x, card.bottom())
            end = QtCore.QPointF(x, target.top() - gap)
        elif card.left() >= target.right():
            y = clamp(target.center().y(), card.top() + 26.0, card.bottom() - 26.0)
            start = QtCore.QPointF(card.left(), y)
            end = QtCore.QPointF(target.right() + gap, y)
        elif card.right() <= target.left():
            y = clamp(target.center().y(), card.top() + 26.0, card.bottom() - 26.0)
            start = QtCore.QPointF(card.right(), y)
            end = QtCore.QPointF(target.left() - gap, y)
        else:
            return
        direction = end - start
        length = math.hypot(direction.x(), direction.y())
        if length < 10.0:
            return
        unit = direction / length
        base = end - unit * 12.0
        perp = QtCore.QPointF(-unit.y(), unit.x())
        soft = QtGui.QColor(color)
        soft.setAlphaF(0.28)
        p.setPen(QtGui.QPen(soft, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(start, base)
        p.setPen(QtGui.QPen(color, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(start, base)
        head = QtGui.QPainterPath()
        head.moveTo(end)
        head.lineTo(base + perp * 6.5)
        head.lineTo(base - perp * 6.5)
        head.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPath(head)

    @staticmethod
    def _chevron(p: QtGui.QPainter, center: QtCore.QPointF, up: bool, color: QtGui.QColor, alpha: float):
        c = QtGui.QColor(color)
        c.setAlphaF(clamp(alpha, 0.0, 1.0))
        p.setPen(QtGui.QPen(c, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        s = 5.0
        sign = 1.0 if up else -1.0
        path = QtGui.QPainterPath()
        path.moveTo(center.x() - s, center.y() + 3.0 * sign)
        path.lineTo(center.x(), center.y() - 3.0 * sign)
        path.lineTo(center.x() + s, center.y() + 3.0 * sign)
        p.drawPath(path)

    def _draw_wheel_hint(
        self,
        p: QtGui.QPainter,
        target: QtCore.QRectF,
        card: QtCore.QRectF | None,
        color: QtGui.QColor,
    ):
        w, h = 58.0, 88.0
        gap = 20.0
        candidates = [
            (target.left() - w - gap, target.center().y() - h / 2),
            (target.right() + gap, target.center().y() - h / 2),
            (target.center().x() - w / 2, target.bottom() + 16.0),
            (target.center().x() - w / 2, target.top() - h - 16.0),
        ]
        bounds = QtCore.QRectF(self.rect()).adjusted(12, 12, -12, -12)
        chosen = None
        for x, y in candidates:
            rect = QtCore.QRectF(x, y, w, h)
            if not bounds.contains(rect):
                continue
            if rect.intersects(target.adjusted(-8, -8, 8, 8)):
                continue
            if card is not None and rect.intersects(card.adjusted(-8, -8, 8, 8)):
                continue
            chosen = rect
            break
        if chosen is None:
            x, y = candidates[0]
            chosen = QtCore.QRectF(x, y, w, h)
            if chosen.left() < bounds.left():
                chosen.moveLeft(bounds.left())
            if chosen.top() < bounds.top():
                chosen.moveTop(bounds.top())
            if chosen.right() > bounds.right():
                chosen.moveRight(bounds.right())
            if chosen.bottom() > bounds.bottom():
                chosen.moveBottom(bounds.bottom())

        bg = QtGui.QColor(10, 14, 24, 205)
        border = QtGui.QColor(color)
        border.setAlphaF(0.5)
        p.setPen(QtGui.QPen(border, 1.2))
        p.setBrush(bg)
        p.drawRoundedRect(chosen, 18, 18)

        cx = chosen.center().x()
        mouse = QtCore.QRectF(cx - 13.0, chosen.top() + 17.0, 26.0, 44.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 225), 2.2))
        p.drawRoundedRect(mouse, 13.0, 13.0)
        phase = time.monotonic() * 4.6
        wheel = QtCore.QRectF(cx - 3.0, mouse.top() + 10.0 + math.sin(phase) * 4.0, 6.0, 13.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(wheel, 3.0, 3.0)
        up_alpha = 0.40 + 0.60 * max(0.0, math.sin(phase))
        down_alpha = 0.40 + 0.60 * max(0.0, -math.sin(phase))
        self._chevron(p, QtCore.QPointF(cx, chosen.top() + 9.0), True, color, up_alpha)
        self._chevron(p, QtCore.QPointF(cx, chosen.bottom() - 9.0), False, color, down_alpha)

    def _draw_double_click_hint(
        self,
        p: QtGui.QPainter,
        target: QtCore.QRectF,
        color: QtGui.QColor,
    ):
        """桌面空白处的双击示意：鼠标左键高亮 + 扩散的双击波纹。"""
        center = target.center()
        phase = (time.monotonic() * 1.15) % 1.0
        for i in range(2):
            t = (phase + i * 0.5) % 1.0
            radius = 22.0 + 52.0 * t
            ring = QtGui.QColor(color)
            ring.setAlphaF((1.0 - t) * 0.72)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QtGui.QPen(ring, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawEllipse(center, radius, radius)
        mouse = QtCore.QRectF(center.x() - 14.0, center.y() - 46.0, 28.0, 44.0)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 2.2))
        p.setBrush(QtGui.QColor(10, 14, 24, 200))
        p.drawRoundedRect(mouse, 14.0, 14.0)
        pulse = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(time.monotonic() * 7.0))
        button = QtGui.QColor(color)
        button.setAlphaF(pulse)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(button)
        p.drawRoundedRect(
            QtCore.QRectF(mouse.left() + 2.2, mouse.top() + 2.2, mouse.width() / 2 - 2.0, 15.5),
            8.0,
            8.0,
        )
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 70), 1.0))
        p.drawLine(
            QtCore.QPointF(center.x(), mouse.top() + 18.0),
            QtCore.QPointF(center.x(), mouse.bottom() - 2.0),
        )
        text = "双击空白处"
        font = ui_font(12.0, W.DemiBold)
        p.setFont(font)
        tw = QtGui.QFontMetrics(font).horizontalAdvance(text)
        label = QtCore.QRectF(center.x() - tw / 2.0 - 14.0, center.y() + 18.0, tw + 28.0, 28.0)
        border = QtGui.QColor(color)
        border.setAlphaF(0.5)
        p.setPen(QtGui.QPen(border, 1.1))
        p.setBrush(QtGui.QColor(10, 14, 24, 205))
        p.drawRoundedRect(label, 14.0, 14.0)
        p.setPen(QtGui.QColor(255, 255, 255, 235))
        p.drawText(label, Qt.AlignmentFlag.AlignCenter, text)


class TutorialWindow(QtWidgets.QDialog):
    """不抢焦点、不阻塞其他操作的实操教程提示牌。"""

    WINDOW_W = 452
    WINDOW_H = 372
    CARD_MARGIN = 12
    CARD_RADIUS = 24

    tutorial_closed = QtCore.Signal(bool)

    def __init__(
        self,
        state: dict,
        *,
        targets: dict | None = None,
        layer_focus=None,
        screen=None,
        parent=None,
    ):
        super().__init__(parent)
        self._win_origin = QtCore.QPoint(0, 0)
        self._completed = False
        self._notified_closed = False
        self._torn_down = False
        self._started = False
        self._entrance_pending = True
        self._screen = screen
        self.targets = dict(targets or {})
        self._layer_focus = layer_focus
        self._focus_key: str | None = None
        self._last_target = QtCore.QRectF()
        self._last_step_key: str | None = None
        self._placed_for_step: str | None = None
        self._placed_targetless = False
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("Tidisle 新手教程")
        self.setWindowIcon(app_icon())
        self.setFixedSize(self.WINDOW_W, self.WINDOW_H)
        self.setWindowOpacity(1.0 if reduced_motion() else 0.0)

        self.controller = TutorialController(state, parent=self)
        self.controller.changed.connect(self._sync)
        self.controller.finished.connect(self._on_controller_finished)

        self.backdrop = Backdrop()
        self.backdrop.ready.connect(self._on_backdrop)
        self._bd_timer = QtCore.QTimer(self, interval=160, timeout=self._request_backdrop)
        theme.changed.connect(self.update)

        self.overlay = TutorialOverlay(self)
        self._context_timer = QtCore.QTimer(self)
        self._context_timer.setInterval(80)
        self._context_timer.timeout.connect(self._refresh_context)

        self._build_ui()
        self._sync()

    # ------------------------------------------------------------------ 窗口 / 背景
    def _target_for(self, key: str) -> QtCore.QRectF:
        getter = self.targets.get(key)
        if not callable(getter):
            return QtCore.QRectF()
        try:
            rect = getter()
        except Exception:  # noqa: BLE001
            return QtCore.QRectF()
        if isinstance(rect, QtCore.QRectF):
            return QtCore.QRectF(rect)
        if isinstance(rect, QtCore.QRect):
            return QtCore.QRectF(rect)
        return QtCore.QRectF()

    def _screen_for_target(self, target: QtCore.QRectF):
        if not target.isEmpty():
            scr = QtGui.QGuiApplication.screenAt(target.center().toPoint())
            if scr is not None:
                return scr
        return self._screen or QtGui.QGuiApplication.primaryScreen()

    def _place_card(self, target: QtCore.QRectF, screen):
        if screen is None:
            return
        avail = screen.availableGeometry()
        w, h = self.width(), self.height()
        bounds = QtCore.QRect(avail)
        if bounds.width() > w + 32 and bounds.height() > h + 32:
            bounds = bounds.adjusted(16, 16, -16, -16)
        max_x = max(bounds.left(), bounds.right() + 1 - w)
        max_y = max(bounds.top(), bounds.bottom() + 1 - h)

        def fit(x, y):
            return int(clamp(x, bounds.left(), max_x)), int(clamp(y, bounds.top(), max_y))

        if target.isEmpty():
            x, y = fit(
                avail.left() + (avail.width() - w) / 2,
                avail.top() + (avail.height() - h) / 2,
            )
        else:
            gap = 46.0
            avoid = target.adjusted(-16, -16, 16, 16)
            candidates = [
                (target.center().x() - w / 2, target.bottom() + gap),
                (target.left(), target.bottom() + gap),
                (target.right() - w, target.bottom() + gap),
                (target.center().x() - w / 2, target.top() - gap - h),
                (target.left(), target.top() - gap - h),
                (target.right() - w, target.top() - gap - h),
                (target.left() - gap - w, target.center().y() - h / 2),
                (target.right() + gap, target.center().y() - h / 2),
            ]
            best = None
            for index, (x, y) in enumerate(candidates):
                x, y = fit(x, y)
                inter = QtCore.QRectF(x, y, w, h).intersected(avoid)
                overlap = inter.width() * inter.height() if not inter.isEmpty() else 0.0
                score = overlap * 1000.0 + index
                if best is None or score < best[0]:
                    best = (score, x, y)
            _, x, y = best
        self.move(x, y)
        self._request_backdrop(urgent=True)

    def _apply_layer_focus(self, key: str):
        focus = "card" if key in ("card", "drag") else ("dock" if key == "dock" else None)
        if focus == self._focus_key:
            return
        self._focus_key = focus
        if callable(self._layer_focus):
            try:
                self._layer_focus(focus)
            except Exception:  # noqa: BLE001
                pass

    def _refresh_context(self, force: bool = False):
        if not self.isVisible():
            return
        step = self.controller.current()
        key = str(step.get("key") or "")
        target = self._target_for(key)
        if not force and key == self._last_step_key and target == self._last_target:
            return
        step_changed = key != self._last_step_key
        self._last_step_key = key
        self._last_target = QtCore.QRectF(target)
        self._apply_layer_focus(key)
        self.overlay.set_context(target, key)
        if target.isEmpty():
            self.overlay.hide_overlay()
            if step_changed or self._placed_for_step != key:
                self._place_card(QtCore.QRectF(), self._screen_for_target(QtCore.QRectF()))
                self._placed_for_step = key
                self._placed_targetless = True
            if step_changed or force:
                self.raise_()
            return
        screen = self._screen_for_target(target)
        self.overlay.show_for_screen(screen)
        if step_changed or self._placed_for_step != key or self._placed_targetless:
            self._place_card(target, screen)
            self._placed_for_step = key
            self._placed_targetless = False
        if step_changed or force:
            self.overlay.raise_()
            self.raise_()

    def showEvent(self, e):
        super().showEvent(e)
        self.backdrop.hwnd = int(self.winId())
        self.backdrop.self_exclude = True
        self.backdrop.start()
        self._bd_timer.start()
        self._request_backdrop(urgent=True)
        if not self._started:
            self._started = True
            self.controller.start()
        if self._entrance_pending:
            self._entrance_pending = False
            play_window_entrance(self)
        if not self._context_timer.isActive():
            self._context_timer.start()
        self._refresh_context(force=True)

    def _request_backdrop(self, urgent: bool = False):
        if not self.isVisible():
            return
        self._win_origin = self.mapToGlobal(QtCore.QPoint(0, 0))
        grect = QtCore.QRect(self._win_origin, self.size())
        scr = QtGui.QGuiApplication.screenAt(grect.center()) or QtGui.QGuiApplication.primaryScreen()
        if scr is None:
            return
        self.backdrop.request(scr, grect, 0.16, urgent=urgent or not self.backdrop.covers(grect))

    def _on_backdrop(self, changed: bool):
        if changed:
            self.update()

    def _card_rect(self) -> QtCore.QRectF:
        m = self.CARD_MARGIN
        return QtCore.QRectF(self.rect()).adjusted(m, m, -m, -m)

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        rr = self._card_rect()
        path = QtGui.QPainterPath()
        path.addRoundedRect(rr, self.CARD_RADIUS, self.CARD_RADIUS)
        sp = path.translated(0, 2.0)
        for width, alpha in ((18, 6), (10, 12), (4, 18)):
            p.strokePath(sp, QtGui.QPen(QtGui.QColor(0, 0, 0, alpha), width))
        brush = self.backdrop.brush_for(self.backdrop.state, self._win_origin)
        if brush is not None:
            p.fillPath(path, brush)
        p.fillPath(path, theme.tint_brush(rr))
        if theme.pal_name == "dark":
            p.fillPath(path, QtGui.QColor(0, 0, 0, 36))
        g = QtGui.QLinearGradient(0, rr.top(), 0, rr.bottom())
        g.setColorAt(0, QtGui.QColor(255, 255, 255, 40 if not theme.dark else 20))
        g.setColorAt(0.45, QtGui.QColor(255, 255, 255, 0))
        g.setColorAt(1, QtGui.QColor(255, 255, 255, 10))
        p.fillPath(path, g)
        p.strokePath(path, QtGui.QPen(theme.outline(), 1.6))
        rg = QtGui.QLinearGradient(0, rr.top(), 0, rr.bottom())
        rg.setColorAt(0, theme.rim_top())
        rg.setColorAt(1, theme.rim_bottom())
        p.strokePath(path, QtGui.QPen(QtGui.QBrush(rg), 1.0))
        p.end()

    def _teardown(self):
        if self._torn_down:
            return
        self._torn_down = True
        self._apply_layer_focus("")
        self._context_timer.stop()
        self.overlay.close()
        self.controller.stop()
        self._bd_timer.stop()
        self.backdrop.stop()

    def _notify_closed(self):
        if not self._notified_closed:
            self._notified_closed = True
            self.tutorial_closed.emit(self._completed)

    def done(self, r: int):
        # QDialog 的关闭（包括 Esc）会走 reject() -> done()；在这里统一收尾。
        self._teardown()
        super().done(r)
        self._notify_closed()

    def closeEvent(self, e):
        self._teardown()
        super().closeEvent(e)
        self._notify_closed()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(26, 21, 26, 21)
        root.setSpacing(11)
        self._header = _Header(self)
        root.addWidget(self._header)
        self._progress = _ProgressDots(self)
        root.addWidget(self._progress)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(14)
        self._icon = _StepIcon(self)
        top.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        self._title = Label("", 18.5, W.Bold, wrap=True)
        top.addWidget(self._title, 1)
        root.addLayout(top)

        self._body = _WrappedLabel("", 12.5, 2, self)
        self._body.setMinimumHeight(115)
        root.addWidget(self._body, 1)

        self._status = Label("", 11.5, W.Normal, level=3)
        root.addWidget(self._status)

        footer = QtWidgets.QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)
        self._skip = PillButton("跳过这一步", "", self, height=34)
        self._skip.clicked.connect(self.controller.skip_step)
        footer.addWidget(self._skip)
        footer.addStretch(1)
        self._primary = _AccentButton("开始体验", G.NEXT, self)
        self._primary.clicked.connect(self.controller.advance)
        footer.addWidget(self._primary)
        root.addLayout(footer)

    def _sync(self):
        step = self.controller.current()
        index, total = self.controller.index + 1, self.controller.total
        self._header.set_step(index, total)
        self._progress.set_progress(self.controller.index, total)
        self._icon.set_glyph(step.get("glyph", G.HOME))
        self._title.setText(step.get("title", ""))
        self._body.setText(step.get("body", ""))
        if step.get("action"):
            self._primary.hide()
            self._skip.show()
            self._status.setText("完成操作后会自动进入下一步 · 不需要点“下一步”")
        else:
            self._primary.show()
            self._skip.hide()
            self._status.setText("")
            self._primary.set_text(step.get("primary", "继续"), step.get("primary_glyph", G.NEXT))
        if self.controller.index >= self.controller.total - 1 and self.isVisible():
            # 设置窗口打开后会显示在提示牌上方；教程完成时把提示牌提到最前面。
            QtCore.QTimer.singleShot(0, self.raise_)
        self._refresh_context()

    def _on_controller_finished(self, completed: bool):
        self._completed = bool(completed)
        self.close()

    def note_wheel(self, *_):
        self.controller.note_wheel()

    def note_desktop_icons(self, *_):
        self.controller.note_desktop_icons()
