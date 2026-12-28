# -*- coding: utf-8 -*-
"""发现新版本时的主题化更新窗口。

启动后自动检查发现新版本时弹出；窗口沿用 Tidisle 的玻璃背景、主题色板与字体。
用户可以选择稍后、下载更新，并在下载校验完成后决定是否重启安装。
"""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.changelog import plain_changes, release_changes
from .branding import app_icon
from .glass import Backdrop
from .motion import play_window_entrance, reduced_motion
from .settings_window import _AccentButton, _BrandBadge, _ProgressBar, _WrappedLabel
from .theme import G, W, theme
from .widgets import Card, IconButton, Label, PillButton, ScrollArea, painter

Qt = QtCore.Qt


class _Header(QtWidgets.QWidget):
    def __init__(self, dialog: "UpdateDialog"):
        super().__init__(dialog)
        self._dialog = dialog
        self._drag: QtCore.QPoint | None = None
        self.setFixedHeight(36)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(_BrandBadge(32))
        title = Label("Tidisle 更新", 16, W.Bold)
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(title)
        lay.addStretch(1)
        close = IconButton(G.CLOSE, 32, 13, "关闭")
        close.clicked.connect(dialog.close)
        lay.addWidget(close)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self._dialog.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self._dialog.move(e.globalPosition().toPoint() - self._drag)
            self._dialog._request_backdrop(urgent=True)
            self._dialog.update()
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag = None
        super().mouseReleaseEvent(e)


