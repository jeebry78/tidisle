import os
import unittest
from unittest import mock

from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from test_dock import _FakeIsland, _StubPage
from tidisle.core.config import cfg
from tidisle.services import desktop_icons as mod
from tidisle.services.desktop_icons import DesktopIconsService
from tidisle.services.updater import UpdateService
from tidisle.ui.glass import Backdrop
from tidisle.ui.settings_window import SettingsWindow


class _FakeU:
    def __init__(self, *, hit=1234, root=1234, visible=True):
        self.hit = hit
        self.root = root
        self.visible = visible

    def WindowFromPoint(self, point):
        return self.hit

    def GetAncestor(self, hwnd, flag):
        return self.root

    def IsWindowVisible(self, hwnd):
        return self.visible


class DesktopIconsLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        patch = mock.patch.object(cfg, "save")
        patch.start()
        self.addCleanup(patch.stop)

    def make_service(self):
        service = DesktopIconsService()
        self.addCleanup(service.stop)
        return service

    @staticmethod
    def enabled(enabled=True):
        return mock.patch.dict(cfg.data, {"desktop": {"double_click_hide_icons": enabled}})

    def test_double_click_desktop_blank_toggles_icons(self):
        service = self.make_service()
        with self.enabled(), \
                mock.patch.object(mod, "_u", _FakeU()), \
                mock.patch.object(mod, "_class_name", lambda hwnd: "WorkerW"), \
                mock.patch.object(
                    service, "_find_desktop_windows", return_value=(111, 222, 333)
                ), \
                mock.patch.object(service, "_point_hits_icon", return_value=False) as hit, \
                mock.patch.object(service, "_send_toggle", return_value=True) as toggle:
            service._on_double_click(100, 100)
        toggle.assert_called_once_with(111)
        hit.assert_called_once_with(222, 100, 100)

    def test_double_click_emits_gesture_signal(self):
        service = self.make_service()
        clicks = []
        service.double_clicked.connect(clicks.append)
        with self.enabled(), \
                mock.patch.object(mod, "_u", _FakeU()), \
                mock.patch.object(mod, "_class_name", lambda hwnd: "WorkerW"), \
                mock.patch.object(
                    service, "_find_desktop_windows", return_value=(111, 222, 333)
                ), \
                mock.patch.object(service, "_point_hits_icon", return_value=False), \
                mock.patch.object(service, "_send_toggle", return_value=True):
            service._on_double_click(100, 100)
        self.assertEqual(clicks, [True])

    def test_blank_desktop_rect_finds_uncovered_area(self):
        service = self.make_service()
        with self.enabled(), \
                mock.patch.object(mod, "_u", _FakeU()), \
                mock.patch.object(mod, "_class_name", lambda hwnd: "WorkerW"), \
                mock.patch.object(
                    service, "_find_desktop_windows", return_value=(111, 222, 333)
                ), \
                mock.patch.object(service, "_point_hits_icon", return_value=False):
            rect = service.blank_desktop_rect(QtCore.QRect(0, 0, 1000, 800), 400, 200)
        self.assertTrue(rect.isValid())
        self.assertTrue(QtCore.QRect(0, 0, 1000, 800).contains(rect))
        self.assertEqual((rect.width(), rect.height()), (400, 200))

    def test_blank_desktop_rect_skips_covered_desktop(self):
        service = self.make_service()
        with self.enabled(), \
                mock.patch.object(mod, "_u", _FakeU()), \
                mock.patch.object(mod, "_class_name", lambda hwnd: "Chrome_WidgetWin_1"), \
                mock.patch.object(
                    service, "_find_desktop_windows", return_value=(111, 222, 333)
                ):
            rect = service.blank_desktop_rect(QtCore.QRect(0, 0, 1000, 800), 400, 200)
        self.assertTrue(rect.isEmpty())

    def test_double_click_on_desktop_icon_is_not_intercepted(self):
        service = self.make_service()
        with self.enabled(), \
                mock.patch.object(mod, "_u", _FakeU()), \
                mock.patch.object(mod, "_class_name", lambda hwnd: "WorkerW"), \
                mock.patch.object(
                    service, "_find_desktop_windows", return_value=(111, 222, 333)
                ), \
                mock.patch.object(service, "_point_hits_icon", return_value=True), \
                mock.patch.object(service, "_send_toggle") as toggle:
            service._on_double_click(100, 100)
        toggle.assert_not_called()

    def test_double_click_while_icons_hidden_shows_them(self):
        service = self.make_service()
        with self.enabled(), \
                mock.patch.object(mod, "_u", _FakeU(visible=False)), \
                mock.patch.object(mod, "_class_name", lambda hwnd: "Progman"), \
                mock.patch.object(
                    service, "_find_desktop_windows", return_value=(111, 222, 333)
                ), \
                mock.patch.object(service, "_point_hits_icon") as hit, \
                mock.patch.object(service, "_send_toggle") as toggle:
            service._on_double_click(100, 100)
        toggle.assert_called_once_with(111)
        hit.assert_not_called()

    def test_double_click_on_other_window_is_ignored(self):
        service = self.make_service()
        with self.enabled(), \
                mock.patch.object(mod, "_u", _FakeU()), \
                mock.patch.object(mod, "_class_name", lambda hwnd: "Chrome_WidgetWin_1"), \
                mock.patch.object(
                    service, "_find_desktop_windows", return_value=(111, 222, 333)
                ), \
                mock.patch.object(service, "_send_toggle") as toggle:
            service._on_double_click(100, 100)
        toggle.assert_not_called()

    def test_double_click_can_be_disabled(self):
        service = self.make_service()
        with self.enabled(False), \
                mock.patch.object(service, "_find_desktop_windows") as find, \
                mock.patch.object(service, "_send_toggle") as toggle:
            service._on_double_click(100, 100)
        find.assert_not_called()
        toggle.assert_not_called()

    def test_toggle_sends_shell_command_and_emits_change(self):
        service = self.make_service()
        fake = mock.Mock()
        states = []
        service.changed.connect(states.append)
        with mock.patch.object(mod, "_u", fake), \
                mock.patch.object(service, "icons_hidden", side_effect=[False, True]):
            result = service._send_toggle(321)
        self.assertTrue(result)
        fake.SendMessageW.assert_called_once_with(
            321, mod.WM_COMMAND, mod.IDM_SHOW_DESKTOP_ICONS, 0
        )
        self.assertEqual(states, [True])

    def test_icons_hidden_uses_listview_visibility(self):
        service = self.make_service()
        with mock.patch.object(service, "_find_desktop_windows", return_value=(1, 2, 3)), \
                mock.patch.object(mod, "_u", _FakeU(visible=False)):
            self.assertTrue(service.icons_hidden())
        with mock.patch.object(service, "_find_desktop_windows", return_value=(1, 2, 3)), \
                mock.patch.object(mod, "_u", _FakeU(visible=True)):
            self.assertFalse(service.icons_hidden())

    def test_config_switch_starts_and_stops_mouse_polling(self):
        service = self.make_service()
        with self.enabled(True), \
                mock.patch.object(service, "_start_listener") as start, \
                mock.patch.object(service, "_stop_listener") as stop:
            service.set_double_click_enabled(False)
            self.assertFalse(cfg.get("desktop.double_click_hide_icons"))
            stop.assert_called_once()
            service.set_double_click_enabled(True)
            self.assertTrue(cfg.get("desktop.double_click_hide_icons"))
            start.assert_called_once()
        self.assertFalse(hasattr(service, "_hook"))

    def test_polling_detects_double_click_without_global_hook(self):
        service = self.make_service()
        service._timer.stop()
        states = iter([0x8000, 0, 0, 0x8000])

        class MouseU:
            def GetAsyncKeyState(self, vk):
                return next(states, 0)

            def GetCursorPos(self, point):
                point._obj.x, point._obj.y = 100, 200
                return 1

        with self.enabled(True), mock.patch.object(mod, "_u", MouseU()), \
                mock.patch.object(service, "_on_double_click") as click:
            for _ in range(4):
                service._poll_mouse()
            QTest.qWait(10)
        click.assert_called_once_with(100, 200)


