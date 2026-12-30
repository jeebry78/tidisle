# -*- coding: utf-8 -*-
"""独立的 Tidisle 设置窗口。

点击灵动岛右上角齿轮打开；设置即时生效并写回 config.json。
窗口外观沿用灵动岛的毛玻璃、主题色板和字体，不引入新的 UI 依赖。
"""
from __future__ import annotations

import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.changelog import find_changelog, load_changelog, plain_changes, release_changes
from ..core.config import CONFIG_PATH, DATA_DIR, cfg, expand
from ..services import launcher
from ..services.desktop_card import CardStore, MAX_ITEMS
from ..services.updater import RELEASES_URL, UPDATE_OWNER, UPDATE_REPO, UpdateService
from .anim import Spring, clamp
from .branding import app_icon
from .glass import Backdrop
from .motion import Motion, play_window_entrance, reduced_motion
from .pages.home import launcher_pixmap
from .theme import G, THEME_NAMES, W, icon_font, theme, ui_font
from .widgets import (
    Card,
    FocusRing,
    IconButton,
    Label,
    PillButton,
    ScrollArea,
    Segmented,
    Themed,
    painter,
)

Qt = QtCore.Qt


class Switch(QtWidgets.QAbstractButton, Themed):
    """设置项开关：主题色轨道 + 白色圆形滑块，状态切换使用可打断弹簧。"""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("开关")
        self._shown = Spring(1.0 if checked else 0.0, *Motion.TOGGLE_SPRING)
        self._press = Spring(0.0, *Motion.PRESS_SPRING)
        self._hover = Spring(0.0, *Motion.HOVER_SPRING)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._last = time.perf_counter()
        self._timer = QtCore.QTimer(self, interval=Motion.FRAME_MS, timeout=self._tick)
        self._hook_theme()
        self._focus_ring = FocusRing(self, radius=13, color=lambda: theme.text(0.9))
        self.toggled.connect(self._animate_state)
        self.pressed.connect(self._press_down)
        self.released.connect(self._press_up)

    def _animate_state(self, checked: bool):
        self._shown.to(1.0 if checked else 0.0, *Motion.TOGGLE_SPRING[:2])
        self._kick()

    def sync_from_checked(self):
        """配置同步时直接到位，避免打开窗口时一排开关一起滑动。"""
        self._shown.snap(1.0 if self.isChecked() else 0.0)
        self._press.snap(0.0)
        self.update()

    def _press_down(self):
        self._press.to(1.0)
        self._kick()

    def _press_up(self):
        self._press.to(0.0)
        self._kick()

    def enterEvent(self, e):
        self._hover.to(1.0)
        self._kick()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover.to(0.0)
        self._press.to(0.0)
        self._kick()
        super().leaveEvent(e)

    def _kick(self):
        if not self._timer.isActive():
            self._last = time.perf_counter()
            self._timer.start()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, max(0.0, now - self._last))
        self._last = now
        self._shown.step(dt)
        self._press.step(dt)
        self._hover.step(dt)
        self.update()
        if self._shown.rest and self._press.rest and self._hover.rest:
            self._timer.stop()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        t = clamp(self._shown.x, 0.0, 1.0)
        off = theme.track()
        on = theme.accent
        track = QtGui.QColor(
            round(off.red() + (on.red() - off.red()) * t),
            round(off.green() + (on.green() - off.green()) * t),
            round(off.blue() + (on.blue() - off.blue()) * t),
            round(off.alpha() + (255 - off.alpha()) * t),
        )
        hover = clamp(self._hover.x, 0.0, 1.0)
        if hover > 0.001:
            f = 0.14 * hover
            track = QtGui.QColor(
                round(track.red() + (255 - track.red()) * f),
                round(track.green() + (255 - track.green()) * f),
                round(track.blue() + (255 - track.blue()) * f),
                round(track.alpha() + (255 - track.alpha()) * f),
            )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 4
        travel = r.width() - d - 4
        x = r.left() + 2 + travel * t
        knob = d * (1.0 - 0.08 * clamp(self._press.x, 0.0, 1.0) + 0.05 * hover)
        x += (d - knob) / 2
        y = r.top() + 2 + (d - knob) / 2
        p.setBrush(QtGui.QColor(255, 255, 255))
        p.drawEllipse(QtCore.QRectF(x, y, knob, knob))
        p.end()


class _GlyphBadge(QtWidgets.QWidget, Themed):
    """圆角图标底块。"""

    def __init__(self, glyph: str, size: int = 32, accent: bool = False, parent=None):
        super().__init__(parent)
        self._glyph = glyph
        self._accent = accent
        self.setFixedSize(size, size)
        self._hook_theme()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.accent if self._accent else theme.card(1.15))
        p.drawRoundedRect(r, 9, 9)
        p.setFont(icon_font(r.width() * 0.46))
        p.setPen(QtGui.QColor(255, 255, 255) if self._accent else theme.text(0.86))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._glyph)
        p.end()


class _BrandBadge(QtWidgets.QWidget):
    """Tidisle 品牌图标（设置窗口标题栏与托盘共用一套资源）。"""

    def __init__(self, size: int = 32, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, e):
        p = painter(self)
        app_icon().paint(p, self.rect())
        p.end()


class _Divider(QtWidgets.QWidget, Themed):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self._hook_theme()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setPen(QtGui.QPen(theme.text(0.11), 1))
        p.drawLine(0, 0, self.width(), 0)
        p.end()


class _SegmentedField(Segmented):
    """分段选择：继承 Segmented 的弹性选中块，并补一层底槽。

    设置页的卡片是浅色底，原生 Segmented 只画白色选中块，浅色主题下几乎看不见；
    这里在背后先画主题的 track 色，保证选中项始终可辨认。
    """

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.track())
        r = QtCore.QRectF(self.rect())
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.end()
        super().paintEvent(e)


class _WrappedLabel(QtWidgets.QWidget, Themed):
    """可自动换行并按宽度计算高度的文字，用于更新日志等多行内容。"""

    def __init__(self, text: str = "", px: float = 12, level: int = 2, parent=None):
        super().__init__(parent)
        self._text = text or ""
        self._font = ui_font(px, W.Normal)
        self._level = level
        policy = QtWidgets.QSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Minimum,
        )
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._hook_theme()

    def setText(self, text: str):
        text = text or ""
        if text != self._text:
            self._text = text
            self.updateGeometry()
            self.update()

    def text(self) -> str:
        return self._text

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._height_for(max(1, width))

    def _height_for(self, width: int) -> int:
        fm = QtGui.QFontMetrics(self._font)
        rect = fm.boundingRect(
            QtCore.QRect(0, 0, max(1, width), 1_000_000),
            int(Qt.TextFlag.TextWordWrap),
            self._text or " ",
        )
        return rect.height() + 4

    def sizeHint(self):
        width = self.width() if self.width() > 20 else 520
        return QtCore.QSize(120, self._height_for(width))

    def minimumSizeHint(self):
        # 实际高度由 heightForWidth 按当前宽度计算；这里不能按 80px 宽估算，
        # 否则多行文字会把滚动区域的最小高度撑大，出现不必要的滚动条。
        return QtCore.QSize(80, 0)

    def paintEvent(self, e):
        p = painter(self)
        p.setFont(self._font)
        color = theme.text() if self._level == 1 else theme.text2() if self._level == 2 else theme.text3()
        p.setPen(color)
        p.drawText(
            self.rect(),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
            self._text,
        )
        p.end()


