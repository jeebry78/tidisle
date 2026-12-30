import unittest

import shiboken6
from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from tidisle.ui.tutorial import STEPS, TutorialController, TutorialWindow


class TutorialControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def make_controller(self):
        state = {
            "island_expanded": False,
            "card_expanded": False,
            "card_dragging": False,
            "dock_hover": False,
            "settings_open": False,
        }
        controller = TutorialController(state)
        self.addCleanup(controller.stop)
        return controller, state

    def goto(self, controller, key):
        controller.start()
        controller._timer.stop()
        controller.index = next(i for i, step in enumerate(STEPS) if step["key"] == key)
        controller._enter()
        controller.changed.emit()

    def test_welcome_then_island_hover_step(self):
        controller, state = self.make_controller()
        controller.start()
        controller._timer.stop()
        self.assertEqual(controller.current()["key"], "welcome")
        controller.advance()
        self.assertEqual(controller.current()["key"], "island")
        state["island_expanded"] = False
        controller._poll()
        state["island_expanded"] = True
        controller._poll()
        self.assertEqual(controller.current()["key"], "wheel")

    def test_existing_expanded_state_must_be_reentered(self):
        controller, state = self.make_controller()
        self.goto(controller, "island")
        state["island_expanded"] = True
        controller._poll()
        self.assertEqual(controller.current()["key"], "island")
        state["island_expanded"] = False
        controller._poll()
        state["island_expanded"] = True
        controller._poll()
        self.assertEqual(controller.current()["key"], "wheel")

    def test_wheel_event_advances_only_in_wheel_step(self):
        controller, _ = self.make_controller()
        self.goto(controller, "island")
        controller.note_wheel()
        self.assertEqual(controller.current()["key"], "island")
        self.goto(controller, "wheel")
        controller.note_wheel()
        self.assertEqual(controller.current()["key"], "card")

    def test_card_drag_requires_start_and_release(self):
        controller, state = self.make_controller()
        self.goto(controller, "drag")
        state["card_dragging"] = True
        controller._poll()
        self.assertEqual(controller.current()["key"], "drag")
        state["card_dragging"] = False
        controller._poll()
        self.assertEqual(controller.current()["key"], "dock")

    def test_dock_hover_and_settings_open_advance_to_finish(self):
        controller, state = self.make_controller()
        self.goto(controller, "dock")
        state["dock_hover"] = False
        controller._poll()
        state["dock_hover"] = True
        controller._poll()
        self.assertEqual(controller.current()["key"], "desktop_icons")
        controller.note_desktop_icons()
        self.assertEqual(controller.current()["key"], "settings")
        state["settings_open"] = True
        controller._poll()
        self.assertEqual(controller.current()["key"], "done")

    def test_desktop_double_click_counts_only_in_its_step(self):
        controller, _ = self.make_controller()
        self.goto(controller, "dock")
        controller.note_desktop_icons()
        self.assertEqual(controller.current()["key"], "dock")
        self.goto(controller, "desktop_icons")
        controller.note_desktop_icons()
        self.assertEqual(controller.current()["key"], "settings")

    def test_skip_step_and_finish_signal(self):
        controller, _ = self.make_controller()
        self.goto(controller, "card")
        controller.skip_step()
        self.assertEqual(controller.current()["key"], "drag")
        finished = []
        controller.finished.connect(finished.append)
        self.goto(controller, "done")
        controller.advance()
        self.assertEqual(finished, [True])

    def test_window_uses_glass_tool_flags_and_updates_content(self):
        window = TutorialWindow({})
        self.addCleanup(window.close)
        flags = window.windowFlags()
        self.assertTrue(flags & QtCore.Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(flags & QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertEqual(window._title.text(), "欢迎来到 Tidisle")
        window.controller.start()
        window.controller._timer.stop()
        window._primary.click()
        self.assertEqual(window._title.text(), "唤醒灵动岛")
        self.assertEqual(window._header.step_label.text(), "2 / 9")

    def test_primary_button_completes_and_destroys_window(self):
        window = TutorialWindow({})
        events = []
        window.tutorial_closed.connect(events.append)
        window.show()
        QTest.qWait(20)
        window.controller._timer.stop()
        window.controller.index = len(STEPS) - 1
        window.controller._enter()
        window.controller.changed.emit()
        window._primary.click()
        QTest.qWait(20)
        self.assertEqual(events, [True])
        self.assertFalse(shiboken6.isValid(window))


if __name__ == "__main__":
    unittest.main()
