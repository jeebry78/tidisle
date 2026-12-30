# -*- coding: utf-8 -*-
"""Tidisle 入口：创建服务、页面、灵动岛，把信号连成"活动"提示。"""
from __future__ import annotations

import os
import sys
import time
import traceback
import winreg
from pathlib import Path
from types import SimpleNamespace

from PySide6 import QtCore, QtGui, QtWidgets

from .core import bg
from .core.config import CONFIG_PATH, DATA_DIR, ROOT, cfg, expand

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class Actions(QtCore.QObject):
    """跨页面的动作（热键 / 快捷按钮共用）。"""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._trans_req = -1
        self._trans_show_page = False

    def translate_clipboard(self, show_page: bool = False):
        text = QtGui.QGuiApplication.clipboard().text().strip()
        if not text:
            self.ctx.island.activity({"glyph": _G().TRANSLATE, "title": "剪贴板里没有文字"}, 2.0)
            return
        self.translate_text(text, show_page)

    def translate_text(self, text: str, show_page: bool = False):
        from .ui.theme import G
        text = text.strip()[:4000]
        if not text:
            return
        rid = self.ctx.translate.translate(text)
        self._trans_req = rid
        self._trans_show_page = show_page
        self.ctx.pages["trans"].start(text, rid)
        isl = self.ctx.island
        if show_page:
            isl.expand("trans")
        elif not isl.expanded:
            isl.activity({"glyph": G.TRANSLATE, "title": "翻译中…", "sub": text[:30]}, 20)

    def on_translated(self, rid: int, out: str):
        from .ui.theme import G
        isl = self.ctx.island
        if rid != self._trans_req or isl.expanded:
            return
        first = " ".join(out.split())
        isl.activity({"glyph": G.TRANSLATE, "title": first[:60], "sub": ""}, min(12.0, 3.5 + len(first) * 0.12))

    def on_trans_failed(self, rid: int, err: str):
        from .ui.theme import G
        if rid == self._trans_req and not self.ctx.island.expanded:
            self.ctx.island.activity({"glyph": G.TRANSLATE, "title": "翻译失败", "sub": err}, 4)


def _G():
    from .ui.theme import G
    return G


def _registered_autostart() -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, "tidisle")[0]
    except OSError:
        return ""


def autostart_enabled() -> bool:
    return _registered_autostart().casefold() == _autostart_cmd().casefold()


def _autostart_cmd() -> str:
    launcher = ROOT / "Tidisle.exe"
    if launcher.is_file():
        return f'"{launcher}"'
    pyw = ROOT / "runtime" / "pythonw.exe"
    if pyw.is_file():
        return f'"{pyw}" -B "{ROOT / "run.pyw"}"'
    # 源码/开发版：直接使用当前正在运行的 Python，避免回退到依赖项目内 .venv 的
    # tidisle.vbs。开发目录可能使用外部的 runtime，回退到 VBS 会在开机时提示
    # 找不到运行环境或因编码问题弹出脚本错误。
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    if windowless.is_file():
        exe = windowless
    if exe.is_file():
        return f'"{exe}" -B "{ROOT / "run.pyw"}"'
    wscript = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wscript.exe")
    return f'"{wscript}" "{ROOT / "tidisle.vbs"}"'


def fix_autostart():
    """把旧的 .venv / 旧 runtime pythonw / wscript VBS 自启命令迁移到当前启动入口。"""
    cur = _registered_autostart().casefold()
    if not cur:
        return
    old_python = str(ROOT / ".venv" / "Scripts" / "pythonw.exe").casefold()
    old_runtime = str(ROOT / "runtime" / "pythonw.exe").casefold()
    script = str(ROOT / "run.pyw").casefold()
    vbs = str(ROOT / "tidisle.vbs").casefold()
    desired = _autostart_cmd().casefold()
    if cur != desired and (
        (script in cur and (old_python in cur or old_runtime in cur)) or vbs in cur
    ):
        try:
            set_autostart(True)
        except OSError:
            pass


def set_autostart(on: bool):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "tidisle", 0, winreg.REG_SZ, _autostart_cmd())
        elif autostart_enabled():
            try:
                winreg.DeleteValue(k, "tidisle")
            except OSError:
                pass


