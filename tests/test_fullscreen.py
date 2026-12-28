import ctypes
import unittest
from ctypes import wintypes
from unittest import mock

from PySide6 import QtWidgets

from tidisle.services import system as mod


class _FakeUser32:
    def __init__(self, *, rect=(0, 0, 1920, 1080), monitor=(0, 0, 1920, 1080), style=0):
        self.rect = rect
        self.monitor = monitor
        self.style = style

    def GetForegroundWindow(self):
        return 100

    def GetShellWindow(self):
        return 999

    def GetWindowLongPtrW(self, hwnd, index):
        return self.style

    def IsWindow(self, hwnd):
        return True

    def IsWindowVisible(self, hwnd):
        return True

    def IsIconic(self, hwnd):
        return False

    def GetWindowRect(self, hwnd, ptr):
        target = ptr._obj
        target.left, target.top, target.right, target.bottom = self.rect
        return 1

    def MonitorFromWindow(self, hwnd, flags):
        return 1

    def GetMonitorInfoW(self, monitor, ptr):
        target = ptr._obj
        target.rcMonitor.left, target.rcMonitor.top, target.rcMonitor.right, target.rcMonitor.bottom = self.monitor
        return 1


class FullscreenDetectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def ask(self, fake, *, fullscreen_state, method):
        service = mod.WindowService()
        with mock.patch.object(mod, "_u32", fake), \
                mock.patch.object(mod, "_pid", return_value=service._own_pid + 1), \
                mock.patch.object(mod, "_class", return_value="SDL_app"), \
                mock.patch.object(
                    mod, "_shell_fullscreen_active", return_value=fullscreen_state
                ):
            return getattr(service, method)()

    def test_busy_state_is_not_treated_as_exclusive_fullscreen(self):
        self.assertFalse(mod._is_fullscreen_notification_state(mod.QUNS_BUSY))
        self.assertFalse(mod._is_fullscreen_notification_state(5))
        self.assertTrue(
            mod._is_fullscreen_notification_state(mod.QUNS_RUNNING_D3D_FULL_SCREEN)
        )
        self.assertTrue(
            mod._is_fullscreen_notification_state(mod.QUNS_PRESENTATION_MODE)
        )
        self.assertTrue(mod._is_fullscreen_notification_state(mod.QUNS_APP))

    def test_framed_window_filling_monitor_hides_card_and_dock_only(self):
        fake = _FakeUser32(style=0x00C00000 | 0x00040000)
        covers = self.ask(fake, fullscreen_state=False, method="foreground_covers_monitor")
        fullscreen = self.ask(
            fake, fullscreen_state=False, method="foreground_is_fullscreen"
        )
        self.assertTrue(covers)
        self.assertFalse(fullscreen)

    def test_borderless_monitor_filling_window_hides_island_too(self):
        fake = _FakeUser32(style=0x96000000)
        covers = self.ask(fake, fullscreen_state=False, method="foreground_covers_monitor")
        fullscreen = self.ask(
            fake, fullscreen_state=False, method="foreground_is_fullscreen"
        )
        self.assertTrue(covers)
        self.assertTrue(fullscreen)

    def test_real_fullscreen_app_hides_island_too(self):
        fake = _FakeUser32(style=0x00C00000 | 0x00040000)
        self.assertTrue(
            self.ask(fake, fullscreen_state=True, method="foreground_covers_monitor")
        )
        self.assertTrue(
            self.ask(fake, fullscreen_state=True, method="foreground_is_fullscreen")
        )

    def test_window_must_cover_its_monitor(self):
        fake = _FakeUser32(rect=(100, 100, 1500, 900), monitor=(0, 0, 1920, 1080))
        self.assertFalse(
            self.ask(fake, fullscreen_state=True, method="foreground_covers_monitor")
        )
        self.assertFalse(
            self.ask(fake, fullscreen_state=True, method="foreground_is_fullscreen")
        )

    def test_maximized_captioned_window_needs_fullscreen_app_state(self):
        fake = _FakeUser32(style=0x01000000 | 0x00C00000)
        self.assertTrue(
            self.ask(fake, fullscreen_state=False, method="foreground_covers_monitor")
        )
        self.assertFalse(
            self.ask(fake, fullscreen_state=False, method="foreground_is_fullscreen")
        )

    def test_own_foreground_keeps_previous_external_cover(self):
        service = mod.WindowService()
        fake = _FakeUser32()
        with mock.patch.object(mod, "_u32", fake), \
                mock.patch.object(mod, "_class", return_value="SDL_app"), \
                mock.patch.object(
                    mod, "_shell_fullscreen_active", return_value=False
                ):
            with mock.patch.object(mod, "_pid", return_value=service._own_pid + 1):
                self.assertTrue(service.foreground_covers_monitor())
            with mock.patch.object(mod, "_pid", return_value=service._own_pid):
                self.assertTrue(service.foreground_covers_monitor())
                self.assertFalse(service.foreground_is_fullscreen())

    def test_own_foreground_without_previous_external_window_does_not_hide(self):
        service = mod.WindowService()
        fake = _FakeUser32()
        with mock.patch.object(mod, "_u32", fake), \
                mock.patch.object(mod, "_pid", return_value=service._own_pid), \
                mock.patch.object(mod, "_class", return_value="SDL_app"):
            self.assertFalse(service.foreground_covers_monitor())


if __name__ == "__main__":
    unittest.main()
