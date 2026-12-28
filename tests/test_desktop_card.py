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

    def test_normalize_and_key_helpers(self):
        self.assertEqual(normalize_path(f'  "{self.pdf}"  '), str(self.pdf))
        self.assertIsNone(normalize_path(""))
        self.assertIsNone(normalize_path(None))
        self.assertEqual(path_key(self.pdf), path_key(str(self.pdf)))


if __name__ == "__main__":
    unittest.main()