def main():
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)
    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Tidisle")
    bg.init()

    lock = QtCore.QLockFile(str(DATA_DIR / "tidisle.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        print("Tidisle 已在运行")
        return 0
    fix_autostart()

    from .services.audio import AudioService, BrightnessService
    from .services.clash import ClashService
    from .services.clipboard import ClipboardService
    from .services.desktop_icons import DesktopIconsService
    from .services.mailcheck import MailCheckService
    from .services.media import MediaService
    from .services.notify import NotifyService
    from .services.system import RadioService, WindowService
    from .services.lyrics import LyricsService
    from .services.translate import TranslateService
    from .services.updater import UpdateService
    from .services.weather import WeatherService, weather_glyph
    from .ui.branding import app_icon
    from .ui.desktop_card import DesktopCard
    from .ui.dock import Dock
    from .ui.island import Island
    from .ui.pages.home import HomePage, MessagesPage
    from .ui.pages.info import WeatherPage
    from .ui.pages.system import ControlsPage, styled_menu
    from .ui.pages.tools import ClipboardPage, TranslatePage
    from .ui.theme import KIND_COLORS, THEME_NAMES, G, theme
    from .version import __version__

    app.setApplicationVersion(__version__)
    app.setWindowIcon(app_icon())
    theme.set_mode(cfg.get("island.theme", "auto"))
    ctx = SimpleNamespace()
    tutorial_win = None
    ctx.media = MediaService()
    ctx.audio = AudioService()
    ctx.brightness = BrightnessService()
    ctx.radio = RadioService()
    ctx.windows = WindowService()
    ctx.notify = NotifyService()
    ctx.weather = WeatherService()
    ctx.clash = ClashService()
    ctx.translate = TranslateService()
    ctx.lyrics = LyricsService()
    ctx.clipboard = ClipboardService()
    ctx.mailcheck = MailCheckService()
    from .live.service import LiveService
    ctx.live = LiveService()
    from .learn.service import LearnService
    ctx.learn = LearnService()
    ctx.updater = UpdateService()
    ctx.actions = Actions(ctx)
    ctx.notify.opener = lambda path: ctx.windows.open_or_focus(path)
    ctx.windows.notice.connect(lambda t: ctx.island and ctx.island.activity({"glyph": _G().MESSAGE, "title": t}, 5.0))
    ctx.island = None

    pages = [HomePage(ctx), MessagesPage(ctx), WeatherPage(ctx), ControlsPage(ctx),
             ClipboardPage(ctx), TranslatePage(ctx)]
    ctx.pages = {p.key: p for p in pages}
    P = ctx.pages

    def peak():
        try:
            return ctx.audio.peak()
        except Exception:  # noqa: BLE001
            return 0.0

    island = Island(pages, peak_fn=peak)
    ctx.island = island
    desktop_card = DesktopCard(screen=island.scr)
    ctx.desktop_card = desktop_card
    compact = island.compact

    def open_dock_item(item):
        path = expand(item.get("path", ""))
        args = item.get("args") or []
        if isinstance(args, str):
            args = args.split()
        result = ctx.windows.open_or_focus(path, item.get("exe"), args)
        if result == "focused" and island.expanded:
            island.collapse()
        elif result == "failed":
            name = item.get("name") or os.path.basename(path) or "应用"
            ctx.windows.notice.emit(f"未能启动 {name}")

    dock = Dock(open_fn=open_dock_item, running_fn=ctx.windows.running_exes)
    ctx.dock = dock
    desktop_icons = DesktopIconsService(app)
    ctx.desktop_icons = desktop_icons

    def on_desktop_icons_changed(hidden: bool):
        island.activity(
            {
                "glyph": G.EYE_OFF if hidden else G.EYE,
                "title": "桌面图标已隐藏" if hidden else "桌面图标已显示",
            },
            1.8,
        )

    desktop_icons.changed.connect(on_desktop_icons_changed)

    def on_desktop_double_clicked(_hidden: bool):
        if tutorial_win is not None:
            tutorial_win.note_desktop_icons()

    desktop_icons.double_clicked.connect(on_desktop_double_clicked)

    # ---------------- 媒体 ----------------
    media_st = {"key": None, "lyr": None, "prev_view": None, "playing": False}
    back_timer = QtCore.QTimer(app, singleShot=True, interval=8000)

    def update_lyrics(m):
        k = ctx.lyrics.key(m) if m.get("title") else None
        if k != media_st["lyr"]:
            media_st["lyr"] = k
            compact.set_lyrics(None)
        if k:
            lyr = ctx.lyrics.get(m)
            if lyr is not None and compact.lyrics is not lyr:
                compact.set_lyrics(lyr)

    def on_lyrics_ready(k):
        if k == media_st["lyr"]:
            update_lyrics(compact.media)
            island._kick()
    ctx.lyrics.ready.connect(on_lyrics_ready)

    def back_to_view():
        # 暂停一段时间后回到原来的收起视图（时间天气 / 小形象）
        if not compact.playing() and media_st["prev_view"] and compact.view == "music":
            compact.set_view(media_st["prev_view"])
            island._kick()
        media_st["prev_view"] = None
    back_timer.timeout.connect(back_to_view)

    def on_media(m):
        compact.set_media(m)
        P["home"].media.set_media(m)
        update_lyrics(m)
        playing = bool(m.get("playing") and m.get("title"))
        key = (m.get("app_id"), m.get("title"), m.get("artist"))
        if cfg.get("media.auto_show", True):
            if playing and (not media_st["playing"] or key != media_st["key"]):
                back_timer.stop()
                if compact.view in ("clock", "pet"):
                    media_st["prev_view"] = compact.view
                    compact.set_view("music")
            elif not playing and media_st["playing"] and media_st["prev_view"]:
                back_timer.start()
        media_st["playing"], media_st["key"] = playing, key
        island._kick()
    ctx.media.changed.connect(on_media)

    def on_cover(img):
        compact.set_cover(img)
        P["home"].media.set_cover(img)
        island._kick()
    ctx.media.cover_changed.connect(on_cover)

    # ---------------- 音量（外部改动也弹出提示，像手机一样） ----------------
    vol_state = {"init": True, "last": None}

    def on_volume(v, muted):
        P["ctl"].set_volume(v, muted)
        P["home"].set_muted(muted)
        key = (round(v, 3), muted)
        if vol_state["init"]:
            vol_state["init"] = False
        elif key != vol_state["last"] and not island.expanded:
            act = {"type": "volume", "glyph": G.MUTE if muted else G.VOLUME, "value": v, "muted": muted}
            if compact.activity and compact.activity.get("type") == "volume":
                compact.update_activity(**act, until=time.monotonic() + 1.8)
            else:
                island.activity(act, 1.8)
            island._kick()
        vol_state["last"] = key
    ctx.audio.volume_changed.connect(on_volume)
    compact.set_view(cfg.get("island.compact_view", "clock"))

    def on_wheel(d):
        v = compact.cycle_view(d)
        cfg.set("island.compact_view", v)
        island._kick()
        if tutorial_win is not None:
            tutorial_win.note_wheel()
    island.wheel_compact.connect(on_wheel)
    ctx.brightness.changed.connect(P["ctl"].set_brightness)
    ctx.radio.changed.connect(P["ctl"].set_radio)

    # ---------------- Clash ----------------
    clash_state = {"mode": None}

    def on_clash(d):
        P["ctl"].set_clash(d)
        m = d.get("mode")
        if d.get("ok") and clash_state["mode"] and m != clash_state["mode"] and not island.expanded:
            names = {"rule": "规则模式", "global": "全局模式", "direct": "直连模式"}
            island.activity({"glyph": G.GLOBE, "title": "Clash", "sub": names.get(m, m)}, 2.2)
        if d.get("ok"):
            clash_state["mode"] = m
    ctx.clash.updated.connect(on_clash)


    # ---------------- 消息提醒 ----------------
    def on_notified(n):
        kind = n.get("kind", "other")
        glyph = {"mail": G.MAIL, "qq": G.CHAT, "wechat": G.MESSAGE}.get(kind, G.BELL)
        sub = "新邮件" if kind == "mail" else (n.get("sender") or "新消息")
        compact.pet.react("surprise")
        P["home"].pet.face.react("surprise")
        island.activity({"glyph": glyph, "color": KIND_COLORS.get(kind, KIND_COLORS["other"]),
                         "title": n.get("name", kind), "sub": sub}, 4.0)
        if P["msg"].active:
            P["msg"].refresh()

    def on_counts(c):
        compact.badges = dict(c)
        island.nav.set_badge("msg", sum(c.values()))
        if P["msg"].active:
            P["msg"].refresh()
        island._kick()
    ctx.notify.notified.connect(on_notified)
    ctx.notify.counts_changed.connect(on_counts)
    island.flash.connect(ctx.notify.on_flash)
    ctx.mailcheck.new_mail.connect(lambda user, n: ctx.notify._emit(
        {"kind": "mail", "name": "邮件", "source": "imap", "time": time.time()}))

    # ---------------- 天气 ----------------
    def on_weather(d):
        P["weather"].set_data(d)
        if d.get("ok") or d.get("temp") is not None:
            g, fam = weather_glyph(d.get("icon"))
            compact.weather = (g, f"{round(d.get('temp', 0))}°", fam)
        island._kick()
    ctx.weather.updated.connect(on_weather)

    # ---------------- 翻译 ----------------
    ctx.translate.finished.connect(ctx.actions.on_translated)
    ctx.translate.failed.connect(ctx.actions.on_trans_failed)

    # ---------------- 实时字幕：收起态显示最新一句 ----------------
    # 收起态两行显示：上面日语、下面中文；有人说话时优先显示，安静几秒后回到原视图（不打断音乐）
    sub_st = {"sid": None}

    def on_partial(jp):
        if jp:
            compact.set_sub(jp=jp)
            island._kick()

    def on_segment(sid, jp):
        if sid != sub_st["sid"]:
            sub_st["sid"] = sid
        compact.set_sub(jp=jp)
        island._kick()

    def on_zh(sid, zh):
        if zh:
            compact.set_sub(zh=zh)
            island._kick()

    def on_running(on):
        compact.set_sub_running(on)
        island._kick()
    ctx.live.partial.connect(on_partial)
    ctx.live.segment.connect(on_segment)
    ctx.live.live_zh.connect(on_zh)
    ctx.live.final_zh.connect(on_zh)
    ctx.live.running_changed.connect(on_running)
    island.play_pause_requested.connect(lambda: ctx.media.play_pause())
    ctx.learn.notice.connect(lambda t: island.activity({"glyph": _G().CHECK, "title": t}, 2.6))
    ctx.live.error.connect(lambda m: island.activity({"glyph": G.LIVE, "title": "实时字幕", "sub": m}, 4))

    # ---------------- 热键 ----------------
    def on_hotkey(name):
        if name == "toggle":
            island.toggle()
        elif name == "translate":
            ctx.actions.translate_clipboard()
        elif name == "clipboard":
            island.toggle("clip")
    island.hotkey.connect(on_hotkey)

    # ---------------- 菜单 / 托盘 ----------------
    def set_page_enabled(key, enabled):
        hidden = list(cfg.get("island.hidden_pages") or [])
        if enabled:
            hidden = [k for k in hidden if k != key]
        elif key not in hidden:
            hidden.append(key)
        cfg.set("island.hidden_pages", hidden)
        island.refresh_pages()

    def refresh_launcher():
        P["home"].build_launcher()
        dock.reload_config()
        if settings_win is not None:
            sync_dock = getattr(settings_win, "_sync_dock_ui", None)
            if callable(sync_dock):
                sync_dock()

    dock.launcher_changed.connect(refresh_launcher)
    dock.apps_pinned.connect(
        lambda count: island.activity(
            {"glyph": G.ADD, "title": f"已固定 {count} 个应用到 Dock"}, 2.2
        )
    )
    dock.notice.connect(
        lambda text: island.activity({"glyph": G.MESSAGE, "title": text}, 2.2)
    )

    def reload_cfg():
        cfg.load()
        island.refresh_pages()
        theme.set_mode(cfg.get("island.theme", "auto"))
        desktop_card.reload_config()
        refresh_launcher()
        desktop_icons.reload_config()
        island.register_hotkeys()
        ctx.weather.refresh()
        island.activity({"glyph": G.CHECK, "title": "配置已重新加载"}, 1.8)

    settings_win = None
    update_dialog = None

    def open_tutorial(*, manual: bool = False):
        nonlocal tutorial_win
        if tutorial_win is not None:
            tutorial_win.show()
            tutorial_win.raise_()
            if manual:
                tutorial_win.activateWindow()
            return
        from .ui.tutorial import TutorialWindow

        state = {
            "island_expanded": lambda: bool(island.expanded),
            "card_expanded": lambda: bool(desktop_card.expanded),
            "card_dragging": lambda: bool(desktop_card.is_dragging_or_snapping()),
            "dock_hover": lambda: bool(dock.has_hovered_icon()),
            "settings_open": lambda: bool(settings_win is not None and settings_win.isVisible()),
        }
        desktop_spot = {"rect": QtCore.QRectF(), "next": 0.0}

        def desktop_blank_rect():
            """给教程一个当前确实能点到桌面空白处的建议区域。"""
            if not desktop_icons.double_click_enabled():
                desktop_spot["rect"] = QtCore.QRectF()
                return QtCore.QRectF()
            if not desktop_spot["rect"].isEmpty():
                return QtCore.QRectF(desktop_spot["rect"])
            now = time.monotonic()
            if now < desktop_spot["next"]:
                return QtCore.QRectF()
            desktop_spot["next"] = now + 0.7
            scr = getattr(island, "scr", None) or QtGui.QGuiApplication.primaryScreen()
            if scr is None:
                return QtCore.QRectF()
            rect = desktop_icons.blank_desktop_rect(scr.availableGeometry())
            if rect.isValid() and not rect.isEmpty():
                desktop_spot["rect"] = QtCore.QRectF(rect)
                return QtCore.QRectF(desktop_spot["rect"])
            return QtCore.QRectF()

        targets = {
            "island": island.tutorial_pill_rect,
            "wheel": island.tutorial_pill_rect,
            "card": desktop_card.tutorial_pill_rect,
            "drag": desktop_card.tutorial_drag_rect,
            "dock": dock.tutorial_target_rect,
            "desktop_icons": desktop_blank_rect,
            "settings": island.tutorial_settings_rect,
        }

        def focus_tutorial_layer(key):
            desktop_card.set_tutorial_raised(key == "card")
            dock.set_tutorial_raised(key == "dock")

        win = TutorialWindow(
            state,
            targets=targets,
            layer_focus=focus_tutorial_layer,
            screen=getattr(island, "scr", None),
        )
        tutorial_win = win

        def cleanup(*_):
            nonlocal tutorial_win
            if tutorial_win is win:
                tutorial_win = None
            cfg.set("tutorial.seen", True)

        win.tutorial_closed.connect(cleanup)
        win.show()
        win.raise_()
        if manual:
            win.activateWindow()

    def open_settings(start_page: str | None = None):
        nonlocal settings_win
        if settings_win is not None:
            if start_page:
                settings_win.select_page(start_page)
            settings_win.showNormal()
            settings_win.raise_()
            settings_win.activateWindow()
            return
        from .ui.settings_window import SettingsWindow

        win = SettingsWindow(
            island,
            pages,
            on_page_toggle=set_page_enabled,
            on_reload=reload_cfg,
            autostart_enabled=autostart_enabled,
            set_autostart=set_autostart,
            updater=ctx.updater,
            desktop_card=desktop_card,
            dock=dock,
            desktop_icons=desktop_icons,
            on_launcher_changed=refresh_launcher,
            start_page=start_page,
        )
        settings_win = win
        win.tutorial_requested.connect(lambda: open_tutorial(manual=True))

        def cleanup(*_):
            nonlocal settings_win
            if settings_win is win:
                settings_win = None

        win.finished.connect(cleanup)
        win.show()
        win.raise_()
        win.activateWindow()

    desktop_card.settings_requested.connect(lambda: open_settings("card"))
    dock.settings_requested.connect(lambda: open_settings("dock"))

    def build_menu(menu: QtWidgets.QMenu):
        menu.addAction("设置…").triggered.connect(lambda: open_settings())
        menu.addAction("新手教程…").triggered.connect(lambda: open_tutorial(manual=True))
        menu.addSeparator()
        pm = menu.addMenu("显示页面")
        for page in pages:
            if page.key != "home":
                action = pm.addAction(page.title)
                action.setCheckable(True)
                action.setChecked(page.key in island.nav.keys())
                action.triggered.connect(lambda checked, k=page.key: set_page_enabled(k, checked))
        cm = menu.addMenu("桌面卡片")
        a = cm.addAction(("✓  " if desktop_card.enabled() else "    ") + "显示桌面卡片")
        a.triggered.connect(lambda: desktop_card.set_enabled(not desktop_card.enabled()))
        cm.addSeparator()
        a = cm.addAction("收起时显示极简细边")
        a.setCheckable(True)
        a.setChecked(desktop_card.edge_strip)
        a.triggered.connect(desktop_card.set_edge_strip)
        cm.addSeparator()
        cm.addAction("回到右侧中央").triggered.connect(lambda _=False: desktop_card.reset_position())
        cm.addSeparator()
        cm.addAction("卡片设置…").triggered.connect(lambda: open_settings("card"))
        dm = menu.addMenu("底部 Dock")
        a = dm.addAction(("✓  " if dock.enabled() else "    ") + "显示 Dock")
        a.triggered.connect(lambda: dock.set_enabled(not dock.enabled()))
        a = dm.addAction(("✓  " if dock.auto_hide() else "    ") + "自动隐藏")
        a.triggered.connect(lambda: dock.set_auto_hide(not dock.auto_hide()))
        dm.addSeparator()
        dm.addAction("Dock 设置…").triggered.connect(lambda: open_settings("dock"))
        try:
            icons_hidden = bool(desktop_icons.icons_hidden())
        except Exception:  # noqa: BLE001
            icons_hidden = False
        menu.addAction("显示桌面图标" if icons_hidden else "隐藏桌面图标").triggered.connect(
            lambda _=False: desktop_icons.toggle_icons()
        )
        menu.addAction("编辑配置 config.json").triggered.connect(lambda: os.startfile(str(CONFIG_PATH)))  # noqa: S606
        menu.addAction("重新加载配置").triggered.connect(reload_cfg)
        tm = menu.addMenu("主题")
        for mode, label in THEME_NAMES:
            a = tm.addAction(("✓  " if cfg.get("island.theme") == mode else "    ") + label)
            a.triggered.connect(lambda _=False, m=mode: (cfg.set("island.theme", m), theme.set_mode(m)))
        em = menu.addMenu("展开方式")
        for mode, label in (("hover", "悬停展开"), ("always", "常驻展开"), ("never", "长关")):
            a = em.addAction(("✓  " if island.expand_mode() == mode else "    ") + label)
            a.triggered.connect(lambda _=False, m=mode: island.set_expand_mode(m))
        a = menu.addAction("收起时显示极简细边")
        a.setCheckable(True)
        a.setChecked(island.edge_strip)
        a.triggered.connect(island.set_edge_strip)
        a = menu.addAction(("✓  " if island.passthrough() else "    ") + "可穿透")
        a.triggered.connect(lambda: island.set_passthrough(not island.passthrough()))
        a = menu.addAction(("✓  " if island.capture_visible() else "    ") + "参与截图")
        a.triggered.connect(lambda: island.set_capture_visible(not island.capture_visible()))
        a = menu.addAction(("✓  " if autostart_enabled() else "    ") + "开机自启")
        a.triggered.connect(lambda: set_autostart(not autostart_enabled()))
        menu.addAction("打开数据目录").triggered.connect(lambda: os.startfile(str(DATA_DIR)))  # noqa: S606
        menu.addSeparator()
        menu.addAction("退出 Tidisle").triggered.connect(app.quit)

    def show_menu(pos):
        m = styled_menu(island)
        build_menu(m)
        island.locks.add("menu")
        m.aboutToHide.connect(lambda: island.locks.discard("menu"))
        m.popup(pos)
    island.menu_requested.connect(show_menu)
    # 导航：「主页」标签放在播放器封面正上方
    def nav_anchor():
        m = P["home"].media
        if m.width() < 10:
            return None
        g = m.mapToGlobal(QtCore.QPoint(m.width() // 2, 0))
        return island.nav.mapFromGlobal(g).x()
    island.nav.anchor_fn = nav_anchor

    # 主页的「保持展开」「可穿透」按钮
    home = P["home"]
    MODE_UI = {"hover": (G.EYE, "悬停展开"), "always": (G.PIN, "常驻展开"), "never": (G.EYE_OFF, "长关")}
    NEXT = {"hover": "always", "always": "never", "never": "hover"}
    # 按钮只在 常驻展开 ↔ 悬停展开 之间切换；长关用双击灵动岛切换
    home.a_pin.clicked.connect(lambda: island.set_expand_mode("hover" if island.expand_mode() == "always" else "always"))
    home.a_pt.clicked.connect(lambda: island.set_passthrough(not island.passthrough()))

    def on_mode(mode):
        # 按钮只表示 常驻展开 / 悬停展开；长关不在按钮上显示
        if mode == "never":
            mode = "hover"
        g, label = MODE_UI.get(mode, MODE_UI["hover"])
        home.a_pin.set_on(mode == "always", g, label)

    def on_pt(on):
        home.a_pt.set_on(on, None, "可穿透")
        if on:
            compact.set_view("pet")            # 穿透时直接显示小形象
            island._kick()
    island.mode_changed.connect(on_mode)
    island.passthrough_changed.connect(on_pt)
    on_mode(island.expand_mode())
    home.a_pt.set_on(island.passthrough(), None, "可穿透")
    if island.passthrough():
        compact.set_view("pet")
    island.nav.add_right_button(G.GEAR, "设置", open_settings)

    tray = QtWidgets.QSystemTrayIcon(app_icon(), app)
    tray.setToolTip("Tidisle 灵动岛")
    tmenu = QtWidgets.QMenu()
    def foreground_island():
        island.set_fullscreen_hidden(False)
        island.showNormal()
        island.expand()
        island.raise_()
        island.request_focus()

    def build_apps_menu(menu):
        import psutil
        menu.clear()
        windows = ctx.windows.list_windows()
        for window in windows:
            action = menu.addAction(window["title"].replace("&", "&&"))
            action.triggered.connect(lambda _, h=window["hwnd"]: ctx.windows.activate(h))
        visible = {w["exe"].lower() for w in windows}
        running = {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
        for exe in cfg.get("apps.restore_hotkey") or {}:
            if exe.lower() in running - visible:
                action = menu.addAction(exe)
                action.triggered.connect(lambda _, e=exe: ctx.windows.restore_running(e))
        if not menu.actions():
            menu.addAction("没有可唤醒的窗口").setEnabled(False)

    def build_tray_menu():
        tmenu.clear()
        tmenu.addAction("唤醒灵动岛").triggered.connect(foreground_island)
        tmenu.addAction("展开 / 收起").triggered.connect(lambda: island.toggle())
        apps_menu = tmenu.addMenu("唤醒应用窗口")
        apps_menu.aboutToShow.connect(lambda: build_apps_menu(apps_menu))
        build_menu(tmenu)

    tmenu.aboutToShow.connect(build_tray_menu)
    tray.setContextMenu(tmenu)
    tray.activated.connect(lambda r: island.toggle() if r == QtWidgets.QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()

    # ---------------- 自动更新 ----------------
    startup_check_pending = False

    def notify_update(title: str, message: str, warning: bool = False):
        if settings_win is not None and settings_win.isVisible():
            return
        if update_dialog is not None and update_dialog.isVisible():
            return
        try:
            icon = (QtWidgets.QSystemTrayIcon.MessageIcon.Warning if warning
                    else QtWidgets.QSystemTrayIcon.MessageIcon.Information)
            tray.showMessage(title, message, icon, 7000)
        except Exception:  # noqa: BLE001
            pass

    def show_update_dialog(info):
        nonlocal update_dialog
        if update_dialog is not None:
            update_dialog.showNormal()
            update_dialog.raise_()
            update_dialog.activateWindow()
            return
        from .ui.update_dialog import UpdateDialog

        win = UpdateDialog(info, ctx.updater)
        update_dialog = win

        def cleanup(*_):
            nonlocal update_dialog
            if update_dialog is win:
                update_dialog = None

        win.finished.connect(cleanup)
        win.show()
        win.raise_()
        win.activateWindow()

    def on_update_available(info):
        if startup_check_pending and (settings_win is None or not settings_win.isVisible()):
            show_update_dialog(info)
        version = str(info.get("version") or "")
        auto_download = bool(cfg.get("update.auto_download", False))
        if ctx.updater.can_install and info.get("installable") and auto_download:
            if ctx.updater.download():
                notify_update("Tidisle 更新", f"发现新版本 v{version}，正在后台下载。")
            return
        if not ctx.updater.can_install:
            notify_update("Tidisle 更新", f"发现新版本 v{version}；可在 设置 → 更新 中打开发布页面下载。")
        elif not info.get("installable"):
            notify_update("Tidisle 更新", f"发现新版本 v{version}，但发布包不完整；请前往 Releases 手动下载。", warning=True)
        else:
            notify_update("Tidisle 更新", f"发现新版本 v{version}，可在 设置 → 更新 中下载。")

    def on_update_downloaded(path):
        version = str((ctx.updater.info or {}).get("version") or "")
        notify_update("Tidisle 更新", f"新版本 v{version} 已下载并通过校验，打开 设置 → 更新 即可安装。")

    def on_update_download_failed(message):
        notify_update("Tidisle 更新", f"下载失败：{message}", warning=True)

    ctx.updater.update_available.connect(on_update_available)
    ctx.updater.download_finished.connect(on_update_downloaded)
    ctx.updater.download_failed.connect(on_update_download_failed)
    ctx.updater.quit_requested.connect(app.quit)

    def on_check_completed():
        nonlocal startup_check_pending
        startup_check_pending = False

    ctx.updater.check_completed.connect(on_check_completed)

    def auto_check_updates(startup: bool = False):
        nonlocal startup_check_pending
        if not cfg.get("update.auto_check", True):
            return
        if ctx.updater.check() and startup:
            startup_check_pending = True

    QtCore.QTimer.singleShot(5000, lambda: auto_check_updates(True))
    try:
        update_interval_h = float(cfg.get("update.check_interval_h", 6) or 0)
    except (TypeError, ValueError):
        update_interval_h = 6.0
    if update_interval_h > 0:
        update_timer = QtCore.QTimer(
            app,
            interval=max(1, int(update_interval_h * 3600 * 1000)),
            timeout=auto_check_updates,
        )
        update_timer.start()

    # ---------------- 收起态：时间天气与小形象每隔几十秒自动轮换 ----------------
    def auto_cycle():
        if island.expanded or island.passthrough() or compact.view not in ("clock", "pet"):
            return
        compact.set_view("pet" if compact.view == "clock" else "clock")
        island._kick()
    cyc = int(cfg.get("island.auto_cycle_s", 30) or 0)
    if cyc > 0:
        QtCore.QTimer(app, interval=cyc * 1000, timeout=auto_cycle).start()

    # ---------------- 全屏时隐藏 ----------------
    def check_fullscreen():
        if not cfg.get("island.hide_fullscreen", True):
            island.set_fullscreen_hidden(False)
            return
        try:
            own = int(island.winId())
            covered = ctx.windows.foreground_covers_monitor(own)
            fullscreen_app = covered and ctx.windows.foreground_is_fullscreen(own)
        except Exception:  # noqa: BLE001
            fullscreen_app = False
        # 桌面卡片和 Dock 固定在桌面最底层，由窗口层叠自然遮挡，不再自动隐藏；
        # 全屏检测只用于决定是否隐藏灵动岛。
        island.set_fullscreen_hidden(fullscreen_app)
    fs_timer = QtCore.QTimer(app, interval=1000, timeout=check_fullscreen)

    # ---------------- 启动 ----------------
    island.show()
    desktop_card.start()
    dock.start()
    desktop_icons.start()
    for s in (ctx.media, ctx.audio, ctx.brightness, ctx.radio, ctx.windows, ctx.notify,
              ctx.weather, ctx.clash, ctx.translate, ctx.clipboard, ctx.mailcheck, ctx.learn):
        try:
            if hasattr(s, "start"):
                s.start()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    fs_timer.start()

    def maybe_show_tutorial():
        if tutorial_win is not None or cfg.get("tutorial.seen", False):
            return
        try:
            if ctx.windows.foreground_is_fullscreen(int(island.winId())):
                QtCore.QTimer.singleShot(3000, maybe_show_tutorial)
                return
        except Exception:  # noqa: BLE001
            pass
        open_tutorial(manual=False)

    QtCore.QTimer.singleShot(1400, maybe_show_tutorial)

    def shutdown():
        try:
            if tutorial_win is not None:
                tutorial_win.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            desktop_card.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            dock.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            desktop_icons.stop()
        except Exception:  # noqa: BLE001
            pass
        ctx.live.stop(wait=True)
        for s in (ctx.media, ctx.audio, ctx.brightness, ctx.radio, ctx.notify,
                  ctx.weather, ctx.clash, ctx.translate, ctx.clipboard, ctx.mailcheck, ctx.learn):
            try:
                s.stop()
            except Exception:  # noqa: BLE001
                pass
        ctx.updater.stop()
        cfg.save()
        lock.unlock()
    app.aboutToQuit.connect(shutdown)
    return app.exec()
