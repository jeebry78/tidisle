# -*- coding: utf-8 -*-
"""独立的 Tidisle 设置窗口。

点击灵动岛右上角齿轮打开；设置即时生效并写回 config.json。
窗口外观沿用灵动岛的毛玻璃、主题色板和字体，不引入新的 UI 依赖。
"""
from __future__ import annotations

import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.config import CONFIG_PATH, DATA_DIR, cfg
from .glass import Backdrop
from .theme import G, THEME_NAMES, W, icon_font, theme, ui_font
from .widgets import (
    Card,
    IconButton,
    Label,
    PillButton,
    ScrollArea,
    Segmented,
    Themed,
    glyph_pixmap,
    painter,
)

Qt = QtCore.Qt


class Switch(QtWidgets.QAbstractButton, Themed):
    """设置项开关：主题色轨道 + 白色圆形滑块。"""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("开关")
        self._hook_theme()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.accent if self.isChecked() else theme.track())
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 4
        x = r.right() - d - 2 if self.isChecked() else r.left() + 2
        p.setBrush(QtGui.QColor(255, 255, 255))
        p.drawEllipse(QtCore.QRectF(x, r.top() + 2, d, d))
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


class _NavButton(QtWidgets.QAbstractButton, Themed):
    """设置窗口左侧分类按钮。"""

    def __init__(self, glyph: str, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self._glyph = glyph
        self._hover = False
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._hook_theme()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        active = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        if active or self._hover:
            p.setBrush(theme.active_pill() if active else theme.hover())
            p.drawRoundedRect(r, 14, 14)
        p.setPen(theme.pill_text(1.0) if active else theme.text(0.86 if self._hover else 0.68))
        p.setFont(icon_font(15))
        p.drawText(QtCore.QRectF(r.x() + 11, r.y(), 22, r.height()), Qt.AlignmentFlag.AlignCenter, self._glyph)
        p.setFont(ui_font(13, W.DemiBold if active else W.Medium))
        p.drawText(QtCore.QRectF(r.x() + 39, r.y(), r.width() - 50, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


class _AccentButton(QtWidgets.QAbstractButton, Themed):
    """主题色主按钮。"""

    def __init__(self, text: str, glyph: str = "", parent=None):
        super().__init__(parent)
        self.setText(text)
        self._glyph = glyph
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFixedHeight(34)
        fm = QtGui.QFontMetrics(ui_font(12.5, W.DemiBold))
        self.setFixedWidth(max(92, fm.horizontalAdvance(text) + 42 + (20 if glyph else 0)))
        self._hook_theme()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        c = QtGui.QColor(theme.accent)
        if self.isDown():
            c = c.darker(110)
        elif self._hover:
            c = c.lighter(108)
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
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._hook_theme()


class _TitleBar(QtWidgets.QWidget):
    def __init__(self, window: "SettingsWindow"):
        super().__init__(window)
        self._window = window
        self._drag: QtCore.QPoint | None = None
        self.setFixedHeight(38)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(9)
        logo = _GlyphBadge(G.APPS, 32, accent=True)
        logo.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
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
        parent=None,
    ):
        super().__init__(parent)
        self.island = island
        self.pages = list(pages)
        self._on_page_toggle = on_page_toggle
        self._on_reload = on_reload
        self._autostart_enabled = autostart_enabled
        self._set_autostart = set_autostart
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
        self.setWindowIcon(QtGui.QIcon(glyph_pixmap(G.APPS, 32, QtGui.QColor("#4f8cff"))))
        self.setFixedSize(self.WINDOW_W, self.WINDOW_H)
        self._center_on_screen()

        self.backdrop = Backdrop()
        self.backdrop.ready.connect(self._on_backdrop)
        self._bd_timer = QtCore.QTimer(self, interval=160, timeout=self._request_backdrop)
        theme.changed.connect(self.update)

        self._build_ui()
        self.sync_from_config()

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

        nav_host = QtWidgets.QWidget(self)
        nav_host.setFixedWidth(174)
        nav = QtWidgets.QVBoxLayout(nav_host)
        nav.setContentsMargins(2, 4, 0, 0)
        nav.setSpacing(4)
        self._nav_defs = [
            ("appearance", G.SUN, "外观"),
            ("island", G.EYE, "灵动岛"),
            ("pages", G.APPS, "页面显示"),
            ("system", G.GEAR, "系统"),
        ]
        self._nav_buttons: list[_NavButton] = []
        for i, (_, glyph, text) in enumerate(self._nav_defs):
            btn = _NavButton(glyph, text, nav_host)
            btn.clicked.connect(lambda _=False, idx=i: self._select_page(idx))
            nav.addWidget(btn)
            self._nav_buttons.append(btn)
        nav.addStretch(1)
        self._nav_buttons[0].setChecked(True)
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
        done = _AccentButton("完成", G.CHECK)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        root.addLayout(footer)

        self._build_appearance_page()
        self._build_island_page()
        self._build_pages_page()
        self._build_system_page()

    def _select_page(self, index: int):
        self.stack.setCurrentIndex(index)

    def _make_page(self, heading: str, subtitle: str = ""):
        area = ScrollArea()
        lay = QtWidgets.QVBoxLayout(area.inner)
        lay.setContentsMargins(20, 16, 20, 18)
        lay.setSpacing(6)
        lay.addWidget(Label(heading, 15.5, W.Bold))
        if subtitle:
            lay.addWidget(Label(subtitle, 11.5, W.Normal, level=2, wrap=True))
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
        self._add_group(lay, [
            SettingRow(G.SUN, "主题", "自动模式会跟随灵动岛背后的明暗切换", self.theme_seg),
        ])
        lay.addStretch(1)

    def _build_island_page(self):
        area, lay = self._make_page("灵动岛")
        self.expand_seg = _SegmentedField(["悬停展开", "常驻展开", "长关"], height=30)
        self.expand_seg.setFixedWidth(310)
        self.expand_seg.changed.connect(self._on_expand_mode_changed)

        self.sw_edge = Switch(bool(self.island.edge_strip))
        self.sw_edge.toggled.connect(self._on_edge_strip)
        self.sw_passthrough = Switch(self.island.passthrough())
        self.sw_passthrough.toggled.connect(self._on_passthrough)
        self.sw_capture = Switch(self.island.capture_visible())
        self.sw_capture.toggled.connect(self._on_capture_changed)
        self.sw_fullscreen = Switch(bool(cfg.get("island.hide_fullscreen", False)))
        self.sw_fullscreen.toggled.connect(self._on_fullscreen_changed)

        self._add_group(lay, [
            SettingRow(G.EYE, "展开方式", "长关后双击灵动岛可恢复悬停展开", self.expand_seg),
            SettingRow(G.MONITOR, "收起时显示极简细边", "收起后只在屏幕边缘保留 4 像素细条", self.sw_edge),
            SettingRow(G.POINTER, "可穿透", "鼠标穿过灵动岛，右键仍可打开菜单", self.sw_passthrough),
            SettingRow(G.IMAGE, "参与截图", "关闭后灵动岛不会出现在截图和录屏中", self.sw_capture),
            SettingRow(G.EYE_OFF, "全屏时隐藏", "游戏或全屏视频时自动隐藏", self.sw_fullscreen),
        ])
        lay.addStretch(1)

    def _build_pages_page(self):
        area, lay = self._make_page("页面显示", "选择显示在顶部导航栏中的页面。取消股票页也会停止行情刷新和提醒。")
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

    # ------------------------------------------------------------------ 应用设置
    @staticmethod
    def _set_switch(sw: Switch, value: bool):
        sw.blockSignals(True)
        sw.setChecked(bool(value))
        sw.blockSignals(False)

    def sync_from_config(self):
        modes = [m for m, _ in THEME_NAMES]
        current = cfg.get("island.theme", "auto")
        self.theme_seg.set_index(modes.index(current) if current in modes else 0)
        expand_modes = ["hover", "always", "never"]
        mode = self.island.expand_mode()
        self.expand_seg.set_index(expand_modes.index(mode) if mode in expand_modes else 0)
        self._set_switch(self.sw_edge, bool(self.island.edge_strip))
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

    def _on_theme_changed(self, index: int):
        mode = THEME_NAMES[index][0]
        cfg.set("island.theme", mode)
        theme.set_mode(mode)

    def _on_expand_mode_changed(self, index: int):
        self.island.set_expand_mode(("hover", "always", "never")[index])

    def _on_edge_strip(self, checked: bool):
        self.island.set_edge_strip(bool(checked))

    def _on_passthrough(self, checked: bool):
        self.island.set_passthrough(bool(checked))

    def _on_capture_changed(self, checked: bool):
        self.island.set_capture_visible(bool(checked))

    def _on_fullscreen_changed(self, checked: bool):
        cfg.set("island.hide_fullscreen", bool(checked))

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