class UpdateDialog(QtWidgets.QDialog):
    """启动时自动检查到新版本后弹出的更新提醒。"""

    WINDOW_W = 620
    WINDOW_H = 580
    CARD_MARGIN = 14
    CARD_RADIUS = 24

    def __init__(self, info: dict, updater, parent=None):
        super().__init__(parent)
        self.info = dict(info or {})
        self.updater = updater
        self._win_origin = QtCore.QPoint(0, 0)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("Tidisle 更新")
        self.setWindowIcon(app_icon())
        self.setFixedSize(self.WINDOW_W, self.WINDOW_H)
        self._entrance_pending = True
        self.setWindowOpacity(1.0 if reduced_motion() else 0.0)

        self.backdrop = Backdrop()
        self.backdrop.ready.connect(self._on_backdrop)
        self._bd_timer = QtCore.QTimer(self, interval=160, timeout=self._request_backdrop)
        theme.changed.connect(self.update)

        self._build_ui()
        self.updater.changed.connect(self._sync)
        self.updater.download_progress.connect(self._on_progress)
        self._sync()
        self._fit_height()
        self._center_on_screen()

    # ------------------------------------------------------------------ 窗口 / 背景
    def _center_on_screen(self):
        scr = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
        if scr is None:
            return
        geo = scr.availableGeometry()
        w = min(self.width(), max(540, geo.width() - 32))
        h = min(self.height(), max(420, geo.height() - 32))
        if self.width() != w or self.height() != h:
            self.setFixedSize(w, h)
        x = geo.x() + (geo.width() - w) // 2
        y = geo.y() + (geo.height() - h) // 2
        self.move(max(geo.x(), x), max(geo.y(), y))

    def showEvent(self, e):
        super().showEvent(e)
        self.backdrop.hwnd = int(self.winId())
        self.backdrop.self_exclude = True
        self.backdrop.start()
        self._bd_timer.start()
        self._request_backdrop(urgent=True)
        if self._entrance_pending:
            self._entrance_pending = False
            play_window_entrance(self)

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

    def closeEvent(self, e):
        self._bd_timer.stop()
        self.backdrop.stop()
        super().closeEvent(e)

    def done(self, r: int):
        self._bd_timer.stop()
        self.backdrop.stop()
        super().done(r)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        info = self.info or self.updater.info or {}
        version = str(info.get("version") or "")
        date = str(info.get("date") or "")
        changes = plain_changes(release_changes(info))
        notes = "\n".join(f"•  {line}" for line in changes) if changes else "暂无更新说明。"

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(34, 26, 34, 24)
        root.setSpacing(8)
        root.addWidget(_Header(self))

        self.headline = Label(f"发现新版本 v{version}", 20, W.Bold)
        root.addWidget(self.headline)
        sub = f"当前版本 v{self.updater.current_version}"
        if date:
            sub += f" · 发布于 {date}"
        self.subline = Label(sub, 12, W.Normal, level=2)
        root.addWidget(self.subline)
        self.status = _WrappedLabel("", 12, level=2)
        root.addWidget(self.status)

        card = Card(radius=16, alpha=0.9)
        clay = QtWidgets.QVBoxLayout(card)
        clay.setContentsMargins(18, 14, 18, 14)
        clay.setSpacing(6)
        clay.addWidget(Label("更新内容", 13.5, W.Bold))
        self.notes_scroll = ScrollArea()
        self.notes_scroll.setMinimumHeight(80)
        self.notes_scroll.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )
        nlay = QtWidgets.QVBoxLayout(self.notes_scroll.inner)
        nlay.setContentsMargins(0, 0, 4, 0)
        nlay.setSpacing(0)
        self.notes = _WrappedLabel(notes, 12.5, level=2)
        nlay.addWidget(self.notes)
        nlay.addStretch(1)
        clay.addWidget(self.notes_scroll)
        root.addWidget(card)
        root.addStretch(1)

        self._progress_host = QtWidgets.QWidget(self)
        progress_row = QtWidgets.QHBoxLayout(self._progress_host)
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(12)
        self.progress = _ProgressBar()
        self.progress_label = Label(
            "",
            11.5,
            W.Normal,
            level=3,
            align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        self.progress_label.setMinimumWidth(150)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_label)
        root.addWidget(self._progress_host)

        actions = QtWidgets.QHBoxLayout()
        actions.setContentsMargins(0, 6, 0, 0)
        actions.setSpacing(10)
        actions.addStretch(1)
        self.btn_later = PillButton("稍后", parent=self, height=32)
        self.btn_later.clicked.connect(self.close)
        self.btn_cancel_update = PillButton("取消下载", G.CLOSE, parent=self, height=32)
        self.btn_cancel_update.clicked.connect(self.updater.cancel_download)
        self.btn_primary = _AccentButton("下载更新", G.DOWN)
        self.btn_primary.clicked.connect(self._primary)
        actions.addWidget(self.btn_later)
        actions.addWidget(self.btn_cancel_update)
        actions.addWidget(self.btn_primary)
        root.addLayout(actions)

    def _fit_height(self):
        """让更新内容卡片贴合实际内容，长更新日志在卡片内滚动。"""
        width = max(220, self.width() - 34 * 2 - 18 * 2 - 18)
        notes_height = self.notes.heightForWidth(width)
        self.notes_scroll.setFixedHeight(min(max(notes_height + 8, 72), 240))
        self.layout().activate()
        target = self.sizeHint().height()
        self.setFixedHeight(min(max(target, 420), 620))

    def _primary(self):
        if self.updater.state == "available":
            self.updater.download()
        elif self.updater.state == "ready":
            self.updater.install()

    def _sync(self):
        up = self.updater
        state = up.state
        info = self.info or up.info or {}
        version = str(info.get("version") or "")
        headline = "更新提醒"
        status = "更新状态已变化，可前往 设置 → 更新 查看。"
        if state == "available":
            headline = f"发现新版本 v{version}"
            if up.message and up.message != f"发现新版本 v{version}":
                status = up.message
            else:
                status = "点击「下载更新」开始下载；完成后会校验 SHA-256，再由你决定是否重启安装。"
        elif state == "downloading":
            headline = f"正在下载 v{version}…"
            status = "更新包正在后台下载，完成后会校验 SHA-256。"
        elif state == "ready":
            headline = f"新版本 v{version} 已就绪"
            if up.message and ("失败" in up.message or "无法" in up.message):
                status = up.message
            else:
                status = "已通过 SHA-256 校验。点击「重启并安装」会关闭 Tidisle，安装完成后自动重新打开。"
        elif state == "installing":
            headline = "正在重启并安装…"
            status = "Tidisle 即将退出，安装完成后会自动重新打开。"
        self.headline.setText(headline)
        self.status.setText(status)

        self.btn_primary.setVisible(state in ("available", "ready"))
        if state == "available":
            self.btn_primary.set_text("下载更新", G.DOWN)
        elif state == "ready":
            self.btn_primary.set_text("重启并安装", G.REFRESH)
        self.btn_later.setVisible(state != "installing")
        self.btn_cancel_update.setVisible(state == "downloading")
        downloading = state == "downloading"
        self._progress_host.setVisible(downloading)
        if downloading:
            self._apply_progress(up.progress_done, up.progress_total)

    def _apply_progress(self, done: int, total: int):
        done = max(0, int(done or 0))
        total = max(0, int(total or 0))
        ratio = (done / total) if total > 0 else 0.0
        self.progress.setValue(ratio)
        if total > 0:
            percent = max(0, min(100, int(ratio * 100)))
            self.progress_label.setText(
                f"{done / 1048576:.1f} / {total / 1048576:.1f} MB · {percent}%"
            )
        else:
            self.progress_label.setText(f"已下载 {done / 1048576:.1f} MB")

    def _on_progress(self, done: int, total: int):
        if self.updater.state == "downloading":
            self._progress_host.setVisible(True)
            self._apply_progress(done, total)