class _ProgressBar(QtWidgets.QWidget, Themed):
    """极细主题色进度条；数值用无过冲弹簧跟随，快速刷新也可打断。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = 0.0
        self.shown = Spring(0.0, *Motion.PROGRESS_SPRING)
        self._last = time.perf_counter()
        self._t = QtCore.QTimer(self, interval=Motion.FRAME_MS, timeout=self._tick)
        self.setFixedHeight(8)
        self.setMinimumWidth(120)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self._hook_theme()

    def setValue(self, value: float, animate: bool = True):
        value = max(0.0, min(1.0, float(value)))
        if value == self.value:
            return
        reset = value < self.value
        self.value = value
        self.shown.to(value)
        if reset or not animate or not self.isVisible():
            self.shown.snap(value)
            self._t.stop()
            self.update()
            return
        if not self.shown.rest:
            self._last = time.perf_counter()
            self._t.start()
        self.update()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, max(0.0, now - self._last))
        self._last = now
        self.shown.step(dt)
        self.update()
        if self.shown.rest:
            self._t.stop()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.track())
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        value = clamp(self.shown.x, 0.0, 1.0)
        if value > 0:
            fill = QtCore.QRectF(r.x(), r.y(), max(r.height(), r.width() * value), r.height())
            p.setBrush(theme.accent)
            p.drawRoundedRect(fill, r.height() / 2, r.height() / 2)
        p.end()


class _SpringButton(QtWidgets.QAbstractButton, Themed):
    """带统一悬停/按压弹簧和键盘焦点环的按钮基类。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._hover = Spring(0.0, *Motion.HOVER_SPRING)
        self._press = Spring(0.0, *Motion.PRESS_SPRING)
        self._last = time.perf_counter()
        self._t = QtCore.QTimer(self, interval=Motion.FRAME_MS, timeout=self._tick)
        self._hook_theme()
        self._focus_ring = FocusRing(self, radius=self._focus_radius, color=self._focus_color)
        self.pressed.connect(self._press_down)
        self.released.connect(self._press_up)

    def _focus_radius(self) -> float:
        return self.height() / 2

    def _focus_color(self) -> QtGui.QColor:
        return theme.accent

    def _press_down(self):
        self._press.to(1.0)
        self._kick()

    def _press_up(self):
        self._press.to(0.0)
        self._kick()

    def enterEvent(self, e):
        self._hover.to(1.0)
        self._kick()

    def leaveEvent(self, e):
        self._hover.to(0.0)
        self._press.to(0.0)
        self._kick()

    def _kick(self):
        if not self._t.isActive():
            self._last = time.perf_counter()
            self._t.start()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, max(0.0, now - self._last))
        self._last = now
        self._hover.step(dt)
        self._press.step(dt)
        self.update()
        if self._hover.rest and self._press.rest:
            self._t.stop()

    def press_scale(self, amount: float = 0.04) -> float:
        return 1.0 - amount * clamp(self._press.x, 0.0, 1.0)


class _NavButton(_SpringButton):
    """设置窗口左侧分类按钮；选中底块由 _SettingsNav 统一绘制并滑动。"""

    def __init__(self, glyph: str, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self._glyph = glyph
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFixedHeight(40)
        self.setAccessibleName(text)

    def _focus_radius(self) -> float:
        return 14.0

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        active = self.isChecked()
        hv = clamp(self._hover.x, 0.0, 1.0)
        p.setPen(Qt.PenStyle.NoPen)
        if not active and hv > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * hv)
            p.setBrush(c)
            p.drawRoundedRect(r, 14, 14)
        s = self.press_scale(0.02)
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(theme.pill_text(1.0) if active else theme.text(0.68 + 0.18 * hv))
        p.setFont(icon_font(15))
        p.drawText(QtCore.QRectF(r.x() + 11, r.y(), 22, r.height()), Qt.AlignmentFlag.AlignCenter, self._glyph)
        p.setFont(ui_font(13, W.DemiBold if active else W.Medium))
        p.drawText(QtCore.QRectF(r.x() + 39, r.y(), r.width() - 50, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()

    def keyPressEvent(self, e):
        host = self.parentWidget()
        keys = (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_Right, Qt.Key.Key_Down,
                Qt.Key.Key_Home, Qt.Key.Key_End)
        if isinstance(host, _SettingsNav) and e.key() in keys and self in host._buttons:
            buttons = host._buttons
            index = buttons.index(self)
            if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Up):
                target = max(0, index - 1)
            elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Down):
                target = min(len(buttons) - 1, index + 1)
            elif e.key() == Qt.Key.Key_Home:
                target = 0
            else:
                target = len(buttons) - 1
            if target != index:
                buttons[target].click()
                buttons[target].setFocus(Qt.FocusReason.TabFocusReason)
            e.accept()
            return
        super().keyPressEvent(e)