class _FakeDesktopIcons:
    def __init__(self, enabled=True):
        self.enabled = bool(enabled)
        self.calls = []

    def double_click_enabled(self):
        return self.enabled

    def set_double_click_enabled(self, value):
        self.enabled = bool(value)
        self.calls.append(bool(value))


class DesktopIconsSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        patches = [
            mock.patch.object(cfg, "save"),
            mock.patch.dict(cfg.data, {"desktop": {"double_click_hide_icons": True}}),
            mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": "1"}),
            mock.patch.object(Backdrop, "start", lambda self: None),
            mock.patch.object(Backdrop, "request", lambda *args, **kwargs: None),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def make_window(self, service):
        window = SettingsWindow(
            _FakeIsland(),
            [_StubPage("home", "主页")],
            on_page_toggle=lambda *args: None,
            on_reload=lambda: None,
            autostart_enabled=lambda: False,
            set_autostart=lambda value: None,
            updater=UpdateService(current_version="1.0.0", can_install=False),
            desktop_icons=service,
            start_page="appearance",
        )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window._nav_host._t.stop)
        return window

    def test_appearance_double_click_switch_controls_service(self):
        service = _FakeDesktopIcons(True)
        window = self.make_window(service)
        pages = {
            key: window.stack.widget(index)
            for index, (key, _, _) in enumerate(window._nav_defs)
        }
        self.assertTrue(pages["appearance"].isAncestorOf(window.sw_desktop_icons))
        self.assertFalse(pages["island"].isAncestorOf(window.sw_desktop_icons))
        self.assertTrue(window.sw_desktop_icons.isChecked())

        window.sw_desktop_icons.setChecked(False)
        QTest.qWait(20)
        self.assertEqual(service.calls, [False])
        self.assertFalse(service.enabled)

        window.sw_desktop_icons.setChecked(True)
        QTest.qWait(20)
        self.assertEqual(service.calls, [False, True])
        self.assertTrue(service.enabled)

    def test_appearance_double_click_switch_writes_config_without_service(self):
        window = self.make_window(None)
        window.sw_desktop_icons.setChecked(False)
        QTest.qWait(20)
        self.assertFalse(cfg.get("desktop.double_click_hide_icons"))
        window.sw_desktop_icons.setChecked(True)
        QTest.qWait(20)
        self.assertTrue(cfg.get("desktop.double_click_hide_icons"))


if __name__ == "__main__":
    unittest.main()
