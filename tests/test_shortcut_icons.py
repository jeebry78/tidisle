import os
import sys
import tempfile
import unittest
from pathlib import Path

from PySide6 import QtWidgets

from tidisle.ui.pages import home


class ShortcutIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_lnk_uses_target_icon_without_shortcut_overlay(self):
        try:
            import comtypes
            import comtypes.client
        except Exception as exc:  # pragma: no cover - Windows 环境必有 comtypes
            self.skipTest(f"comtypes 不可用：{exc}")
        comtypes.CoInitialize()
        try:
            shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"WScript.Shell 不可用：{exc}")
        with tempfile.TemporaryDirectory() as temp:
            lnk = Path(temp) / "fixture.lnk"
            target = sys.executable
            shortcut = shell.CreateShortcut(str(lnk))
            shortcut.TargetPath = target
            shortcut.IconLocation = f"{target},0"
            shortcut.Save()

            source = home._shortcut_icon_source(str(lnk))
            self.assertIsNotNone(source)
            self.assertEqual(os.path.normcase(os.path.abspath(source)), os.path.normcase(os.path.abspath(target)))

            pm = home.launcher_pixmap({"path": str(lnk)}, 64)
            direct = home.file_icon(target, 64)
            self.assertIsNotNone(pm)
            self.assertIsNotNone(direct)
            self.assertEqual(pm.toImage(), direct.toImage())


if __name__ == "__main__":
    unittest.main()
