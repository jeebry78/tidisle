import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from tidisle.core.config import cfg
from tidisle.services.desktop_card import CardStore
from tidisle.services.updater import UpdateService
from tidisle.ui.desktop_card import PILL_H, PILL_W, DesktopCard
from tidisle.ui.settings_window import SettingsWindow, _WrappedLabel
from tidisle.ui.theme import G

Qt = QtCore.Qt


class _StubPage:
    def __init__(self, key: str, title: str):
        self.key = key
        self.title = title
        self.glyph = G.HOME


class _FakeIsland:
    edge_strip = False

    def __init__(self):
        self.pages = [_StubPage("home", "主页")]
        self.page_by_key = {page.key: page for page in self.pages}

    def passthrough(self):
        return False

    def capture_visible(self):
        return True

    def expand_mode(self):
        return "hover"

    def set_expand_mode(self, mode):
        pass

    def set_edge_strip(self, on):
        self.edge_strip = bool(on)
        cfg.set("island.edge_strip", bool(on), save=False)

    def set_passthrough(self, on):
        pass

    def set_capture_visible(self, on):
        pass


class DesktopCardUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for override in (
            mock.patch.dict(
                cfg.data,
                {
                    "desktop_card": {
                        "enabled": True,
                        "screen": 0,
                        "screen_name": "",
                        "edge": "right",
                        "pos": 0.5,
                        "hover_expand_ms": 0,
                        "collapse_delay_ms": 0,
                    },
                    "island": {},
                },
            ),
            mock.patch.object(cfg, "save"),
            mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": "1"}),
            # 测试不依赖系统真实鼠标按键状态；否则运行测试时用户按住鼠标会让悬停用例偶发失败。
            mock.patch.object(DesktopCard, "_left_button_down", return_value=False),
        ):
            override.start()
            self.addCleanup(override.stop)

    def new_file(self, name: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture", encoding="utf-8")
        return path

    def make_card(self, paths: list[Path], *, show: bool, desktop_roots=None):
        store = CardStore(self.root / "card-store.json", desktop_roots=desktop_roots)
        store.add([str(path) for path in paths])
        cursor = [QtCore.QPoint(0, 0)]
        card = DesktopCard(store=store, cursor_fn=lambda: cursor[0])

        def cleanup():
            card.close()
            card.deleteLater()
            self.app.processEvents()

        self.addCleanup(cleanup)
        if show:
            card.start()
            QTest.qWait(40)
        return card, store, cursor

    def make_settings(self, card, start_page: str = "card"):
        window = SettingsWindow(
            _FakeIsland(),
            [_StubPage("home", "主页")],
            on_page_toggle=lambda *args: None,
            on_reload=lambda: None,
            autostart_enabled=lambda: False,
            set_autostart=lambda value: None,
            updater=UpdateService(current_version="1.0.0", can_install=False),
            desktop_card=card,
            start_page=start_page,
        )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window._nav_host._t.stop)
        return window

    @staticmethod
    def pill_point(card: DesktopCard) -> QtCore.QPoint:
        return card._pill_global.center().toPoint()

    def hover_in(self, card: DesktopCard, cursor: list[QtCore.QPoint]):
        cursor[0] = self.pill_point(card)
        card._poll_hover()
        card._poll_hover()
        QTest.qWait(90)

    def test_hover_expands_and_outside_collapses(self):
        file = self.new_file("文档.pdf")
        card, _, cursor = self.make_card([file], show=True)
        self.assertFalse(card.expanded)
        self.hover_in(card, cursor)
        self.assertTrue(card.expanded)
        self.assertTrue(card._content.isVisible())
        self.assertEqual(len(card._tiles), 1)
        self.assertFalse(card._empty.isVisible())

        cursor[0] = self.pill_point(card) + QtCore.QPoint(-600, 0)
        card._poll_hover()
        card._poll_hover()
        QTest.qWait(90)
        self.assertFalse(card.expanded)
        self.assertFalse(card._content.isVisible())

    def test_drag_moves_card_and_saves_position(self):
        file = self.new_file("拖动画布.txt")
        card, _, cursor = self.make_card([file], show=True)
        self.hover_in(card, cursor)
        self.assertTrue(card.expanded)
        start_anchor = QtCore.QPointF(card._anchor)
        press = card._pill_global.center().toPoint()
        end = press + QtCore.QPoint(-80, -40)
        cursor[0] = press
        card._drag_press(press)
        card._drag_move(end)
        cursor[0] = end
        card._drag_release()
        QTest.qWait(80)
        self.assertFalse(card.expanded)
        self.assertFalse(card._content.isVisible())
        avail = card._scr.availableGeometry()
        self.assertEqual(card.edge, "right")
        self.assertEqual(cfg.get("desktop_card.edge"), "right")
        self.assertAlmostEqual(card._anchor.x(), avail.right() + 1 - PILL_H / 2, delta=1.0)
        self.assertAlmostEqual(card._anchor.y(), start_anchor.y() - 40, delta=1.0)

        far = card._target_global.center().toPoint() + QtCore.QPoint(-2000, -2000)
        cursor[0] = far
        card._poll_hover()
        card._poll_hover()
        QTest.qWait(80)
        self.assertFalse(card.expanded)

        pill = card._pill_global.center().toPoint()
        end = QtCore.QPoint(avail.left() + 40, avail.top() + avail.height() // 2 + 60)
        cursor[0] = pill
        card._drag_press(pill)
        card._drag_move(end)
        cursor[0] = end
        card._drag_release()
        QTest.qWait(50)
        self.assertFalse(card.expanded)
        self.assertTrue(card._hover_suppressed)
        self.assertEqual(card.edge, "left")
        self.assertEqual(cfg.get("desktop_card.edge"), "left")
        self.assertAlmostEqual(card._anchor.x(), avail.left() + PILL_H / 2, delta=1.0)
        self.assertAlmostEqual(card._anchor.y(), end.y(), delta=1.0)

        cursor[0] = card._pill_global.center().toPoint()
        card._poll_hover()
        card._poll_hover()
        QTest.qWait(50)
        self.assertFalse(card.expanded)

        cursor[0] = card._pill_global.center().toPoint() + QtCore.QPoint(-700, 0)
        card._poll_hover()
        QTest.qWait(20)
        cursor[0] = card._pill_global.center().toPoint()
        card._poll_hover()
        card._poll_hover()
        QTest.qWait(80)
        self.assertTrue(card.expanded)

    def test_snap_anchor_to_four_edges(self):
        file = self.new_file("边缘吸附.txt")
        card, _, _ = self.make_card([file], show=False)
        avail = card._scr.availableGeometry()
        cx = avail.left() + avail.width() / 2.0
        cy = avail.top() + avail.height() / 2.0
        cases = [
            (QtCore.QPointF(avail.left() + PILL_H / 2 + 20, cy), "left", "x", avail.left() + PILL_H / 2),
            (QtCore.QPointF(avail.right() + 1 - PILL_H / 2 - 20, cy), "right", "x", avail.right() + 1 - PILL_H / 2),
            (QtCore.QPointF(cx, avail.top() + PILL_W / 2 + 20), "top", "y", avail.top() + PILL_H / 2),
            (QtCore.QPointF(cx, avail.bottom() + 1 - PILL_W / 2 - 20), "bottom", "y", avail.bottom() + 1 - PILL_H / 2),
        ]
        for point, expected_edge, axis, expected in cases:
            snapped, edge, pos = card._snap_anchor_to_edge(point)
            self.assertEqual(edge, expected_edge)
            self.assertAlmostEqual(getattr(snapped, axis)(), expected, delta=1.0)
            self.assertGreaterEqual(pos, 0.0)
            self.assertLessEqual(pos, 1.0)

    def test_side_edges_use_vertical_pill_and_top_stays_horizontal(self):
        file = self.new_file("竖向小岛.txt")
        card, _, _ = self.make_card([file], show=False)
        avail = card._scr.availableGeometry()
        self.assertEqual(card.edge, "right")
        self.assertAlmostEqual(card._orient.x, 1.0, places=3)
        self.assertAlmostEqual(card._pill_global.width(), PILL_H, delta=0.5)
        self.assertAlmostEqual(card._pill_global.height(), PILL_W, delta=0.5)
        self.assertAlmostEqual(card._anchor.x(), avail.right() + 1 - PILL_H / 2, delta=0.5)

        cfg.data["desktop_card"]["edge"] = "top"
        card.reload_config()
        self.assertEqual(card.edge, "top")
        self.assertAlmostEqual(card._orient.x, 0.0, places=3)
        self.assertAlmostEqual(card._pill_global.width(), PILL_W, delta=0.5)
        self.assertAlmostEqual(card._pill_global.height(), PILL_H, delta=0.5)
        self.assertAlmostEqual(card._anchor.y(), avail.top() + PILL_H / 2, delta=0.5)

        cfg.data["desktop_card"]["edge"] = "left"
        card.reload_config()
        self.assertEqual(card.edge, "left")
        self.assertAlmostEqual(card._orient.x, 1.0, places=3)
        self.assertAlmostEqual(card._pill_global.width(), PILL_H, delta=0.5)
        self.assertAlmostEqual(card._pill_global.height(), PILL_W, delta=0.5)
        self.assertAlmostEqual(card._anchor.x(), avail.left() + PILL_H / 2, delta=0.5)

    def test_snap_to_top_rotates_vertical_pill_back_to_horizontal(self):
        file = self.new_file("旋转吸附.txt")
        card, _, cursor = self.make_card([file], show=True)
        card._poll.stop()
        avail = card._scr.availableGeometry()
        press = card._pill_global.center().toPoint()
        end = QtCore.QPoint(
            avail.left() + int(avail.width() * 0.65),
            avail.top() + 80,
        )
        with mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": "0"}):
            cursor[0] = press
            card._drag_press(press)
            card._drag_move(end)
            cursor[0] = end
            QTest.qWait(20)
            card._drag_release()
            self.assertTrue(card._snapping)
            saw_rotation = False
            for _ in range(260):
                QTest.qWait(5)
                if 0.05 < card._orient.x < 0.95:
                    saw_rotation = True
                if not card._snapping:
                    break
            self.assertFalse(card._snapping)
            self.assertTrue(saw_rotation)
            self.assertEqual(card.edge, "top")
            self.assertAlmostEqual(card._orient.x, 0.0, places=2)
            self.assertAlmostEqual(card._pill_global.width(), PILL_W, delta=1.0)
            self.assertAlmostEqual(card._pill_global.height(), PILL_H, delta=1.0)
            self.assertAlmostEqual(card._anchor.y(), avail.top() + PILL_H / 2, delta=1.0)
            self.assertEqual(card._liquid_edge, "top")
            body = card._shape_rect.translated(QtCore.QPointF(card._win_origin))
            self.assertAlmostEqual(card._body_gap("top", body), 0.0, delta=1.5)

    def test_docked_liquid_has_surface_tension_and_breaks_into_drip(self):
        file = self.new_file("液态吸附.txt")
        card, _, cursor = self.make_card([file], show=True)
        card._poll.stop()
        avail = card._scr.availableGeometry()
        center = card._pill_global.center()
        line = avail.right() + 1
        edge_global = QtCore.QPointF(line - 0.5, center.y() + PILL_W / 2.0 + 6.0)
        self.assertEqual(card._liquid_edge, "right")
        self.assertTrue(card.path.contains(edge_global - QtCore.QPointF(card._win_origin)))
        self.assertGreaterEqual(
            card.path.boundingRect().translated(QtCore.QPointF(card._win_origin)).right(),
            line - 0.5,
        )

        press = center.toPoint()
        with mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": "0"}):
            cursor[0] = press
            card._drag_press(press)
            cursor[0] = press + QtCore.QPoint(-36, 0)
            card._drag_move(cursor[0])
            for _ in range(8):
                QTest.qWait(8)
            self.assertTrue(card._window_dragging)
            self.assertEqual(card._liquid_edge, "right")
            self.assertEqual(card._drips, [])

            cursor[0] = press + QtCore.QPoint(-94, 0)
            card._drag_move(cursor[0])
            for _ in range(20):
                QTest.qWait(8)
                if card._liquid_edge is None and card._drips:
                    break
            self.assertIsNone(card._liquid_edge)
            self.assertTrue(card._drips)
            self.assertFalse(card._neck_s.target)
            card._drag_release()
            card._finish_snap_now()

    def test_expanded_card_docks_flush_with_screen_edge(self):
        file = self.new_file("贴边展开.txt")
        card, _, cursor = self.make_card([file], show=True)
        self.hover_in(card, cursor)
        self.assertTrue(card.expanded)
        avail = card._scr.availableGeometry()
        self.assertEqual(card._liquid_edge, "right")
        self.assertAlmostEqual(card._target_global.right(), avail.right() + 1, delta=0.5)
        self.assertGreaterEqual(
            card.path.boundingRect().translated(QtCore.QPointF(card._win_origin)).right(),
            avail.right() + 0.5,
        )
        self.assertTrue(card._content.isVisible())

    def test_drag_snaps_with_spring_and_squash(self):
        file = self.new_file("弹簧吸附.txt")
        card, _, cursor = self.make_card([file], show=True)
        avail = card._scr.availableGeometry()
        press = card._pill_global.center().toPoint()
        end = QtCore.QPoint(avail.left() + 120, avail.top() + avail.height() // 2 + 60)
        with mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": "0"}):
            cursor[0] = press
            card._drag_press(press)
            card._drag_move(end)
            cursor[0] = end
            card._drag_release()
            self.assertTrue(card._snapping)
            self.assertIn("snap", card.locks)
            saw_squash = False
            for _ in range(160):
                QTest.qWait(10)
                if card._snap_squash > 0.2:
                    saw_squash = True
                if not card._snapping:
                    break
            self.assertFalse(card._snapping)
            self.assertTrue(saw_squash)
            self.assertEqual(card.edge, "left")
            self.assertEqual(cfg.get("desktop_card.edge"), "left")
            self.assertAlmostEqual(card._anchor.x(), avail.left() + PILL_H / 2, delta=1.0)
            self.assertAlmostEqual(card._orient.x, 1.0, places=2)
            self.assertAlmostEqual(card._pill_global.width(), PILL_H, delta=1.0)
            self.assertAlmostEqual(card._pill_global.height(), PILL_W, delta=1.0)
            self.assertFalse(card.expanded)

    def test_drop_non_desktop_items_keeps_references(self):
        original = self.new_file("原文件.txt")
        dropped = self.new_file("拖入文件.png")
        missing = self.root / "不存在.txt"
        card, store, _ = self.make_card([original], show=True)
        mime = QtCore.QMimeData()
        mime.setUrls([
            QtCore.QUrl.fromLocalFile(str(dropped)),
            QtCore.QUrl.fromLocalFile(str(missing)),
        ])
        enter = QtGui.QDragEnterEvent(
            QtCore.QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        card.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        self.assertIn("drag", card.locks)
        self.assertTrue(card.expanded)
        QTest.qWait(70)

        drop = QtGui.QDropEvent(
            QtCore.QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        card.dropEvent(drop)
        self.assertTrue(drop.isAccepted())
        self.assertNotIn("drag", card.locks)
        self.assertIn(str(dropped), store.items)
        self.assertIn(str(original), store.items)
        self.assertNotIn(str(missing), store.items)
        self.assertTrue(original.exists())
        self.assertTrue(dropped.exists())

    def test_drop_from_desktop_moves_item_into_card_library(self):
        desktop = self.root / "Desktop"
        desktop.mkdir()
        desktop_file = desktop / "桌面收纳测试.txt"
        desktop_file.write_text("desktop item", encoding="utf-8")
        external = self.new_file("外部文件.txt")
        card, store, _ = self.make_card([], show=True, desktop_roots=[desktop])
        mime = QtCore.QMimeData()
        mime.setUrls([
            QtCore.QUrl.fromLocalFile(str(desktop_file)),
            QtCore.QUrl.fromLocalFile(str(external)),
        ])
        enter = QtGui.QDragEnterEvent(
            QtCore.QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        card.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        QTest.qWait(70)
        drop = QtGui.QDropEvent(
            QtCore.QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        card.dropEvent(drop)
        self.assertTrue(drop.isAccepted())

        self.assertFalse(desktop_file.exists())
        self.assertTrue(external.exists())
        self.assertTrue(store.library.is_dir())
        self.assertEqual(len(store.items), 2)
        self.assertIn(str(external), store.items)
        stored = next(path for path in store.items if path != str(external))
        self.assertTrue(store.is_managed(stored))
        self.assertTrue(Path(stored).exists())
        self.assertEqual(Path(stored).read_text(encoding="utf-8"), "desktop item")
        self.assertEqual(len(card._tiles), 2)

    def test_add_paths_without_drag_keeps_desktop_reference(self):
        desktop = self.root / "Desktop"
        desktop.mkdir()
        picked = desktop / "自己选择的文件.txt"
        picked.write_text("keep", encoding="utf-8")
        card, store, _ = self.make_card([], show=True, desktop_roots=[desktop])
        result = card.add_paths([str(picked)])
        self.assertEqual(result.moved, [])
        self.assertTrue(picked.exists())
        self.assertEqual(store.items, [str(picked)])

    def test_existing_desktop_reference_is_not_auto_moved_on_start(self):
        desktop = self.root / "Desktop"
        desktop.mkdir()
        old_ref = desktop / "之前加入的引用.txt"
        old_ref.write_text("still here", encoding="utf-8")
        card, store, _ = self.make_card([old_ref], show=True, desktop_roots=[desktop])
        self.assertTrue(old_ref.exists())
        self.assertEqual(store.items, [str(old_ref)])

    def test_missing_remove_and_clear_keep_sources(self):
        gone = self.new_file("稍后删除.txt")
        folder = self.root / "资料文件夹"
        folder.mkdir()
        keep = self.new_file("保留.txt")
        card, store, cursor = self.make_card([gone, folder, keep], show=True)
        self.hover_in(card, cursor)
        self.assertTrue(card.expanded)

        gone.unlink()
        card._ensure_items_current()
        tile = next(tile for tile in card._tiles if tile.path == str(gone))
        self.assertTrue(tile.missing)

        self.assertTrue(card.remove_path(str(folder)))
        self.assertTrue(folder.is_dir())
        self.assertNotIn(str(folder), store.items)
        self.assertTrue(card.clear_items())
        self.assertEqual(store.items, [])
        self.assertTrue(keep.exists())
        self.assertTrue(folder.is_dir())
        self.assertTrue(card._empty.isVisible())
        self.assertFalse(card._scroll.isVisible())

    def test_settings_card_description_is_fully_sized(self):
        file = self.new_file("设置说明.txt")
        card, _, _ = self.make_card([file], show=False)
        window = self.make_settings(card, "card")
        window.show()
        QTest.qWait(80)
        subtitle = next(
            label for label in window.findChildren(_WrappedLabel)
            if label.text().startswith("桌面上的液态玻璃小岛")
        )
        self.assertGreater(subtitle.width(), 200)
        self.assertGreaterEqual(subtitle.height(), subtitle.heightForWidth(subtitle.width()))
        lay = subtitle.parentWidget().layout()
        widgets = [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget() is not None]
        next_widget = widgets[widgets.index(subtitle) + 1]
        self.assertLessEqual(subtitle.geometry().bottom(), next_widget.geometry().top() + 1)
        window.hide()

    def test_edge_strip_settings_are_separate_for_island_and_card(self):
        file = self.new_file("细边开关.txt")
        card, _, cursor = self.make_card([file], show=True)
        card._poll.stop()
        avail = card._scr.availableGeometry()
        window = self.make_settings(card, "island")
        pages = {
            key: window.stack.widget(index)
            for index, (key, _, _) in enumerate(window._nav_defs)
        }
        self.assertFalse(pages["appearance"].isAncestorOf(window.sw_edge))
        self.assertTrue(pages["island"].isAncestorOf(window.sw_edge))
        self.assertTrue(pages["card"].isAncestorOf(window.sw_card_edge))
        self.assertFalse(pages["island"].isAncestorOf(window.sw_card_edge))
        self.assertFalse(card.edge_strip)

        window.sw_edge.setChecked(True)
        QTest.qWait(90)
        self.assertTrue(cfg.get("island.edge_strip"))
        self.assertFalse(cfg.get("desktop_card.edge_strip"))
        self.assertFalse(card.edge_strip)
        self.assertFalse(card._strip_resting())
        self.assertGreater(min(card._shape_rect.width(), card._shape_rect.height()), 30.0)

        window.sw_card_edge.setChecked(True)
        QTest.qWait(90)
        self.assertTrue(cfg.get("desktop_card.edge_strip"))
        self.assertTrue(card.edge_strip)
        self.assertTrue(card._strip_resting())
        self.assertLessEqual(min(card._shape_rect.width(), card._shape_rect.height()), 4.7)
        strip_rect = card.path.boundingRect().translated(QtCore.QPointF(card._win_origin))
        self.assertAlmostEqual(strip_rect.center().x(), avail.right() + 1 - 2.0, delta=1.0)
        self.assertEqual(card._liquid_edge, "right")

        cursor[0] = strip_rect.center().toPoint()
        card._poll_hover()
        card._poll_hover()
        QTest.qWait(90)
        self.assertTrue(card.expanded)
        cursor[0] = strip_rect.center().toPoint() + QtCore.QPoint(-600, -100)
        card._poll_hover()
        card._poll_hover()
        QTest.qWait(120)
        self.assertFalse(card.expanded)
        self.assertTrue(card._strip_resting())
        self.assertLessEqual(min(card._shape_rect.width(), card._shape_rect.height()), 4.7)

        window.sw_card_edge.setChecked(False)
        QTest.qWait(90)
        self.assertFalse(cfg.get("desktop_card.edge_strip"))
        self.assertTrue(cfg.get("island.edge_strip"))
        self.assertGreater(min(card._shape_rect.width(), card._shape_rect.height()), 30.0)

        window.sw_edge.setChecked(False)
        QTest.qWait(60)
        self.assertFalse(cfg.get("island.edge_strip"))

    def test_strip_drag_restores_capsule_and_settles_back_to_strip(self):
        file = self.new_file("细边拖动.txt")
        card, _, cursor = self.make_card([file], show=True)
        card._poll.stop()
        cfg.data["desktop_card"]["edge_strip"] = True
        card.refresh_edge_strip()
        QTest.qWait(60)
        self.assertTrue(card._strip_resting())
        strip_rect = card.path.boundingRect().translated(QtCore.QPointF(card._win_origin))
        press = strip_rect.center().toPoint()
        end = press + QtCore.QPoint(-80, 0)
        cursor[0] = press
        card._drag_press(press)
        card._drag_move(end)
        cursor[0] = end
        QTest.qWait(50)
        self.assertTrue(card._window_dragging)
        self.assertFalse(card.expanded)
        self.assertGreater(min(card._shape_rect.width(), card._shape_rect.height()), 30.0)

        card._drag_release()
        QTest.qWait(80)
        self.assertFalse(card._window_dragging)
        self.assertEqual(card.edge, "right")
        self.assertTrue(card._strip_resting())
        self.assertLessEqual(min(card._shape_rect.width(), card._shape_rect.height()), 4.7)

    def test_drag_expanded_card_turns_into_cursor_capsule(self):
        file = self.new_file("拖拽收起.txt")
        card, _, cursor = self.make_card([file], show=True)
        self.hover_in(card, cursor)
        self.assertTrue(card.expanded)
        card._poll.stop()
        press = card._target_global.center().toPoint()
        end = press + QtCore.QPoint(70, 35)
        cursor[0] = press
        card._drag_press(press)
        cursor[0] = end
        card._drag_move(end)
        QTest.qWait(40)
        self.assertTrue(card._window_dragging)
        self.assertFalse(card.expanded)
        self.assertFalse(card._content.isVisible())
        self.assertAlmostEqual(card._progress.x, 0.0, delta=0.05)
        self.assertAlmostEqual(card._pill_global.center().x(), end.x(), delta=1.0)
        self.assertAlmostEqual(card._pill_global.center().y(), end.y(), delta=1.0)
        self.assertAlmostEqual(card._shape_rect.width(), PILL_H, delta=1.0)
        card._drag_release()
        QTest.qWait(40)
        self.assertFalse(card._window_dragging)
        self.assertFalse(card.expanded)

    def test_drag_from_expanded_state_keeps_mouse_grab_after_content_hides(self):
        card, _, cursor = self.make_card([], show=True)
        card._poll.stop()
        card.expand()
        QTest.qWait(120)
        self.assertTrue(card.expanded)
        press = card._target_global.center().toPoint()
        first = press + QtCore.QPoint(40, 20)
        cursor[0] = first
        card._drag_press(press)
        card._drag_move(first)
        self.assertTrue(card._window_dragging)
        self.assertFalse(card.expanded)
        self.assertFalse(card._content.isVisible())
        self.assertTrue(card._mouse_grabbed)
        self.assertIs(QtWidgets.QWidget.mouseGrabber(), card)

        end = press + QtCore.QPoint(90, 50)
        cursor[0] = end
        card._drag_move(end)
        self.assertAlmostEqual(card._pill_global.center().x(), end.x(), delta=1.5)
        self.assertAlmostEqual(card._pill_global.center().y(), end.y(), delta=1.5)
        card._drag_release()
        self.assertFalse(card._mouse_grabbed)
        self.assertIsNone(QtWidgets.QWidget.mouseGrabber())

    def test_hover_expands_when_pointer_moves_onto_card_during_snap(self):
        file = self.new_file("吸附后悬停.txt")
        card, _, cursor = self.make_card([file], show=True)
        card._poll.stop()
        avail = card._scr.availableGeometry()
        with mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": "0"}):
            press = card._pill_global.center().toPoint()
            end = QtCore.QPoint(avail.left() + 120, avail.top() + avail.height() // 2 + 60)
            cursor[0] = press
            card._drag_press(press)
            card._drag_move(end)
            cursor[0] = end
            card._drag_release()
            self.assertTrue(card._snapping)

            # 指针在吸附过程中离开卡片，抑制解除；随后移到卡片最终落点。
            cursor[0] = QtCore.QPoint(avail.right() - 5, avail.top() + 5)
            card._poll_hover()
            self.assertFalse(card._hover_suppressed)
            cursor[0] = card._snap_final_anchor.toPoint()
            card._poll_hover()
            self.assertFalse(card.expanded)

            card._finish_snap_now()
            self.assertFalse(card._hover_suppressed)
            cursor[0] = card._pill_global.center().toPoint()
            card._poll_hover()
            card._poll_hover()
            self.assertTrue(card.expanded)

    def test_settings_card_page_controls_card(self):
        file = self.new_file("设置页文件.txt")
        card, store, _ = self.make_card([file], show=False)
        window = SettingsWindow(
            _FakeIsland(),
            [_StubPage("home", "主页")],
            on_page_toggle=lambda *args: None,
            on_reload=lambda: None,
            autostart_enabled=lambda: False,
            set_autostart=lambda value: None,
            updater=UpdateService(current_version="1.0.0", can_install=False),
            desktop_card=card,
            start_page="card",
        )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window._nav_host._t.stop)
        card_index = next(i for i, nav in enumerate(window._nav_defs) if nav[0] == "card")
        self.assertEqual(window.stack.currentIndex(), card_index)
        self.assertEqual(window.card_count_label.text(), "已保存 1 项")
        self.assertTrue(window.sw_card.isChecked())

        window._on_card_enabled(False)
        self.assertFalse(cfg.get("desktop_card.enabled"))
        self.assertFalse(card.isVisible())
        window._on_card_enabled(True)
        self.assertTrue(cfg.get("desktop_card.enabled"))
        self.assertTrue(card.isVisible())

        window._reset_card_position()
        self.assertEqual(cfg.get("desktop_card.edge"), "right")
        self.assertAlmostEqual(cfg.get("desktop_card.pos"), 0.5, places=3)
        avail = card._scr.availableGeometry()
        self.assertAlmostEqual(card._pill_global.center().x(), avail.right() + 1 - PILL_H / 2, delta=1.0)
        self.assertAlmostEqual(card._pill_global.center().y(), avail.top() + avail.height() / 2, delta=1.0)

        extra = self.new_file("追加.png")
        window._add_card_selection([str(extra)])
        self.assertIn(str(extra), store.items)
        self.assertEqual(window.card_count_label.text(), "已保存 2 项")

    def test_card_stays_on_desktop_layer_below_normal_windows(self):
        card, _, _ = self.make_card([], show=False)
        flags = card.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowStaysOnBottomHint)
        self.assertFalse(flags & Qt.WindowType.WindowStaysOnTopHint)


if __name__ == "__main__":
    unittest.main()
