import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidisle.services.desktop_card import (
    CardStore,
    load_items,
    normalize_path,
    path_key,
    save_items,
)


class DesktopCardStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store_path = self.root / "data" / "desktop_card.json"
        self.desktop = self.root / "Desktop"
        self.desktop.mkdir()
        self.pdf = self.root / "报告.pdf"
        self.pdf.write_text("report", encoding="utf-8")
        self.folder = self.root / "资料"
        self.folder.mkdir()
        self.shortcut = self.root / "启动.lnk"
        self.shortcut.write_bytes(b"shortcut placeholder")

    def test_add_keeps_originals_and_persists_references(self):
        store = CardStore(self.store_path)
        result = store.add([self.pdf, self.folder, self.shortcut])
        self.assertEqual(len(result.added), 3)
        self.assertTrue(result.changed)
        self.assertEqual(store.items[0], str(self.pdf))
        self.assertIn(str(self.folder), store.items)
        self.assertIn(str(self.shortcut), store.items)
        self.assertTrue(self.pdf.exists())
        self.assertTrue(self.folder.is_dir())
        self.assertTrue(self.shortcut.exists())

        saved = json.loads(self.store_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["version"], 1)
        self.assertEqual(saved["items"], store.items)
        self.assertEqual(load_items(self.store_path), store.items)

    def test_duplicates_missing_and_invalid_paths_are_skipped(self):
        store = CardStore(self.store_path)
        store.add([self.pdf])
        variant = os.path.join(str(self.root), ".", self.pdf.name)
        result = store.add([variant, self.root / "不存在.txt"])
        self.assertEqual(result.added, [])
        self.assertEqual(len(result.duplicates), 1)
        self.assertEqual(len(result.missing), 1)
        self.assertEqual(store.items, [str(self.pdf)])

        if os.name == "nt":
            result = store.add([str(self.pdf).upper()])
            self.assertEqual(result.added, [])
            self.assertEqual(len(result.duplicates), 1)

    def test_limit_reports_overflow_without_dropping_existing(self):
        extra = self.root / "照片.png"
        extra.write_text("png", encoding="utf-8")
        store = CardStore(self.store_path, limit=2)
        result = store.add([self.pdf, self.folder, extra])
        self.assertEqual(len(store.items), 2)
        self.assertEqual(len(result.added), 2)
        self.assertEqual(len(result.overflow), 1)
        self.assertNotIn(str(extra), store.items)
        self.assertEqual(CardStore(self.store_path, limit=2).items, store.items)

    def test_missing_references_survive_load_but_bad_json_is_ignored(self):
        missing = self.root / "离线文件.txt"
        save_items([self.pdf, missing, self.pdf], self.store_path)
        self.assertEqual(load_items(self.store_path), [str(self.pdf), str(missing)])
        self.store_path.write_text("{broken json", encoding="utf-8")
        self.assertEqual(load_items(self.store_path), [])
        self.assertEqual(CardStore(self.store_path).items, [])

    def test_remove_and_clear_never_touch_source_files(self):
        store = CardStore(self.store_path)
        store.add([self.pdf, self.folder, self.shortcut])
        self.assertTrue(store.remove(str(self.pdf)))
        self.assertFalse(store.remove(str(self.pdf)))
        self.assertNotIn(str(self.pdf), store.items)
        self.assertEqual(store.clear(), 2)
        self.assertEqual(store.items, [])
        self.assertEqual(load_items(self.store_path), [])
        self.assertTrue(self.pdf.exists())
        self.assertTrue(self.folder.is_dir())
        self.assertTrue(self.shortcut.exists())

    def test_failed_write_keeps_memory_unchanged(self):
        store = CardStore(self.store_path)
        with mock.patch("tidisle.services.desktop_card.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                store.add([self.pdf])
        self.assertEqual(store.items, [])
        self.assertFalse(self.store_path.exists())
        leftovers = list(self.store_path.parent.glob("desktop_card.json.*.tmp"))
        self.assertEqual(leftovers, [])

    def test_drag_add_moves_desktop_items_into_library(self):
        note = self.desktop / "桌面便签.txt"
        note.write_text("memo", encoding="utf-8")
        folder = self.desktop / "桌面文件夹"
        folder.mkdir()
        (folder / "子文件.txt").write_text("child", encoding="utf-8")
        shortcut = self.desktop / "工具.lnk"
        shortcut.write_bytes(b"shortcut bytes")
        store = CardStore(self.store_path, desktop_roots=[self.desktop])

        result = store.add([note, folder, shortcut], move_desktop=True)

        self.assertEqual(len(result.moved), 3)
        self.assertEqual(result.added, store.items)
        self.assertFalse(note.exists())
        self.assertFalse(folder.exists())
        self.assertFalse(shortcut.exists())
        by_name = {os.path.basename(path): path for path in store.items}
        self.assertEqual(set(by_name), {"桌面便签.txt", "桌面文件夹", "工具.lnk"})
        for path in store.items:
            self.assertTrue(Path(path).exists())
            self.assertTrue(store.is_managed(path))
        self.assertEqual(Path(by_name["桌面便签.txt"]).read_text(encoding="utf-8"), "memo")
        self.assertEqual(
            Path(by_name["桌面文件夹"], "子文件.txt").read_text(encoding="utf-8"), "child"
        )
        self.assertEqual(Path(by_name["工具.lnk"]).read_bytes(), b"shortcut bytes")
        self.assertEqual(load_items(self.store_path), store.items)
        self.assertTrue(store.library.is_dir())

    def test_drag_move_never_overwrites_same_named_library_file(self):
        first = self.root / "DesktopA"
        second = self.root / "DesktopB"
        first.mkdir()
        second.mkdir()
        photo_a = first / "照片.png"
        photo_b = second / "照片.png"
        photo_a.write_text("a", encoding="utf-8")
        photo_b.write_text("b", encoding="utf-8")
        store = CardStore(self.store_path, desktop_roots=[first, second])
        store.library.mkdir(parents=True)
        existing = store.library / "照片.png"
        existing.write_text("library old", encoding="utf-8")

        result = store.add([photo_a, photo_b], move_desktop=True)

        self.assertEqual(existing.read_text(encoding="utf-8"), "library old")
        self.assertEqual(len(result.added), 2)
        self.assertEqual(
            sorted(os.path.basename(item) for item in result.added),
            ["照片 (2).png", "照片 (3).png"],
        )
        self.assertEqual(
            sorted(Path(item).read_text(encoding="utf-8") for item in result.added),
            ["a", "b"],
        )
        self.assertFalse(photo_a.exists())
        self.assertFalse(photo_b.exists())

    def test_picker_add_keeps_desktop_reference_without_moving(self):
        picked = self.desktop / "自己选择的文件.txt"
        picked.write_text("keep", encoding="utf-8")
        store = CardStore(self.store_path, desktop_roots=[self.desktop])

        result = store.add([picked])

        self.assertEqual(result.added, [str(picked)])
        self.assertEqual(result.moved, [])
        self.assertTrue(picked.exists())
        self.assertFalse(store.is_managed(str(picked)))
        self.assertEqual(store.items, [str(picked)])

    def test_redragging_existing_desktop_reference_moves_it_into_library(self):
        picked = self.desktop / "之前只加为引用.txt"
        picked.write_text("now move", encoding="utf-8")
        store = CardStore(self.store_path, desktop_roots=[self.desktop])
        self.assertEqual(len(store.add([picked]).added), 1)

        result = store.add([picked], move_desktop=True)

        self.assertFalse(picked.exists())
        self.assertEqual(result.added, [])
        self.assertEqual(len(result.converted), 1)
        self.assertEqual(len(result.moved), 0)
        self.assertTrue(result.changed)
        self.assertEqual(len(store.items), 1)
        stored = store.items[0]
        self.assertTrue(store.is_managed(stored))
        self.assertEqual(Path(stored).read_text(encoding="utf-8"), "now move")

    def test_drag_move_failure_leaves_source_and_skips_item(self):
        desktop_file = self.desktop / "被占用.txt"
        desktop_file.write_text("locked", encoding="utf-8")
        store = CardStore(self.store_path, desktop_roots=[self.desktop])
        with mock.patch.object(
            CardStore, "_move_to_library", side_effect=OSError("file is locked")
        ):
            result = store.add([desktop_file], move_desktop=True)
        self.assertEqual(result.added, [])
        self.assertEqual(len(result.move_failed), 1)
        self.assertTrue(desktop_file.exists())
        self.assertEqual(store.items, [])
        self.assertEqual(CardStore(self.store_path).items, [])

    def test_failed_store_commit_rolls_back_drag_move(self):
        desktop_file = self.desktop / "不能落盘.txt"
        desktop_file.write_text("rollback", encoding="utf-8")
        store = CardStore(self.store_path, desktop_roots=[self.desktop])
        with mock.patch(
            "tidisle.services.desktop_card.os.replace", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                store.add([desktop_file], move_desktop=True)
        self.assertTrue(desktop_file.exists())
        self.assertEqual(desktop_file.read_text(encoding="utf-8"), "rollback")
        self.assertEqual(store.items, [])
        self.assertEqual(list(store.library.glob("*")), [])

    def test_normalize_and_key_helpers(self):
        self.assertEqual(normalize_path(f'  "{self.pdf}"  '), str(self.pdf))
        self.assertIsNone(normalize_path(""))
        self.assertIsNone(normalize_path(None))
        self.assertEqual(path_key(self.pdf), path_key(str(self.pdf)))


if __name__ == "__main__":
    unittest.main()