class _SettingsNav(QtWidgets.QWidget, Themed):
    """设置分类的滑动选中底；只移动选中块，不移动页面内容和键盘焦点。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._buttons: list[_NavButton] = []
        self._index = 0
        self._marker = Spring(0.0, *Motion.NAV_SPRING)
        self._last = time.perf_counter()
        self._t = QtCore.QTimer(self, interval=Motion.FRAME_MS, timeout=self._tick)
        self._hook_theme()

    def set_buttons(self, buttons: list[_NavButton]):
        self._buttons = list(buttons)
        self._marker.snap(float(self._index))
        self.update()

    def set_index(self, index: int, animate: bool = True):
        if not self._buttons:
            return
        index = int(clamp(index, 0, len(self._buttons) - 1))
        self._index = index
        self._marker.to(float(index), *Motion.NAV_SPRING[:2])
        if not animate:
            self._marker.snap(float(index))
        self.update()
        if not self._marker.rest and not self._t.isActive():
            self._last = time.perf_counter()
            self._t.start()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, max(0.0, now - self._last))
        self._last = now
        self._marker.step(dt)
        self.update()
        if self._marker.rest:
            self._t.stop()

    def showEvent(self, e):
        super().showEvent(e)
        self.update()

    def paintEvent(self, e):
        if not self._buttons:
            return
        p = painter(self)
        pos = clamp(self._marker.x, 0.0, float(len(self._buttons) - 1))
        i0 = int(pos)
        i1 = min(i0 + 1, len(self._buttons) - 1)
        frac = pos - i0
        first, second = self._buttons[i0], self._buttons[i1]
        y = first.y() + (second.y() - first.y()) * frac
        rect = QtCore.QRectF(1.0, y + 1.0, max(0.0, self.width() - 2.0), max(0.0, first.height() - 2.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.active_pill())
        p.drawRoundedRect(rect, 14, 14)
        p.end()


class _AccentButton(_SpringButton):
    """主题色主按钮。"""

    def __init__(self, text: str, glyph: str = "", parent=None):
        super().__init__(parent)
        self.setText(text)
        self._glyph = glyph
        self.setFixedHeight(34)
        self.setAccessibleName(text)
        self._fit()

    def _focus_color(self) -> QtGui.QColor:
        return theme.on_fg()

    def _fit(self):
        fm = QtGui.QFontMetrics(ui_font(12.5, W.DemiBold))
        self.setFixedWidth(max(92, fm.horizontalAdvance(self.text()) + 42 + (20 if self._glyph else 0)))

    def set_text(self, text: str, glyph: str | None = None):
        if glyph is not None:
            self._glyph = glyph
        self.setText(text)
        self.setAccessibleName(text)
        self._fit()
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        c = QtGui.QColor(theme.accent)
        hover = clamp(self._hover.x, 0.0, 1.0)
        press = clamp(self._press.x, 0.0, 1.0)
        if hover > 0.01:
            lit = c.lighter(108)
            c = QtGui.QColor(
                round(c.red() + (lit.red() - c.red()) * hover),
                round(c.green() + (lit.green() - c.green()) * hover),
                round(c.blue() + (lit.blue() - c.blue()) * hover),
                round(c.alpha() + (lit.alpha() - c.alpha()) * hover),
            )
        if press > 0.01:
            dark = c.darker(110)
            c = QtGui.QColor(
                round(c.red() + (dark.red() - c.red()) * press),
                round(c.green() + (dark.green() - c.green()) * press),
                round(c.blue() + (dark.blue() - c.blue()) * press),
                round(c.alpha() + (dark.alpha() - c.alpha()) * press),
            )
        if not self.isEnabled():
            p.setOpacity(0.42)
        s = self.press_scale(0.04)
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(theme.on_fg())
        p.setFont(ui_font(12.5, W.DemiBold))
        tw = QtGui.QFontMetrics(p.font()).horizontalAdvance(self.text())
        total = tw + (20 if self._glyph else 0)
        x = r.center().x() - total / 2
        if self._glyph:
            p.setFont(icon_font(13))
            p.drawText(QtCore.QRectF(x, r.y(), 18, r.height()), Qt.AlignmentFlag.AlignCenter, self._glyph)
            x += 20
        p.setFont(ui_font(12.5, W.DemiBold))
        p.drawText(QtCore.QRectF(x, r.y(), tw + 2, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


class SettingRow(QtWidgets.QWidget, Themed):
    """一行设置：图标 + 标题/说明 + 右侧控件。"""

    def __init__(self, glyph: str, title: str, subtitle: str, control, parent=None):
        super().__init__(parent)
        self.setFixedHeight(58)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        badge = _GlyphBadge(glyph, 32)
        lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        texts = QtWidgets.QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        title_label = Label(title, 13.5, W.DemiBold)
        texts.addWidget(title_label)
        if subtitle:
            texts.addWidget(Label(subtitle, 11.5, W.Normal, level=2))
        lay.addLayout(texts, 1)
        if isinstance(control, QtWidgets.QLayout):
            wrap = QtWidgets.QWidget(self)
            wrap.setLayout(control)
            lay.addWidget(wrap, 0, Qt.AlignmentFlag.AlignVCenter)
        elif control is not None:
            # 按钮保留自己的可见文字（如「检查更新」），开关/分段/滑块
            # 只有通用角色名时，用左侧设置标题作为读屏名称。
            if control.accessibleName() in ("", "开关", "分段选择", "滑块"):
                control.setAccessibleName(title)
            if subtitle and hasattr(control, "setAccessibleDescription"):
                control.setAccessibleDescription(subtitle)
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._hook_theme()


class _DockAppIcon(QtWidgets.QWidget, Themed):
    """固定应用列表里的小图标；没有图标时显示名称首字。"""

    def __init__(self, item: dict, path: str, name: str, parent=None):
        super().__init__(parent)
        self.name = name
        self.pm = launcher_pixmap(item, 64, path)
        self.setFixedSize(34, 34)
        self._hook_theme()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.pm is not None:
            p.drawPixmap(r.toRect(), self.pm)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.card(1.0))
            p.drawRoundedRect(r, 8, 8)
            p.setFont(ui_font(14, W.Bold))
            p.setPen(theme.text(0.82))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, (self.name or "?")[:1])
        p.end()


class _DockAppRow(QtWidgets.QWidget):
    """固定应用管理行：图标 + 名称/路径 + 移除。"""

    removed = QtCore.Signal(int)

    def __init__(self, item: dict, index: int, parent=None):
        super().__init__(parent)
        path = expand(str(item.get("path") or ""))
        name = str(
            item.get("name")
            or os.path.splitext(os.path.basename(os.path.normpath(path)))[0]
            or "应用"
        )
        self.setFixedHeight(52)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)
        lay.addWidget(_DockAppIcon(item, path, name, self), 0, Qt.AlignmentFlag.AlignVCenter)
        texts = QtWidgets.QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        texts.addWidget(Label(name, 12.5, W.DemiBold))
        path_label = Label(path, 10.5, W.Normal, level=3)
        path_label.setToolTip(path)
        texts.addWidget(path_label)
        lay.addLayout(texts, 1)
        remove = IconButton(G.CLOSE, 28, 12, f"移除 {name}", self)
        remove.setAccessibleName(f"移除 {name}")
        remove.clicked.connect(lambda _=False, i=index: self.removed.emit(i))
        lay.addWidget(remove, 0, Qt.AlignmentFlag.AlignVCenter)


class _TitleBar(QtWidgets.QWidget):
    def __init__(self, window: "SettingsWindow"):
        super().__init__(window)
        self._window = window
        self._drag: QtCore.QPoint | None = None
        self.setFixedHeight(38)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(9)
        logo = _BrandBadge(32)
        brand = Label("Tidisle", 17, W.Bold)
        brand.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        sub = Label("设置", 13, W.Medium, level=2)
        sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(logo)
        lay.addWidget(brand)
        lay.addWidget(sub)
        lay.addStretch(1)
        close_btn = IconButton(G.CLOSE, 32, 13, "关闭")
        close_btn.clicked.connect(window.close)
        lay.addWidget(close_btn)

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


class SettingsWindow(QtWidgets.QDialog):
    """Tidisle 独立设置窗口；改动即时生效。"""

    tutorial_requested = QtCore.Signal()

    WINDOW_W = 950
    WINDOW_H = 680
    CARD_MARGIN = 14
    CARD_RADIUS = 24

    def __init__(
        self,
        island,
        pages,
        *,
        on_page_toggle,
        on_reload,
        autostart_enabled,
        set_autostart,
        updater: UpdateService,
        desktop_card=None,
        dock=None,
        desktop_icons=None,
        on_launcher_changed=None,
        start_page: str | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.island = island
        self.pages = list(pages)
        self._on_page_toggle = on_page_toggle
        self._on_reload = on_reload
        self._autostart_enabled = autostart_enabled
        self._set_autostart = set_autostart
        self.updater = updater
        self.desktop_card = desktop_card
        self.dock = dock
        self.desktop_icons = desktop_icons
        self._launcher_changed = on_launcher_changed
        self._fallback_card_store: CardStore | None = None
        self._changelog = load_changelog()
        self._changelog_signature: tuple | None = None
        self._win_origin = QtCore.QPoint(0, 0)
        self.page_switches: dict[str, Switch] = {}
        self._switches_to_sync: list[tuple[Switch, object]] = []

        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("Tidisle 设置")
        self.setWindowIcon(app_icon())
        self.setFixedSize(self.WINDOW_W, self.WINDOW_H)
        self._center_on_screen()
        self._entrance_pending = True
        self.setWindowOpacity(1.0 if reduced_motion() else 0.0)

        self.backdrop = Backdrop()
        self.backdrop.ready.connect(self._on_backdrop)
        self._bd_timer = QtCore.QTimer(self, interval=160, timeout=self._request_backdrop)
        theme.changed.connect(self.update)

        self._build_ui()
        if self.desktop_card is not None:
            self.desktop_card.items_changed.connect(self._on_card_items_changed)
        self.sync_from_config()
        self.updater.changed.connect(self._sync_update_ui)
        self.updater.download_progress.connect(self._on_update_progress)
        self._sync_update_ui()
        if start_page:
            self.select_page(start_page)

    # ------------------------------------------------------------------ 窗口 / 背景
    def _center_on_screen(self):
        scr = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
        if scr is None:
            return
        geo = scr.availableGeometry()
        # 小屏幕 / 高缩放下也要完整显示；页面内容可滚动，窗口本身不滚动。
        w = min(self.WINDOW_W, max(760, geo.width() - 32))
        h = min(self.WINDOW_H, max(520, geo.height() - 32))
        if self.width() != w or self.height() != h:
            self.setFixedSize(w, h)
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + (geo.height() - self.height()) // 2
        self.move(max(geo.x(), x), max(geo.y(), y))

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QtCore.QEvent.Type.ActivationChange and self.isActiveWindow():
            self.sync_from_config()

    def showEvent(self, e):
        super().showEvent(e)
        self.backdrop.hwnd = int(self.winId())
        self.backdrop.self_exclude = True
        self.backdrop.start()
        self._bd_timer.start()
        self._request_backdrop(urgent=True)
        self.raise_()
        self.activateWindow()
        if self._entrance_pending:
            self._entrance_pending = False
            play_window_entrance(self)

    def closeEvent(self, e):
        self._bd_timer.stop()
        self.backdrop.stop()
        super().closeEvent(e)

    def done(self, r: int):
        self._bd_timer.stop()
        self.backdrop.stop()
        super().done(r)

    def _request_backdrop(self, urgent: bool = False):
        if not self.isVisible():
            return
        self._win_origin = self.mapToGlobal(QtCore.QPoint(0, 0))
        grect = QtCore.QRect(self._win_origin, self.size())
        scr = QtGui.QGuiApplication.screenAt(grect.center()) or QtGui.QGuiApplication.primaryScreen()
        if scr is None:
            return
        self.backdrop.request(scr, grect, 0.12, urgent=urgent or not self.backdrop.covers(grect))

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
        # 外阴影
        sp = path.translated(0, 2.0)
        for width, alpha in ((18, 6), (10, 12), (4, 18)):
            p.strokePath(sp, QtGui.QPen(QtGui.QColor(0, 0, 0, alpha), width))
        # 实时背景 + 主题色调 + 光泽
        brush = self.backdrop.brush_for(self.backdrop.state, self._win_origin)
        if brush is not None:
            p.fillPath(path, brush)
        p.fillPath(path, theme.tint_brush(rr))
        # 纯深色模式下再压暗一点，保证白色正文在明亮桌面背景上也有足够对比度。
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

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(34, 28, 34, 26)
        root.setSpacing(10)
        self._titlebar = _TitleBar(self)
        root.addWidget(self._titlebar)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(14)

        nav_host = _SettingsNav(self)
        nav_host.setFixedWidth(174)
        nav = QtWidgets.QVBoxLayout(nav_host)
        nav.setContentsMargins(2, 4, 0, 0)
        nav.setSpacing(4)
        self._nav_defs = [
            ("appearance", G.SUN, "外观"),
            ("island", G.EYE, "灵动岛"),
            ("pages", G.APPS, "页面显示"),
            ("card", G.FOLDER, "桌面卡片"),
            ("dock", G.MONITOR, "底部 Dock"),
            ("system", G.GEAR, "系统"),
            ("update", G.REFRESH, "更新"),
        ]
        self._nav_buttons: list[_NavButton] = []
        for i, (_, glyph, text) in enumerate(self._nav_defs):
            btn = _NavButton(glyph, text, nav_host)
            btn.clicked.connect(lambda _=False, idx=i: self._select_page(idx))
            nav.addWidget(btn)
            self._nav_buttons.append(btn)
        nav.addStretch(1)
        self._nav_buttons[0].setChecked(True)
        nav_host.set_buttons(self._nav_buttons)
        self._nav_host = nav_host
        body.addWidget(nav_host, 0, Qt.AlignmentFlag.AlignTop)

        self.stack = QtWidgets.QStackedWidget(self)
        self.stack.setStyleSheet("QStackedWidget{background:transparent;border:none}")
        content_card = Card(self, radius=20, alpha=0.35)
        card_lay = QtWidgets.QVBoxLayout(content_card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)
        card_lay.addWidget(self.stack)
        body.addWidget(content_card, 1)
        root.addLayout(body, 1)

        footer = QtWidgets.QHBoxLayout()
        footer.setContentsMargins(2, 2, 2, 0)
        footer.addWidget(Label("Tidisle · MIT License", 11, W.Normal, level=3))
        footer.addStretch(1)
        self.btn_tutorial = PillButton("新手教程", "", self, height=34)
        self.btn_tutorial.clicked.connect(self.tutorial_requested.emit)
        footer.addWidget(self.btn_tutorial)
        footer.addSpacing(8)
        done = _AccentButton("完成", G.CHECK)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        root.addLayout(footer)

        self._build_appearance_page()
        self._build_island_page()
        self._build_pages_page()
        self._build_card_page()
        self._build_dock_page()
        self._build_system_page()
        self._build_update_page()

    def _select_page(self, index: int):
        self.stack.setCurrentIndex(index)
        self._nav_host.set_index(index)
        if 0 <= index < len(self._nav_defs) and self._nav_defs[index][0] == "update":
            if self.updater.state == "idle":
                self.updater.check()

    def select_page(self, key: str):
        """按导航键切换到指定设置页。"""
        if not isinstance(key, str):
            return
        for index, (nav_key, _, _) in enumerate(self._nav_defs):
            if nav_key == key:
                self._select_page(index)
                return

    def _make_page(self, heading: str, subtitle: str = ""):
        area = ScrollArea()
        lay = QtWidgets.QVBoxLayout(area.inner)
        lay.setContentsMargins(20, 16, 20, 18)
        lay.setSpacing(6)
        lay.addWidget(Label(heading, 15.5, W.Bold))
        if subtitle:
            # Label(wrap=True) 没有 heightForWidth，长说明会被压成一行并在下一行溢出；
            # 这里用专门按宽度算高度的多行说明，避免遮挡下面的设置卡片。
            lay.addWidget(_WrappedLabel(subtitle, 11.5, level=2))
        lay.addSpacing(2)
        self.stack.addWidget(area)
        return area, lay

    def _add_group(self, lay: QtWidgets.QVBoxLayout, rows: list[SettingRow]):
        group = Card(radius=16, alpha=0.9)
        glay = QtWidgets.QVBoxLayout(group)
        glay.setContentsMargins(14, 4, 14, 4)
        glay.setSpacing(0)
        for i, row in enumerate(rows):
            if i:
                glay.addWidget(_Divider(group))
            glay.addWidget(row)
        lay.addWidget(group)

    def _build_appearance_page(self):
        area, lay = self._make_page("外观")
        self.theme_seg = _SegmentedField(["自动", "浅色", "深色", "胭脂", "晴空"], height=30)
        self.theme_seg.setFixedWidth(340)
        self.theme_seg.changed.connect(self._on_theme_changed)
        self.sw_desktop_icons = Switch(bool(self._desktop_double_click_enabled()))
        self.sw_desktop_icons.toggled.connect(self._on_desktop_double_click)
        self._add_group(lay, [
            SettingRow(G.SUN, "主题", "自动模式会跟随灵动岛背后的明暗切换", self.theme_seg),
            SettingRow(
                G.MONITOR,
                "双击桌面隐藏图标",
                "双击桌面空白处切换桌面图标显示；双击桌面图标仍正常打开",
                self.sw_desktop_icons,
            ),
        ])
        lay.addStretch(1)

    def _build_island_page(self):
        area, lay = self._make_page("灵动岛")
        self.expand_seg = _SegmentedField(["悬停展开", "常驻展开", "长关"], height=30)
        self.expand_seg.setFixedWidth(310)
        self.expand_seg.changed.connect(self._on_expand_mode_changed)

        self.sw_passthrough = Switch(self.island.passthrough())
        self.sw_passthrough.toggled.connect(self._on_passthrough)
        self.sw_capture = Switch(self.island.capture_visible())
        self.sw_capture.toggled.connect(self._on_capture_changed)
        self.sw_fullscreen = Switch(bool(cfg.get("island.hide_fullscreen", False)))
        self.sw_fullscreen.toggled.connect(self._on_fullscreen_changed)
        self.sw_edge = Switch(bool(self.island.edge_strip))
        self.sw_edge.toggled.connect(self._on_edge_strip)
        self.btn_island_reset = PillButton("恢复默认位置", G.REFRESH, parent=self, height=30)
        self.btn_island_reset.clicked.connect(self._reset_island_position)

        self._add_group(lay, [
            SettingRow(G.EYE, "展开方式", "长关后双击灵动岛可恢复悬停展开", self.expand_seg),
            SettingRow(G.POINTER, "可穿透", "鼠标穿过灵动岛，右键仍可打开菜单", self.sw_passthrough),
            SettingRow(G.IMAGE, "参与截图", "关闭后灵动岛不会出现在截图和录屏中", self.sw_capture),
            SettingRow(
                G.EYE_OFF,
                "全屏时隐藏灵动岛",
                "全屏游戏、无边框全屏时隐藏灵动岛；桌面卡片和 Dock 固定在桌面底层，会被其他窗口自然盖住",
                self.sw_fullscreen,
            ),
            SettingRow(
                G.MONITOR,
                "收起时显示极简细边",
                "收起后主灵动岛只在屏幕边缘保留 4 像素细条",
                self.sw_edge,
            ),
            SettingRow(
                G.POINTER,
                "位置",
                "把灵动岛移回当前屏幕顶部正中间",
                self.btn_island_reset,
            ),
        ])
        lay.addStretch(1)

    def _build_pages_page(self):
        area, lay = self._make_page("页面显示", "选择显示在顶部导航栏中的页面。")
        rows: list[SettingRow] = []
        for page in self.pages:
            if page.key == "home":
                continue
            sw = Switch(True)
            sw.toggled.connect(lambda checked, k=page.key: self._on_page_toggled(k, checked))
            self.page_switches[page.key] = sw
            rows.append(SettingRow(page.glyph, page.title, "", sw))
        self._add_group(lay, rows)
        lay.addStretch(1)

    def _build_card_page(self):
        area, lay = self._make_page(
            "桌面卡片",
            "桌面上的液态玻璃小岛，悬停时展开成卡片；从桌面直接拖入的项目会移入收纳目录，桌面不再保留。",
        )
        self.sw_card = Switch(self._card_enabled())
        self.sw_card.toggled.connect(self._on_card_enabled)
        self.sw_card_edge = Switch(bool(self._card_edge_strip()))
        self.sw_card_edge.toggled.connect(self._on_card_edge_strip)
        self.btn_card_reset = PillButton("回到右侧中央", G.REFRESH, parent=self, height=30)
        self.btn_card_reset.clicked.connect(self._reset_card_position)

        self.btn_card_add_files = PillButton("添加文件…", G.ADD, parent=self, height=30)
        self.btn_card_add_files.clicked.connect(self._pick_card_files)
        self.btn_card_add_folder = PillButton("添加文件夹…", G.FOLDER, parent=self, height=30)
        self.btn_card_add_folder.clicked.connect(self._pick_card_folder)
        self.btn_card_clear = PillButton("清空…", G.TRASH, parent=self, height=30)
        self.btn_card_clear.clicked.connect(self._clear_card)
        actions = QtWidgets.QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        actions.addWidget(self.btn_card_add_files)
        actions.addWidget(self.btn_card_add_folder)
        actions.addWidget(self.btn_card_clear)

        self._add_group(lay, [
            SettingRow(G.FOLDER, "显示桌面卡片", "关闭后桌面上的小岛和卡片都会隐藏", self.sw_card),
            SettingRow(
                G.MONITOR,
                "收起时显示极简细边",
                "收起后桌面卡片只在屏幕边缘保留 4 像素细条",
                self.sw_card_edge,
            ),
            SettingRow(G.POINTER, "位置", "拖动小岛或标题栏，松手自动弹性吸附并保存；贴左右边时转为竖向", self.btn_card_reset),
            SettingRow(G.ADD, "卡片项目", f"也可直接拖到小岛或卡片上；最多保存 {MAX_ITEMS} 项", actions),
        ])

        info = Card(radius=16, alpha=0.9)
        ilay = QtWidgets.QVBoxLayout(info)
        ilay.setContentsMargins(20, 14, 20, 14)
        ilay.setSpacing(4)
        self.card_count_label = Label("", 13.5, W.DemiBold)
        ilay.addWidget(self.card_count_label)
        ilay.addWidget(_WrappedLabel(
            "从桌面直接拖入的项目会移入卡片收纳目录，桌面不再保留；通过「添加文件/文件夹」"
            "选择的项目只保存路径引用。移除或清空只清除卡片记录，不会删除磁盘上的文件。",
            11.5,
            level=2,
        ))
        lay.addWidget(info)
        lay.addStretch(1)
        self._sync_card_ui()

    def _build_dock_page(self):
        area, lay = self._make_page(
            "底部 Dock",
            "桌面底部居中的液态玻璃快捷栏；固定应用可在下面增删，主页启动器会同步更新。",
        )
        self.sw_dock = Switch(bool(self._dock_enabled()))
        self.sw_dock.toggled.connect(self._on_dock_enabled)
        self.dock_mode_seg = _SegmentedField(["自动隐藏", "常驻显示"], height=30)
        self.dock_mode_seg.setFixedWidth(230)
        self.dock_mode_seg.changed.connect(self._on_dock_mode_changed)
        self.btn_dock_add = PillButton("添加应用…", G.ADD, parent=self, height=30)
        self.btn_dock_add.setAccessibleName("添加固定应用")
        self.btn_dock_add.clicked.connect(self._pick_dock_apps)
        self._add_group(lay, [
            SettingRow(
                G.MONITOR,
                "显示底部 Dock",
                "关闭后底部 Dock 不再出现",
                self.sw_dock,
            ),
            SettingRow(
                G.EYE,
                "显示方式",
                "自动隐藏：鼠标靠近屏幕底部居中区域时滑出，移开自动收回",
                self.dock_mode_seg,
            ),
            SettingRow(
                G.APPS,
                "固定应用",
                "选择程序或快捷方式；添加或移除后主页启动器与 Dock 同步更新",
                self.btn_dock_add,
            ),
        ])
        info = Card(radius=16, alpha=0.9)
        ilay = QtWidgets.QVBoxLayout(info)
        ilay.setContentsMargins(20, 14, 20, 14)
        ilay.setSpacing(4)
        self.dock_app_count_label = Label("", 13.5, W.DemiBold)
        ilay.addWidget(self.dock_app_count_label)
        self._dock_apps_lay = QtWidgets.QVBoxLayout()
        self._dock_apps_lay.setContentsMargins(0, 4, 0, 4)
        self._dock_apps_lay.setSpacing(2)
        ilay.addLayout(self._dock_apps_lay)
        ilay.addWidget(_WrappedLabel(
            "鼠标指向的图标会单独放大，点击可启动应用或切到已打开的窗口，正在运行的应用下方会显示指示点。"
            "从桌面拖入的程序或快捷方式会移入 Dock 收纳目录，桌面上的原图标不再保留；"
            "这里通过「添加应用…」选择的项目只保存路径引用。已移入收纳目录的应用也可以从 Dock "
            "拖回桌面：在桌面松手后文件回到桌面，并从固定列表移除。",
            11.5,
            level=2,
        ))
        lay.addWidget(info)
        lay.addStretch(1)
        self._sync_dock_ui()

    def _build_system_page(self):
        area, lay = self._make_page("系统")
        self.sw_autostart = Switch(bool(self._autostart_enabled()))
        self.sw_autostart.toggled.connect(self._on_autostart_toggled)

        open_data = PillButton("打开", G.OPEN, parent=self, height=30)
        open_data.clicked.connect(self._open_data_dir)
        open_config = PillButton("编辑", G.GEAR, parent=self, height=30)
        open_config.clicked.connect(self._open_config)
        reload_cfg = PillButton("重新加载", G.REFRESH, parent=self, height=30)
        reload_cfg.clicked.connect(self._reload_config)

        self._add_group(lay, [
            SettingRow(G.POWER, "开机自启", "登录 Windows 后自动启动 Tidisle", self.sw_autostart),
            SettingRow(G.OPEN, "打开数据目录", "config.json、日志和本地数据", open_data),
            SettingRow(G.GEAR, "编辑配置文件", "手动编辑 config.json 后重新加载", open_config),
            SettingRow(G.REFRESH, "重新加载配置", "从 config.json 重新读取所有设置", reload_cfg),
        ])
        lay.addStretch(1)

    def _build_update_page(self):
        area, lay = self._make_page(
            "更新",
            "通过 GitHub Releases 获取新版本。自动测速选择可用的加速通道，下载后校验 SHA-256 再重启安装。",
        )
        up = self.updater
        self.btn_check_update = _AccentButton("检查更新", G.REFRESH)
        self.btn_check_update.clicked.connect(self._check_updates)

        self.sw_auto_check = Switch(bool(cfg.get("update.auto_check", True)))
        self.sw_auto_check.toggled.connect(self._on_auto_check_toggled)
        self.sw_auto_download = Switch(bool(cfg.get("update.auto_download", False)))
        self.sw_auto_download.toggled.connect(self._on_auto_download_toggled)
        self.sw_accelerate = Switch(bool(cfg.get("update.accelerate", True)))
        self.sw_accelerate.toggled.connect(self._on_accelerate_toggled)

        self._row_auto_download = SettingRow(
            G.DOWN,
            "自动下载更新",
            "",
            self.sw_auto_download,
        )
        self._add_group(lay, [
            SettingRow(
                G.REFRESH,
                f"Tidisle v{up.current_version}",
                "",
                self.btn_check_update,
            ),
            SettingRow(G.BELL, "自动检查更新", "", self.sw_auto_check),
            self._row_auto_download,
            SettingRow(
                G.GLOBE,
                "GitHub 下载加速",
                "自动测速并尝试可用的加速通道；关闭后仅从 GitHub 官方下载",
                self.sw_accelerate,
            ),
        ])
        if not up.can_install:
            self._row_auto_download.hide()

        status_card = Card(radius=16, alpha=0.9)
        slay = QtWidgets.QVBoxLayout(status_card)
        slay.setContentsMargins(20, 16, 20, 16)
        slay.setSpacing(8)
        self.update_status_label = Label("尚未检查更新", 14.5, W.Bold)
        self.update_detail = _WrappedLabel("", 12, level=2)
        slay.addWidget(self.update_status_label)
        slay.addWidget(self.update_detail)

        self._progress_host = QtWidgets.QWidget(status_card)
        progress_row = QtWidgets.QHBoxLayout(self._progress_host)
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(12)
        self.update_progress = _ProgressBar()
        self.update_progress_label = Label(
            "",
            11.5,
            W.Normal,
            level=3,
            align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        self.update_progress_label.setMinimumWidth(160)
        progress_row.addWidget(self.update_progress, 1)
        progress_row.addWidget(self.update_progress_label)
        slay.addWidget(self._progress_host)

        actions = QtWidgets.QHBoxLayout()
        actions.setContentsMargins(0, 6, 0, 0)
        actions.setSpacing(10)
        actions.addStretch(1)
        self.btn_open_release = PillButton("打开发布页面", G.OPEN, parent=self, height=30)
        self.btn_open_release.clicked.connect(self._open_release_page)
        self.btn_cancel_update = PillButton("取消下载", G.CLOSE, parent=self, height=30)
        self.btn_cancel_update.clicked.connect(self._cancel_update_download)
        self.btn_update_primary = _AccentButton("下载更新", G.DOWN)
        self.btn_update_primary.clicked.connect(self._run_update_action)
        actions.addWidget(self.btn_open_release)
        actions.addWidget(self.btn_cancel_update)
        actions.addWidget(self.btn_update_primary)
        slay.addLayout(actions)
        lay.addWidget(status_card)

        lay.addSpacing(4)
        lay.addWidget(Label("更新日志", 15.5, W.Bold))
        self._update_log_host = QtWidgets.QWidget()
        self._update_log_layout = QtWidgets.QVBoxLayout(self._update_log_host)
        self._update_log_layout.setContentsMargins(0, 0, 0, 0)
        self._update_log_layout.setSpacing(10)
        lay.addWidget(self._update_log_host)
        lay.addStretch(1)
        self._sync_update_ui()

    # ------------------------------------------------------------------ 应用设置
    @staticmethod
    def _set_switch(sw: Switch, value: bool):
        sw.blockSignals(True)
        sw.setChecked(bool(value))
        sw.blockSignals(False)
        sw.sync_from_checked()

    def sync_from_config(self):
        modes = [m for m, _ in THEME_NAMES]
        current = cfg.get("island.theme", "auto")
        self.theme_seg.set_index(modes.index(current) if current in modes else 0)
        expand_modes = ["hover", "always", "never"]
        mode = self.island.expand_mode()
        self.expand_seg.set_index(expand_modes.index(mode) if mode in expand_modes else 0)
        self._set_switch(self.sw_edge, bool(self.island.edge_strip))
        self._set_switch(self.sw_card_edge, bool(self._card_edge_strip()))
        self._set_switch(self.sw_desktop_icons, self._desktop_double_click_enabled())
        self._set_switch(self.sw_passthrough, self.island.passthrough())
        self._set_switch(self.sw_capture, self.island.capture_visible())
        self._set_switch(self.sw_fullscreen, bool(cfg.get("island.hide_fullscreen", False)))
        hidden = set(cfg.get("island.hidden_pages") or [])
        for key, sw in self.page_switches.items():
            self._set_switch(sw, key not in hidden)
        try:
            auto = bool(self._autostart_enabled())
        except Exception:  # noqa: BLE001
            auto = False
        self._set_switch(self.sw_autostart, auto)
        self._set_switch(self.sw_auto_check, bool(cfg.get("update.auto_check", True)))
        self._set_switch(self.sw_auto_download, bool(cfg.get("update.auto_download", False)))
        self._sync_card_ui()
        self._sync_dock_ui()

    def _on_theme_changed(self, index: int):
        mode = THEME_NAMES[index][0]
        cfg.set("island.theme", mode)
        theme.set_mode(mode)

    def _on_expand_mode_changed(self, index: int):
        self.island.set_expand_mode(("hover", "always", "never")[index])

    def _on_edge_strip(self, checked: bool):
        self.island.set_edge_strip(bool(checked))

    def _on_card_edge_strip(self, checked: bool):
        if self.desktop_card is not None:
            self.desktop_card.set_edge_strip(bool(checked))
        else:
            cfg.set("desktop_card.edge_strip", bool(checked))

    def _desktop_double_click_enabled(self) -> bool:
        if self.desktop_icons is not None:
            return bool(self.desktop_icons.double_click_enabled())
        return bool(cfg.get("desktop.double_click_hide_icons", True))

    def _on_desktop_double_click(self, checked: bool):
        if self.desktop_icons is not None:
            self.desktop_icons.set_double_click_enabled(bool(checked))
        else:
            cfg.set("desktop.double_click_hide_icons", bool(checked))

    def _on_passthrough(self, checked: bool):
        self.island.set_passthrough(bool(checked))

    def _on_capture_changed(self, checked: bool):
        self.island.set_capture_visible(bool(checked))

    def _on_fullscreen_changed(self, checked: bool):
        cfg.set("island.hide_fullscreen", bool(checked))

    # ------------------------------------------------------------------ 桌面卡片
    def _card_enabled(self) -> bool:
        if self.desktop_card is not None:
            return bool(self.desktop_card.enabled())
        return bool(cfg.get("desktop_card.enabled", True))

    def _card_edge_strip(self) -> bool:
        if self.desktop_card is not None:
            return bool(self.desktop_card.edge_strip)
        return bool(cfg.get("desktop_card.edge_strip", False))

    def _card_store(self) -> CardStore:
        if self.desktop_card is not None:
            return self.desktop_card.store
        if self._fallback_card_store is None:
            self._fallback_card_store = CardStore()
        return self._fallback_card_store

    def _sync_card_ui(self):
        if not hasattr(self, "sw_card"):
            return
        self._set_switch(self.sw_card, self._card_enabled())
        self._update_card_count()

    def _update_card_count(self, count=None):
        if not hasattr(self, "card_count_label"):
            return
        if count is None:
            count = len(self._card_store().items)
        count = max(0, int(count))
        self.card_count_label.setText(f"已保存 {count} 项")
        self.card_count_label.setAccessibleName(f"已保存 {count} 项")
        self.btn_card_clear.setEnabled(count > 0)

    def _on_card_items_changed(self, count: int):
        self._update_card_count(count)

    # ------------------------------------------------------------------ 底部 Dock
    def _dock_enabled(self) -> bool:
        if self.dock is not None:
            return bool(self.dock.enabled())
        return bool(cfg.get("dock.enabled", True))

    def _dock_auto_hide(self) -> bool:
        if self.dock is not None:
            return bool(self.dock.auto_hide())
        return bool(cfg.get("dock.auto_hide", True))

    @staticmethod
    def _launcher_items() -> list[dict]:
        return launcher.items()

    def _rebuild_dock_app_list(self):
        if not hasattr(self, "_dock_apps_lay"):
            return
        while self._dock_apps_lay.count():
            item = self._dock_apps_lay.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        items = self._launcher_items()
        if not items:
            self._dock_apps_lay.addWidget(
                Label(
                    "还没有固定应用，点击上方「添加应用…」选择程序或快捷方式",
                    11.5,
                    W.Normal,
                    level=3,
                )
            )
            return
        for index, item in enumerate(items):
            row = _DockAppRow(item, index, self)
            row.removed.connect(self._remove_dock_app)
            self._dock_apps_lay.addWidget(row)

    def _sync_dock_ui(self):
        if not hasattr(self, "sw_dock"):
            return
        self._set_switch(self.sw_dock, self._dock_enabled())
        self.dock_mode_seg.set_index(0 if self._dock_auto_hide() else 1)
        count = len(self._launcher_items())
        text = f"{count} 个固定应用" if count else "暂无固定应用"
        self.dock_app_count_label.setText(text)
        self.dock_app_count_label.setAccessibleName(text)
        self._rebuild_dock_app_list()

    def _after_launcher_change(self):
        self._sync_dock_ui()
        if callable(self._launcher_changed):
            self._launcher_changed()
        elif self.dock is not None:
            self.dock.reload_config()

    def _add_dock_app_paths(self, paths) -> int:
        added = launcher.add_paths(paths, allow_any=True)
        if added:
            self._after_launcher_change()
        return added

    def _pick_dock_apps(self):
        location = QtCore.QStandardPaths.writableLocation(
            QtCore.QStandardPaths.StandardLocation.ApplicationsLocation
        )
        if not location or not os.path.isdir(location):
            location = QtCore.QStandardPaths.writableLocation(
                QtCore.QStandardPaths.StandardLocation.DesktopLocation
            )
        if not location or not os.path.isdir(location):
            location = os.path.expanduser("~")
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "添加固定应用到 Dock",
            location,
            "程序或快捷方式 (*.exe *.lnk *.url *.bat *.cmd);;所有文件 (*.*)",
        )
        if files and not self._add_dock_app_paths(files):
            QtWidgets.QMessageBox.information(self, "底部 Dock", "所选项目已经都在固定应用中。")

    def _remove_dock_app(self, index: int) -> bool:
        removed = launcher.remove_at(index)
        if removed:
            self._after_launcher_change()
        return removed

    def _on_dock_enabled(self, checked: bool):
        if self.dock is not None:
            self.dock.set_enabled(bool(checked))
        else:
            cfg.set("dock.enabled", bool(checked))
        self._sync_dock_ui()

    def _on_dock_mode_changed(self, index: int):
        auto = bool(index == 0)
        if self.dock is not None:
            self.dock.set_auto_hide(auto)
        else:
            cfg.set("dock.auto_hide", auto)
        self._sync_dock_ui()

    def _on_card_enabled(self, checked: bool):
        if self.desktop_card is not None:
            self.desktop_card.set_enabled(bool(checked))
        else:
            cfg.set("desktop_card.enabled", bool(checked))
        self._sync_card_ui()

    def _reset_card_position(self):
        if self.desktop_card is not None:
            self.desktop_card.reset_position()
        else:
            cfg.set("desktop_card.screen_name", "", save=False)
            cfg.set("desktop_card.screen", 0, save=False)
            cfg.set("desktop_card.edge", "right", save=False)
            cfg.set("desktop_card.pos", 0.5, save=False)
            try:
                cfg.save()
            except OSError:
                pass
        self._sync_card_ui()

    def _pick_card_files(self):
        start = QtCore.QStandardPaths.writableLocation(
            QtCore.QStandardPaths.StandardLocation.DesktopLocation
        )
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "添加到桌面卡片", start, "所有文件 (*.*)"
        )
        if files:
            self._add_card_selection(files)

    def _pick_card_folder(self):
        start = QtCore.QStandardPaths.writableLocation(
            QtCore.QStandardPaths.StandardLocation.DesktopLocation
        )
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            "添加文件夹到桌面卡片",
            start,
            QtWidgets.QFileDialog.Option.ShowDirsOnly,
        )
        if folder:
            self._add_card_selection([folder])

    def _add_card_selection(self, paths):
        try:
            if self.desktop_card is not None:
                result = self.desktop_card.add_paths(paths)
            else:
                result = self._card_store().add(paths)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, "Tidisle", f"保存桌面卡片失败：{exc}")
            return
        self._sync_card_ui()
        if result is None:
            QtWidgets.QMessageBox.warning(
                self, "Tidisle", "保存桌面卡片失败，请检查数据目录是否可写。"
            )
            return
        if result.overflow:
            QtWidgets.QMessageBox.information(
                self,
                "桌面卡片",
                f"卡片最多保存 {MAX_ITEMS} 项，多出的 {len(result.overflow)} 项没有加入。",
            )
        elif not result.added and result.duplicates:
            QtWidgets.QMessageBox.information(self, "桌面卡片", "所选项目已经都在卡片中。")
        elif not result.added and result.missing:
            QtWidgets.QMessageBox.information(self, "桌面卡片", "未找到可以添加的项目。")

    def _clear_card(self):
        count = len(self._card_store().items)
        if count <= 0:
            self._sync_card_ui()
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            "清空桌面卡片",
            f"清空卡片中的 {count} 个项目？\n只会清除卡片记录，不会删除已收纳的文件。",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        try:
            if self.desktop_card is not None:
                self.desktop_card.clear_items()
            else:
                self._card_store().clear()
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, "Tidisle", f"清空卡片失败：{exc}")
        self._sync_card_ui()

    def _on_page_toggled(self, key: str, checked: bool):
        try:
            self._on_page_toggle(key, bool(checked))
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Tidisle", f"切换页面失败：{exc}")
            self.sync_from_config()

    def _on_autostart_toggled(self, checked: bool):
        try:
            self._set_autostart(bool(checked))
        except Exception as exc:  # noqa: BLE001
            self._set_switch(self.sw_autostart, not checked)
            QtWidgets.QMessageBox.warning(self, "Tidisle", f"无法设置开机自启：{exc}")

    def _open_data_dir(self):
        try:
            os.startfile(str(DATA_DIR))  # noqa: S606
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Tidisle", f"无法打开数据目录：{exc}")

    def _open_config(self):
        try:
            os.startfile(str(CONFIG_PATH))  # noqa: S606
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Tidisle", f"无法打开配置文件：{exc}")

    def _reload_config(self):
        try:
            self._on_reload()
            self.sync_from_config()
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Tidisle", f"重新加载配置失败：{exc}")

    # ------------------------------------------------------------------ 更新
    def _check_updates(self):
        self.updater.check()

    def _run_update_action(self):
        state = self.updater.state
        if state == "available":
            self.updater.download()
        elif state == "ready":
            self.updater.install()

    def _cancel_update_download(self):
        self.updater.cancel_download()

    def _open_release_page(self):
        info = self.updater.info or {}
        url = QtCore.QUrl(str(info.get("html_url") or RELEASES_URL))
        if url.scheme() not in ("http", "https") or not url.host():
            url = QtCore.QUrl(RELEASES_URL)
        if not QtGui.QDesktopServices.openUrl(url):
            QtWidgets.QMessageBox.warning(self, "Tidisle", "无法打开发布页面。")

    def _on_auto_check_toggled(self, checked: bool):
        cfg.set("update.auto_check", bool(checked))

    def _reset_island_position(self):
        reset = getattr(self.island, "reset_position", None)
        if callable(reset):
            reset()
        if checked and self.updater.state in ("idle", "up_to_date", "not_published", "error"):
            self.updater.check()

    def _on_auto_download_toggled(self, checked: bool):
        cfg.set("update.auto_download", bool(checked))

    def _on_accelerate_toggled(self, checked: bool):
        cfg.set("update.accelerate", bool(checked))
        if checked and self.updater.can_install and self.updater.state == "available":
            self.updater.download()

    def _sync_update_progress(self):
        downloading = self.updater.state == "downloading"
        self._progress_host.setVisible(downloading)
        if downloading:
            self._apply_progress(self.updater.progress_done, self.updater.progress_total)

    def _apply_progress(self, done: int, total: int):
        done = max(0, int(done or 0))
        total = max(0, int(total or 0))
        ratio = (done / total) if total > 0 else 0.0
        self.update_progress.setValue(ratio)
        if total > 0:
            percent = max(0, min(100, int(ratio * 100)))
            self.update_progress_label.setText(
                f"{done / 1048576:.1f} / {total / 1048576:.1f} MB · {percent}%"
            )
        else:
            self.update_progress_label.setText(f"已下载 {done / 1048576:.1f} MB")

    def _on_update_progress(self, done: int, total: int):
        if self.updater.state == "downloading":
            self._progress_host.setVisible(True)
            self._apply_progress(done, total)

    def _sync_changelog(self):
        up = self.updater
        info = up.info if up.state in ("available", "downloading", "ready") else None
        entries: list[dict] = []
        if info:
            version = str(info.get("version") or "")
            changes = plain_changes(release_changes(info))
            if not changes:
                section = find_changelog(self._changelog, version)
                if section:
                    changes = plain_changes(section.get("changes") or [])
            entries.append({
                "version": version,
                "date": str(info.get("date") or ""),
                "changes": changes,
            })
        for section in self._changelog:
            version = str(section.get("version") or "")
            if info and version == str(info.get("version") or ""):
                continue
            entries.append({
                "version": version,
                "date": str(section.get("date") or ""),
                "changes": plain_changes(section.get("changes") or []),
            })

        signature = tuple(
            (entry["version"], entry["date"], tuple(entry["changes"])) for entry in entries
        )
        if signature == self._changelog_signature:
            return
        self._changelog_signature = signature

        while self._update_log_layout.count():
            item = self._update_log_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not entries:
            self._update_log_layout.addWidget(Label("暂无更新日志。", 12, W.Normal, level=2))
            return
        for entry in entries:
            card = Card(radius=16, alpha=0.9)
            clay = QtWidgets.QVBoxLayout(card)
            clay.setContentsMargins(20, 16, 20, 16)
            clay.setSpacing(4)
            date = entry["date"]
            meta = f"v{entry['version']}" + (f" · {date}" if date else "")
            clay.addWidget(Label(meta, 14, W.Bold))
            changes = entry["changes"]
            body = "\n".join(f"•  {line}" for line in changes) if changes else "暂无更新内容。"
            clay.addWidget(_WrappedLabel(body, 12, level=2))
            self._update_log_layout.addWidget(card)

    def _sync_update_ui(self):
        up = self.updater
        state = up.state
        info = up.info or {}
        current = up.current_version
        new_version = str(info.get("version") or "")
        self.btn_check_update.setEnabled(state not in ("checking", "available", "downloading", "ready", "installing"))

        title = "尚未检查更新"
        detail = "点击「检查更新」获取最新版本。"
        if state == "checking":
            title = "正在检查更新…"
            detail = f"正在连接 GitHub Releases（{UPDATE_OWNER}/{UPDATE_REPO}）。"
        elif state == "up_to_date":
            title = "已是最新版本"
            detail = f"当前版本 v{current}，没有更高的稳定版本。"
        elif state == "not_published":
            title = "暂未发布可用版本"
            detail = ""
        elif state == "available":
            title = f"发现新版本 v{new_version}"
            bits = [f"当前版本 v{current}"]
            if info.get("date"):
                bits.append(f"发布于 {info['date']}")
            detail = " · ".join(bits) + "。"
            if up.message and up.message != f"发现新版本 v{new_version}":
                detail += f"\n{up.message}"
            if not up.can_install:
                detail += "\n当前为源码运行，自动安装仅在安装版中可用；可前往发布页面下载安装包。"
            elif not info.get("installable"):
                detail += "\n这个发布包缺少安装包或 SHA256SUMS.txt，请前往发布页面手动下载。"
        elif state == "downloading":
            title = f"正在下载 v{new_version}…"
            detail = "更新包在后台下载，完成后会自动校验 SHA-256。"
        elif state == "ready":
            title = f"新版本 v{new_version} 已就绪"
            if up.message and ("失败" in up.message or "无法" in up.message):
                detail = up.message
            else:
                detail = "已通过 SHA-256 校验。点击「重启并安装」会关闭 Tidisle 并自动重新启动。"
        elif state == "installing":
            title = "正在重启并安装…"
            detail = "Tidisle 即将退出，安装完成后会自动重新打开。"
        elif state == "error":
            title = "检查更新失败"
            detail = up.message or "请稍后重试。"
        self.update_status_label.setText(title)
        self.update_detail.setText(detail)

        show_primary = (
            state in ("available", "ready") and up.can_install and bool(info.get("installable"))
        )
        self.btn_update_primary.setVisible(show_primary)
        if show_primary:
            if state == "available":
                self.btn_update_primary.set_text("下载更新", G.DOWN)
            else:
                self.btn_update_primary.set_text("重启并安装", G.REFRESH)
            self.btn_update_primary.setEnabled(True)
        self.btn_cancel_update.setVisible(state == "downloading")
        self.btn_open_release.setVisible(
            bool(info.get("html_url")) and state in ("available", "downloading", "ready")
        )
        self._sync_update_progress()
        self._sync_changelog()
