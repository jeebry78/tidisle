import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from tidisle.core.config import DEFAULTS, cfg
from tidisle.services import launcher
from tidisle.services.updater import UpdateService
from tidisle.ui.dock import Dock
from tidisle.ui.glass import Backdrop
from tidisle.ui.settings_window import SettingsWindow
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


class DockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.apps = []
        for name, title in (("alpha.exe", "Alpha"), ("beta.exe", "Beta"), ("gamma.exe", "Gamma")):
            path = self.root / name
            path.write_bytes(b"fixture exe")
            self.apps.append({"name": title, "path": str(path)})
        self.data = {
            "dock": {
                "enabled": True,
                "auto_hide": True,
                "hide_delay_ms": 0,
                "screen_name": "",
            },
            "launcher": [dict(item) for item in self.apps],
            "island": {},
            "desktop_card": {
                "enabled": True,
                "screen": 0,
                "screen_name": "",
                "edge": "right",
                "pos": 0.5,
                "hover_expand_ms": 0,
                "collapse_delay_ms": 0,
            },
        }
        self.data_patch = mock.patch.dict(cfg.data, self.data)
        self.data_patch.start()
        self.addCleanup(self.data_patch.stop)
        self.save_patch = mock.patch.object(cfg, "save")
        self.save_patch.start()
        self.addCleanup(self.save_patch.stop)
        self.motion_patch = mock.patch.dict(os.environ, {"TIDISLE_REDUCED_MOTION": "1"})
        self.motion_patch.start()
        self.addCleanup(self.motion_patch.stop)
        self.backdrop_patches = [
            mock.patch.object(Backdrop, "start", lambda self: None),
            mock.patch.object(Backdrop, "request", lambda *args, **kwargs: None),
        ]
        for patch in self.backdrop_patches:
            patch.start()
            self.addCleanup(patch.stop)

    def make_dock(self, *, auto_hide: bool | None = None, running_fn=None):
        if auto_hide is not None:
            cfg.data["dock"]["auto_hide"] = bool(auto_hide)
        opened = []
        cursor = [QtCore.QPoint(5, 5)]
        dock = Dock(
            open_fn=lambda item: opened.append(dict(item)),
            running_fn=running_fn or (lambda: set()),
            cursor_fn=lambda: cursor[0],
        )

        def cleanup():
            dock.close()
            dock.deleteLater()
            self.app.processEvents()

        self.addCleanup(cleanup)
        dock.start()
        QTest.qWait(50)
        dock._poll.stop()
        return dock, opened, cursor

    def make_settings(self, dock):
        window = SettingsWindow(
            _FakeIsland(),
            [_StubPage("home", "主页")],
            on_page_toggle=lambda *args: None,
            on_reload=lambda: None,
            autostart_enabled=lambda: False,
            set_autostart=lambda value: None,
            updater=UpdateService(current_version="1.0.0", can_install=False),
            dock=dock,
            start_page="dock",
        )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window._nav_host._t.stop)
        return window

    def test_always_mode_shows_dock_and_hover_magnifies(self):
        dock, opened, cursor = self.make_dock(
            auto_hide=False, running_fn=lambda: {"alpha.exe"}
        )
        self.assertTrue(dock.isVisible())
        self.assertAlmostEqual(dock._reveal.x, 1.0, places=2)
        self.assertEqual(len(dock._entries), 3)
        self.assertGreater(dock._body_rect.width(), 100.0)
        self.assertIn("alpha.exe", dock._running)

        center = dock._icon_center_global(1).toPoint()
        cursor[0] = center
        dock._poll_cursor()
        dock._poll_cursor()
        QTest.qWait(40)
        self.assertEqual(dock._hover_i, 1)
        self.assertGreater(dock._mag[1].x, 1.3)
        self.assertAlmostEqual(dock._mag[0].x, 1.0, places=2)
        self.assertAlmostEqual(dock._mag[2].x, 1.0, places=2)
        self.assertEqual(dock._hover_index_at(center), 1)

        local = dock.mapFromGlobal(center)
        QTest.mouseClick(
            dock,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            local,
        )
        QTest.qWait(20)
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0]["name"], "Beta")

        # 移到另一个图标后，只有新指向的图标放大，之前的那个恢复原尺寸。
        second = dock._icon_center_global(2).toPoint()
        cursor[0] = second
        dock._poll_cursor()
        dock._poll_cursor()
        QTest.qWait(60)
        self.assertEqual(dock._hover_i, 2)
        self.assertGreater(dock._mag[2].x, 1.3)
        self.assertAlmostEqual(dock._mag[1].x, 1.0, places=2)
        self.assertAlmostEqual(dock._mag[0].x, 1.0, places=2)

    def test_autohide_reveals_at_bottom_and_hides_after_leaving(self):
        dock, _, cursor = self.make_dock(auto_hide=True)
        self.assertTrue(dock.isVisible())
        self.assertTrue(dock._hidden_handle())
        self.assertAlmostEqual(dock._reveal.x, 0.0, places=2)

        hot = dock._hot_zone()
        cursor[0] = hot.center().toPoint()
        dock._poll_cursor()
        self.assertGreaterEqual(dock._reveal.target, 0.5)
        self.assertAlmostEqual(dock._reveal.x, 1.0, places=2)
        self.assertFalse(dock._hidden_handle())

        cursor[0] = QtCore.QPoint(5, 5)
        dock._poll_cursor()
        dock._poll_cursor()
        self.assertLess(dock._reveal.target, 0.5)
        self.assertAlmostEqual(dock._reveal.x, 0.0, places=2)
        self.assertTrue(dock._hidden_handle())

    def test_reload_config_rebuilds_launcher_items(self):
        dock, _, _ = self.make_dock(auto_hide=False)
        self.assertEqual(len(dock._entries), 3)
        old_width = dock.width()
        cfg.data["launcher"] = [dict(self.apps[0])]
        dock.reload_config()
        QTest.qWait(20)
        self.assertEqual(len(dock._entries), 1)
        self.assertEqual(dock._entries[0].name, "Alpha")
        self.assertLess(dock.width(), old_width)

    def test_empty_launcher_renders_without_items(self):
        cfg.data["launcher"] = []
        dock, _, _ = self.make_dock(auto_hide=False)
        self.assertEqual(dock._entries, [])
        self.assertEqual(dock._mag, [])
        self.assertTrue(dock.isVisible())
        canvas = QtGui.QImage(dock.size(), QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(QtCore.Qt.GlobalColor.transparent)
        dock.render(canvas)
        self.assertGreater(canvas.height(), 50)

    def test_dock_defaults_to_enabled_and_auto_hide(self):
        self.assertTrue(DEFAULTS["dock"]["enabled"])
        self.assertTrue(DEFAULTS["dock"]["auto_hide"])

    def test_settings_dock_page_controls_dock(self):
        dock, _, _ = self.make_dock(auto_hide=False)
        window = self.make_settings(dock)
        self.assertIn("dock", [nav[0] for nav in window._nav_defs])
        index = next(i for i, nav in enumerate(window._nav_defs) if nav[0] == "dock")
        self.assertEqual(window.stack.currentIndex(), index)
        self.assertTrue(window.sw_dock.isChecked())
        self.assertEqual(window.dock_mode_seg.index, 1)
        self.assertEqual(window.dock_app_count_label.text(), "3 个固定应用")

        window.sw_dock.setChecked(False)
        QTest.qWait(30)
        self.assertFalse(cfg.get("dock.enabled"))
        self.assertFalse(dock.isVisible())
        window.sw_dock.setChecked(True)
        QTest.qWait(50)
        self.assertTrue(cfg.get("dock.enabled"))
        self.assertTrue(dock.isVisible())

        window.dock_mode_seg.set_index(0, emit=True)
        QTest.qWait(30)
        self.assertTrue(cfg.get("dock.auto_hide"))
        self.assertTrue(dock.auto_hide())

    def test_settings_dock_page_adds_and_removes_fixed_apps(self):
        dock, _, _ = self.make_dock(auto_hide=False)
        window = self.make_settings(dock)
        extra = self.root / "delta.exe"
        extra.write_bytes(b"fixture exe")

        self.assertEqual(window._add_dock_app_paths([str(extra)]), 1)
        self.assertEqual(len(cfg.get("launcher")), 4)
        self.assertEqual(cfg.get("launcher")[-1]["name"], "delta")
        self.assertEqual(len(dock._entries), 4)
        self.assertEqual(window.dock_app_count_label.text(), "4 个固定应用")
        self.assertEqual(window._dock_apps_lay.count(), 4)

        self.assertEqual(window._add_dock_app_paths([str(extra)]), 0)
        self.assertEqual(len(cfg.get("launcher")), 4)

        self.assertTrue(window._remove_dock_app(3))
        self.assertEqual(len(cfg.get("launcher")), 3)
        self.assertEqual(len(dock._entries), 3)
        self.assertEqual(window.dock_app_count_label.text(), "3 个固定应用")
        self.assertEqual(window._dock_apps_lay.count(), 3)

    def test_dragging_other_folder_app_to_dock_pins_without_moving_source(self):
        dock, _, _ = self.make_dock(auto_hide=True)
        dock._poll.stop()
        dropped = self.root / "zeta.lnk"
        dropped.write_bytes(b"fixture shortcut")
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(str(dropped))])
        enter = QtGui.QDragEnterEvent(
            QtCore.QPoint(12, 12),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dock.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        self.assertEqual(enter.dropAction(), Qt.DropAction.CopyAction)
        self.assertGreaterEqual(dock._reveal.target, 0.5)

        pinned, changed, notices = [], [], []
        dock.apps_pinned.connect(pinned.append)
        dock.launcher_changed.connect(lambda: changed.append(True))
        dock.notice.connect(notices.append)
        drop = QtGui.QDropEvent(
            QtCore.QPointF(12, 12),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dock.dropEvent(drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual(pinned, [1])
        self.assertEqual(changed, [True])
        self.assertEqual(notices, [])
        self.assertEqual(len(dock._entries), 4)
        self.assertEqual(cfg.get("launcher")[-1]["name"], "zeta")
        self.assertTrue(dropped.exists())

        duplicate = QtGui.QDropEvent(
            QtCore.QPointF(12, 12),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dock.dropEvent(duplicate)
        self.assertEqual(pinned, [1])
        self.assertEqual(len(cfg.get("launcher")), 4)
        self.assertEqual(notices, ["这些应用已经在 Dock 中"])
        self.assertTrue(dropped.exists())

    def test_dragging_desktop_shortcut_moves_it_into_dock_library(self):
        dock, _, _ = self.make_dock(auto_hide=False)
        desktop = self.root / "Desktop"
        desktop.mkdir()
        source = desktop / "pinned.lnk"
        source.write_bytes(b"fixture shortcut")
        library = self.root / "dock_items"
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(str(source))])
        pinned, changed, notices = [], [], []
        dock.apps_pinned.connect(pinned.append)
        dock.launcher_changed.connect(lambda: changed.append(True))
        dock.notice.connect(notices.append)
        with mock.patch.object(
            launcher, "system_desktop_roots", return_value=[str(desktop)]
        ), mock.patch.object(launcher, "DOCK_LIBRARY_DIR", library):
            drop = QtGui.QDropEvent(
                QtCore.QPointF(12, 12),
                Qt.DropAction.CopyAction,
                mime,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            dock.dropEvent(drop)
        self.assertFalse(source.exists())
        stored = library / "pinned.lnk"
        self.assertTrue(stored.is_file())
        items = cfg.get("launcher")
        self.assertEqual(len(items), 4)
        self.assertEqual(items[-1]["name"], "pinned")
        self.assertEqual(launcher.path_key(items[-1]["path"]), launcher.path_key(str(stored)))
        self.assertEqual(len(dock._entries), 4)
        self.assertEqual(pinned, [1])
        self.assertEqual(changed, [True])
        self.assertEqual(notices, [])
        self.assertTrue(source.parent.is_dir())

    def test_desktop_reference_already_pinned_is_moved_and_updated(self):
        desktop = self.root / "Desktop"
        desktop.mkdir()
        source = desktop / "already.lnk"
        source.write_bytes(b"fixture shortcut")
        library = self.root / "dock_items"
        cfg.data["launcher"].append({
            "name": "我的固定项",
            "path": str(source).replace("\\", "/"),
            "args": ["--flag"],
        })
        result = launcher.pin_dropped(
            [str(source)],
            desktop_roots=[str(desktop)],
            library_dir=library,
        )
        self.assertEqual((result.added, result.updated, result.moved), (0, 1, 1))
        self.assertTrue(result.changed)
        self.assertFalse(source.exists())
        stored = library / "already.lnk"
        self.assertTrue(stored.is_file())
        items = cfg.get("launcher")
        self.assertEqual(len(items), 4)
        entry = next(item for item in items if item["name"] == "我的固定项")
        self.assertEqual(launcher.path_key(entry["path"]), launcher.path_key(str(stored)))
        self.assertEqual(entry["args"], ["--flag"])

    def test_desktop_drop_move_failure_does_not_pin_or_remove_source(self):
        desktop = self.root / "Desktop"
        desktop.mkdir()
        source = desktop / "locked.lnk"
        source.write_bytes(b"fixture shortcut")
        with mock.patch.object(launcher, "_move_path", side_effect=OSError("in use")):
            result = launcher.pin_dropped(
                [str(source)],
                desktop_roots=[str(desktop)],
                library_dir=self.root / "dock_items",
            )
        self.assertFalse(result.changed)
        self.assertEqual(result.added, 0)
        self.assertEqual(len(result.failed), 1)
        self.assertTrue(source.exists())
        self.assertEqual(len(cfg.get("launcher")), 3)

    def test_dragging_non_app_file_to_dock_is_ignored(self):
        dock, _, _ = self.make_dock(auto_hide=False)
        document = self.root / "note.txt"
        document.write_text("not an app", encoding="utf-8")
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(str(document))])
        enter = QtGui.QDragEnterEvent(
            QtCore.QPoint(12, 12),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dock.dragEnterEvent(enter)
        self.assertFalse(enter.isAccepted())
        drop = QtGui.QDropEvent(
            QtCore.QPointF(12, 12),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dock.dropEvent(drop)
        self.assertFalse(drop.isAccepted())
        self.assertEqual(len(cfg.get("launcher")), 3)
        self.assertEqual(len(dock._entries), 3)
        self.assertTrue(document.exists())

    def test_drop_never_accepts_move_only_drag(self):
        dock, _, _ = self.make_dock(auto_hide=False)
        source = self.root / "moveonly.lnk"
        source.write_bytes(b"fixture shortcut")
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(str(source))])
        enter = QtGui.QDragEnterEvent(
            QtCore.QPoint(12, 12),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dock.dragEnterEvent(enter)
        self.assertFalse(enter.isAccepted())
        drop = QtGui.QDropEvent(
            QtCore.QPointF(12, 12),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dock.dropEvent(drop)
        self.assertFalse(drop.isAccepted())
        self.assertEqual(len(cfg.get("launcher")), 3)
        self.assertTrue(source.exists())

    def test_builtin_recycle_bin_icon_is_loaded(self):
        from tidisle.ui.pages.home import launcher_pixmap

        pm = launcher_pixmap(
            {"icon": "builtin:recycle_bin", "path": "shell:RecycleBinFolder"}, 64
        )
        self.assertIsNotNone(pm)
        self.assertFalse(pm.isNull())
        self.assertEqual(pm.width(), 64)
        asset = (
            Path(__file__).resolve().parents[1]
            / "tidisle" / "assets" / "recycle_bin.png"
        )
        expected = QtGui.QPixmap(str(asset)).scaled(
            64,
            64,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.assertEqual(pm.toImage(), expected.toImage())

    def test_launcher_service_only_pins_programs_and_shortcuts(self):
        from tidisle.services import launcher

        folder = self.root / "folder"
        folder.mkdir()
        document = self.root / "note.txt"
        document.write_text("x", encoding="utf-8")
        shortcut = self.root / "app.lnk"
        shortcut.write_bytes(b"fixture")
        self.assertTrue(launcher.is_pinnable_app(str(shortcut)))
        self.assertFalse(launcher.is_pinnable_app(str(folder)))
        self.assertFalse(launcher.is_pinnable_app(str(document)))
        self.assertFalse(launcher.is_pinnable_app("shell:RecycleBinFolder"))

        self.assertEqual(launcher.add_paths([str(document), str(folder)]), 0)
        self.assertEqual(launcher.add_paths([str(document)], allow_any=True), 1)
        self.assertEqual(len(cfg.get("launcher")), 4)


if __name__ == "__main__":
    unittest.main()
