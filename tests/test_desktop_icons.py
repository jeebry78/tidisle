import os
import unittest
from unittest import mock

from PySide6 import QtWidgets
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
                mock.patch.object(service, "_send_toggle") as toggle:
            service._on_double_click(100, 100)
        toggle.assert_called_once_with(111)
        hit.assert_called_once_with(222, 100, 100)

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

    def test_config_switch_installs_and_removes_mouse_hook(self):
        service = self.make_service()
        with self.enabled(True), \
                mock.patch.object(service, "_install_hook") as install, \
                mock.patch.object(service, "_uninstall_hook") as uninstall:
            service.set_double_click_enabled(False)
            self.assertFalse(cfg.get("desktop.double_click_hide_icons"))
            uninstall.assert_called_once()
            service.set_double_click_enabled(True)
            self.assertTrue(cfg.get("desktop.double_click_hide_icons"))
            install.assert_called_once()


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
