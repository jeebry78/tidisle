import os
import time
import unittest
from unittest import mock

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from tidisle.core.config import DEFAULTS, cfg
from tidisle.services.updater import UpdateService
from tidisle.ui.anim import Spring
from tidisle.ui.island import Island
from tidisle.ui.motion import Motion, play_window_entrance, reduced_motion
from tidisle.ui.nav import NavBar
from tidisle.ui.pages.base import Page
from tidisle.ui.settings_window import (
    SettingsWindow,
    Switch,
    _AccentButton,
    _NavButton,
    _ProgressBar,
    _SettingsNav,
)
from tidisle.ui.theme import G
from tidisle.ui.update_dialog import UpdateDialog
from tidisle.ui.widgets import FocusRing, PillButton, Segmented, Slider


def motion_env(value: str):
    return mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": value}, clear=False)


class _FakeIsland:
    edge_strip = False

    def passthrough(self):
        return False

    def capture_visible(self):
        return True

    def expand_mode(self):
        return "hover"

    def set_expand_mode(self, mode):
        pass

    def set_edge_strip(self, value):
        pass

    def set_passthrough(self, value):
        pass

    def set_capture_visible(self, value):
        pass


class _PageStub:
    def __init__(self, key: str, title: str):
        self.key, self.title, self.glyph = key, title, G.HOME


class MotionTokenTests(unittest.TestCase):
    def test_spring_animates_by_default_and_retargets_from_current_value(self):
        spring = Spring(0.0, *Motion.SEGMENT_SPRING)
        with motion_env("0"):
            spring.to(1.0)
            self.assertEqual(spring.x, 0.0)
            spring.step(0.05)
            mid = spring.x
            self.assertGreater(mid, 0.0)
            self.assertLess(mid, 1.0)
            spring.to(0.0)
            self.assertEqual(spring.x, mid)      # 不回到起点
            for _ in range(20):
                spring.step(0.01)
            self.assertLess(spring.x, mid)

    def test_spring_snaps_when_reduced_motion_is_on(self):
        spring = Spring(0.0, *Motion.TOGGLE_SPRING)
        with motion_env("1"):
            spring.to(1.0)
            self.assertEqual(spring.x, 1.0)
            self.assertEqual(spring.v, 0.0)
            spring.step(0.05)
            self.assertEqual(spring.x, 1.0)

    def test_windows_preference_can_be_overridden_for_tests(self):
        with motion_env("1"):
            self.assertTrue(reduced_motion())
        with motion_env("0"):
            self.assertFalse(reduced_motion())

    def test_window_entrance_uses_tokens_and_respects_reduced_motion(self):
        window = QtWidgets.QWidget()
        with motion_env("1"):
            self.assertIsNone(play_window_entrance(window))
            self.assertEqual(window.windowOpacity(), 1.0)
        with motion_env("0"):
            animation = play_window_entrance(window)
            self.assertIsNotNone(animation)
            self.assertEqual(animation.duration(), Motion.PANEL_ENTER_MS)
            self.assertEqual(animation.easingCurve().type(), Motion.ENTER_EASING)
            self.assertEqual(animation.startValue(), 0.0)
            self.assertEqual(animation.endValue(), 1.0)
            animation.stop()
        window.deleteLater()


class ControlMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_switch_animates_and_sync_snaps(self):
        with motion_env("0"):
            switch = Switch(False)
            self.addCleanup(switch.deleteLater)
            switch.setChecked(True)
            self.assertEqual(switch._shown.target, 1.0)
            self.assertLess(switch._shown.x, 1.0)
            switch.sync_from_checked()
            self.assertEqual(switch._shown.x, 1.0)
            switch._timer.stop()
        with motion_env("1"):
            reduced_switch = Switch(False)
            self.addCleanup(reduced_switch.deleteLater)
            reduced_switch.setChecked(True)
            self.assertEqual(reduced_switch._shown.x, 1.0)
            reduced_switch._timer.stop()

    def test_progress_bar_is_immediate_when_hidden_and_when_reduced(self):
        bar = _ProgressBar()
        self.addCleanup(bar.deleteLater)
        bar.setValue(0.5)
        self.assertEqual(bar.shown.x, 0.5)
        with motion_env("1"):
            bar.setValue(0.75)
        self.assertEqual(bar.shown.x, 0.75)

    def test_custom_controls_are_focusable_and_keyboard_operable(self):
        pill = PillButton("测试按钮", G.CHECK)
        clicked = []
        pill.clicked.connect(lambda: clicked.append(True))
        self.assertEqual(pill.focusPolicy(), QtCore.Qt.FocusPolicy.StrongFocus)
        self.assertEqual(pill.accessibleName(), "测试按钮")
        QTest.keyClick(pill, QtCore.Qt.Key.Key_Space)
        self.assertEqual(clicked, [True])

        slider = Slider(G.VOLUME)
        self.assertEqual(slider.focusPolicy(), QtCore.Qt.FocusPolicy.StrongFocus)
        slider.set_value(0.5, animate=False)
        moved = []
        slider.moved.connect(moved.append)
        with motion_env("1"):
            QTest.keyClick(slider, QtCore.Qt.Key.Key_Right)
        self.assertAlmostEqual(slider.value, 0.55, places=4)
        self.assertEqual(moved, [slider.value])

        segmented = Segmented(["甲", "乙", "丙"])
        changed = []
        segmented.changed.connect(changed.append)
        self.assertEqual(segmented.focusPolicy(), QtCore.Qt.FocusPolicy.StrongFocus)
        with motion_env("1"):
            QTest.keyClick(segmented, QtCore.Qt.Key.Key_Right)
        self.assertEqual(segmented.index, 1)
        self.assertEqual(changed, [1])
        self.assertEqual(segmented.pos_.x, 1.0)
        with motion_env("1"):
            segmented._set_hover(2)
            self.assertEqual(segmented.hover[2].x, 1.0)
            self.assertEqual(segmented.hover[1].x, 0.0)
            segmented._set_hover(-1)
            self.assertEqual(segmented.hover[2].x, 0.0)

        for control in (Switch(), _NavButton(G.GEAR, "系统"), _AccentButton("完成")):
            self.addCleanup(control.deleteLater)
            self.assertEqual(control.focusPolicy(), QtCore.Qt.FocusPolicy.StrongFocus)
            self.assertTrue(control.accessibleName())
            self.assertIsInstance(control._focus_ring, FocusRing)
        pill.deleteLater()
        slider.deleteLater()
        segmented.deleteLater()

    def test_focus_ring_only_appears_for_keyboard_focus(self):
        target = QtWidgets.QWidget()
        target.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        ring = FocusRing(target, radius=8)
        self.addCleanup(target.deleteLater)
        self.assertTrue(ring.isHidden())
        with mock.patch.object(target, "hasFocus", return_value=True):
            QtWidgets.QApplication.sendEvent(
                target,
                QtGui.QFocusEvent(QtCore.QEvent.Type.FocusIn, QtCore.Qt.FocusReason.MouseFocusReason),
            )
            self.assertTrue(ring.isHidden())
            QtWidgets.QApplication.sendEvent(
                target,
                QtGui.QFocusEvent(QtCore.QEvent.Type.FocusIn, QtCore.Qt.FocusReason.TabFocusReason),
            )
            self.assertFalse(ring.isHidden())
            QtWidgets.QApplication.sendEvent(
                target,
                QtGui.QMouseEvent(
                    QtCore.QEvent.Type.MouseButtonPress,
                    QtCore.QPointF(2, 2),
                    QtCore.QPointF(2, 2),
                    QtCore.Qt.MouseButton.LeftButton,
                    QtCore.Qt.MouseButton.LeftButton,
                    QtCore.Qt.KeyboardModifier.NoModifier,
                ),
            )
            self.assertTrue(ring.isHidden())
            # 再模拟一次键盘聚焦后失焦
            QtWidgets.QApplication.sendEvent(
                target,
                QtGui.QFocusEvent(QtCore.QEvent.Type.FocusIn, QtCore.Qt.FocusReason.TabFocusReason),
            )
            QtWidgets.QApplication.sendEvent(
                target,
                QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut, QtCore.Qt.FocusReason.TabFocusReason),
            )
            self.assertTrue(ring.isHidden())

    def test_nav_tab_hover_clears_immediately_on_leave(self):
        nav = NavBar([("home", G.HOME, "主页"), ("msg", G.MESSAGE, "消息")])
        nav.resize(420, 36)
        self.addCleanup(nav.deleteLater)
        self.addCleanup(nav._t.stop)
        rects = nav._rects()

        def move_to(point):
            event = QtGui.QMouseEvent(
                QtCore.QEvent.Type.MouseMove,
                point,
                point,
                QtCore.Qt.MouseButton.NoButton,
                QtCore.Qt.MouseButton.NoButton,
                QtCore.Qt.KeyboardModifier.NoModifier,
            )
            nav.mouseMoveEvent(event)

        move_to(rects[1].center())
        self.assertEqual(nav._hover_i, 1)
        self.assertEqual(nav.hover[1].target, 1.0)
        move_to(rects[0].center())
        self.assertEqual(nav._hover_i, 0)
        self.assertEqual(nav.hover[1].x, 0.0)      # 旧标签立即清除
        self.assertEqual(nav.hover[0].target, 1.0)
        nav.leaveEvent(QtCore.QEvent(QtCore.QEvent.Type.Leave))
        self.assertEqual(nav._hover_i, -1)
        self.assertEqual(nav.hover[0].x, 0.0)
        gear = nav.add_right_button(G.GEAR, "设置", lambda: None)
        self.assertEqual(gear.focusPolicy(), QtCore.Qt.FocusPolicy.NoFocus)


class SettingsMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def make_window(self):
        pages = [_PageStub("home", "主页"), _PageStub("weather", "天气")]
        updater = UpdateService(current_version="1.0.0", can_install=False)
        with mock.patch.dict(cfg.data, island={}, update={}), mock.patch.object(cfg, "save"):
            window = SettingsWindow(
                _FakeIsland(),
                pages,
                on_page_toggle=lambda *args: None,
                on_reload=lambda: None,
                autostart_enabled=lambda: False,
                set_autostart=lambda value: None,
                updater=updater,
            )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window._nav_host._t.stop)
        return window

    def test_settings_controls_have_names_and_nav_slides_between_pages(self):
        window = self.make_window()
        self.assertIsInstance(window._nav_host, _SettingsNav)
        self.assertEqual(window.sw_edge.accessibleName(), "收起时显示极简细边")
        self.assertEqual(window.page_switches["weather"].accessibleName(), "天气")
        self.assertEqual(window.expand_seg.accessibleName(), "展开方式")
        self.assertEqual(window.btn_check_update.accessibleName(), "检查更新")

        with motion_env("1"):
            QTest.keyClick(window._nav_buttons[0], QtCore.Qt.Key.Key_Right)
            self.assertTrue(window._nav_buttons[1].isChecked())
        self.assertEqual(window.stack.currentIndex(), 1)
        self.assertEqual(window._nav_host._marker.target, 1.0)
        self.assertEqual(window._nav_host._marker.x, 1.0)
        window._nav_host._t.stop()
        window._select_page(2)
        self.assertEqual(window.stack.currentIndex(), 2)
        self.assertEqual(window._nav_host._marker.target, 2.0)

    def test_update_dialog_uses_shared_motion_controls(self):
        updater = UpdateService(current_version="1.0.0", can_install=False)
        updater.state = "available"
        updater.info = {
            "version": "1.0.1",
            "date": "2026-12-28",
            "notes": "## v1.0.1 · 2026-12-28\n\n- 修复问题",
            "installable": True,
            "installer": {"name": "tidisle-1.0.1-windows-x64-setup.exe", "size": 123},
            "checksum": {"name": "SHA256SUMS.txt"},
            "html_url": "https://github.com/jeebry78/tidisle/releases/tag/v1.0.1",
        }
        dialog = UpdateDialog(updater.info, updater)
        self.addCleanup(dialog.deleteLater)
        self.assertIsInstance(dialog.btn_primary, _AccentButton)
        self.assertEqual(dialog.btn_primary.text(), "下载更新")
        self.assertEqual(dialog.btn_primary.focusPolicy(), QtCore.Qt.FocusPolicy.StrongFocus)
        self.assertIsInstance(dialog.btn_later._focus_ring, FocusRing)
        self.assertEqual(dialog.btn_later.accessibleName(), "稍后")


class ReducedMotionIslandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def make_island(self):
        page = Page()
        page.key = page.title = "home"
        with mock.patch.dict(cfg.data, island={}), mock.patch.object(cfg, "save"):
            island = Island([page])
        self.addCleanup(island.deleteLater)
        self.addCleanup(island.timer.stop)
        return island

    def test_reset_position_moves_island_to_top_center(self):
        island = self.make_island()
        island.edge = "right"
        island.pos_frac = 0.2
        island.mode = "anchored"
        island._update_geometry(force=True)
        island.reset_position()
        avail = island._avail()
        center = island.body.center() + QtCore.QPointF(island._win_origin)
        self.assertEqual(island.edge, "top")
        self.assertAlmostEqual(island.pos_frac, 0.5)
        self.assertAlmostEqual(center.x(), avail.left() + avail.width() / 2, delta=1.0)
        self.assertAlmostEqual(island.body.top() + island._win_origin.y(), avail.top(), delta=1.0)
        self.assertEqual(cfg.get("island.edge"), "top")
        self.assertAlmostEqual(cfg.get("island.pos"), 0.5)

    def test_wheel_switches_compact_view_even_when_expanded(self):
        island = self.make_island()
        island.expanded = True
        got = []
        island.wheel_compact.connect(got.append)

        class WheelEvent:
            @staticmethod
            def angleDelta():
                return QtCore.QPoint(0, 120)

        island.wheelEvent(WheelEvent())
        self.assertEqual(got, [1])

    def test_wheel_over_expanded_nav_switches_compact_view(self):
        island = self.make_island()
        island.expand()
        got = []
        island.wheel_compact.connect(got.append)

        class WheelEvent:
            @staticmethod
            def angleDelta():
                return QtCore.QPoint(0, 120)

            @staticmethod
            def accept():
                pass

        island.nav.wheelEvent(WheelEvent())
        self.assertEqual(got, [1])

    def test_expand_spring_is_slower_but_still_liquid(self):
        island = self.make_island()
        with motion_env("0"):
            island.expand()
        self.assertTrue(island.expanded)
        self.assertAlmostEqual(island.sw.k, Motion.ISLAND_ENTER_SPRING[0])
        self.assertAlmostEqual(island.sh.k, Motion.ISLAND_ENTER_SPRING[0])
        self.assertEqual(island.timer.interval(), Motion.FRAME_MS)
        island.timer.stop()

    def test_expand_animation_runs_again_after_collapse(self):
        island = self.make_island()

        def advance(ticks: int):
            for _ in range(ticks):
                island._last = time.perf_counter() - 1 / 60
                island._tick()

        with motion_env("0"):
            island.expand()
            self.assertGreater(island.sw.target, island.sw.x + 100)
            advance(120)
            self.assertAlmostEqual(island.sw.x, island.sw.target, places=2)
            self.assertAlmostEqual(island.sh.x, island.sh.target, places=2)

            island.collapse()
            advance(120)
            self.assertLess(island.sw.x, 200)
            self.assertAlmostEqual(island.sw.x, island.sw.target, places=2)

            # 第二次展开必须重新从胶囊尺寸长出来，不能被上一轮的过冲锁存直接设成目标值。
            island.expand()
            width_before_tick = island.sw.x
            self.assertGreater(island.sw.target, width_before_tick + 100)
            advance(1)
            self.assertGreater(island.sw.x, width_before_tick - 5)
            self.assertLess(island.sw.x, island.sw.target - 50)
        island.timer.stop()

    def test_default_collapse_delay_is_shortened(self):
        self.assertEqual(DEFAULTS["island"]["collapse_delay_ms"], 180)
        self.assertLess(Motion.FRAME_MS, 16)

    def test_reduced_motion_expands_instantly_and_keeps_low_rate_refresh(self):
        island = self.make_island()
        with motion_env("1"):
            island.expand()
            island._tick()
        self.assertTrue(island.expanded)
        self.assertFalse(island.content.isHidden())
        self.assertAlmostEqual(island.sw.x, island.sw.target, places=3)
        self.assertAlmostEqual(island.sh.x, island.sh.target, places=3)
        self.assertEqual(island.timer.interval(), 1000)
        island.timer.stop()

    def test_collapse_waits_for_configured_delay(self):
        page = Page()
        page.key = page.title = "home"
        settings = {
            "expand_mode": "hover",
            "hover_expand_ms": 0,
            "collapse_delay_ms": 320,
        }
        with mock.patch.dict(cfg.data, island=settings), mock.patch.object(cfg, "save"):
            island = Island([page])
            self.addCleanup(island.deleteLater)
            self.addCleanup(island.timer.stop)
            island.expand()
            self.assertTrue(island.expanded)
            outside = island.body.center().toPoint() + island._win_origin + QtCore.QPoint(900, 680)
            with mock.patch.object(QtGui.QCursor, "pos", return_value=outside), \
                    mock.patch("tidisle.ui.island.user32.GetAsyncKeyState", return_value=0):
                island._poll_hover()
                self.assertTrue(island.expanded)
                self.assertIsNotNone(island._out_since)
                island._out_since -= 0.5       # 模拟已经离开超过 320ms
                island._poll_hover()
            self.assertFalse(island.expanded)


if __name__ == "__main__":
    unittest.main()
