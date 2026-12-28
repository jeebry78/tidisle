import ctypes
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidisle.services import recycle_bin


class RecycleBinServiceTests(unittest.TestCase):
    def test_recycle_paths_builds_shell_operation_with_undo(self):
        with tempfile.TemporaryDirectory() as temp:
            first = Path(temp) / "a.txt"
            second = Path(temp) / "b.txt"
            first.write_text("a", encoding="utf-8")
            second.write_text("b", encoding="utf-8")
            seen = {}

            def fake_operation(operation):
                raw = ctypes.string_at(operation.pFrom, 4096)
                end = raw.find(b"\x00\x00\x00\x00")
                if end >= 0:
                    raw = raw[:end + 2]
                text = raw.decode("utf-16-le", "ignore")
                seen["paths"] = [p for p in text.split("\x00") if p]
                seen["wFunc"] = operation.wFunc
                seen["flags"] = operation.fFlags
                return 0

            with mock.patch.object(recycle_bin, "_shfile_operation", fake_operation):
                count, error = recycle_bin.recycle_paths([str(first), str(second)])
            self.assertEqual((count, error), (2, None))
            self.assertEqual(seen["wFunc"], recycle_bin.FO_DELETE)
            self.assertEqual(seen["flags"] & recycle_bin.FOF_ALLOWUNDO, recycle_bin.FOF_ALLOWUNDO)
            self.assertEqual(seen["flags"] & recycle_bin.FOF_NOCONFIRMATION, recycle_bin.FOF_NOCONFIRMATION)
            self.assertEqual(seen["flags"] & recycle_bin.FOF_SILENT, recycle_bin.FOF_SILENT)
            self.assertEqual(
                sorted(os.path.normcase(path) for path in seen["paths"]),
                sorted(os.path.normcase(path) for path in (str(first), str(second))),
            )

    def test_recycle_paths_skips_missing_duplicates_and_drive_root(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "dupe.txt"
            file.write_text("x", encoding="utf-8")
            drive = os.path.splitdrive(temp)[0] + os.sep
            clean = recycle_bin.normalize_paths([
                str(file), str(file), str(Path(temp) / "missing.txt"), drive, "",
            ])
            self.assertEqual(clean, [os.path.normpath(str(file))])

    def test_recycle_paths_reports_shell_error(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "locked.txt"
            file.write_text("x", encoding="utf-8")
            with mock.patch.object(recycle_bin, "_shfile_operation", return_value=5):
                count, error = recycle_bin.recycle_paths([str(file)])
            self.assertEqual(count, 0)
            self.assertIn("0x00000005", error)
            self.assertTrue(file.exists())

    def test_empty_recycle_bin_passes_flags(self):
        calls = []

        def fake_empty(hwnd, flags):
            calls.append((hwnd, flags))
            return 0

        with mock.patch.object(recycle_bin, "_shempty_recycle_bin", fake_empty):
            self.assertEqual(recycle_bin.empty_recycle_bin(123, confirm=False), (True, None))
            self.assertEqual(recycle_bin.empty_recycle_bin(456, confirm=True), (True, None))
        self.assertEqual(calls[0][0], 123)
        self.assertTrue(calls[0][1] & recycle_bin.SHERB_NOCONFIRMATION)
        self.assertTrue(calls[0][1] & recycle_bin.SHERB_NOPROGRESSUI)
        self.assertTrue(calls[0][1] & recycle_bin.SHERB_NOSOUND)
        self.assertEqual(calls[1], (456, 0))

    def test_empty_recycle_bin_reports_error(self):
        with mock.patch.object(recycle_bin, "_shempty_recycle_bin", return_value=-2147467259):
            ok, error = recycle_bin.empty_recycle_bin()
        self.assertFalse(ok)
        self.assertIn("0x80004005", error)


if __name__ == "__main__":
    unittest.main()
