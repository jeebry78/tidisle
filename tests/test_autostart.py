import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidisle import app as app_mod
from tidisle.core.config import ROOT


class AutostartCommandTests(unittest.TestCase):
    def make_root(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def test_installed_launcher_takes_priority(self):
        root = self.make_root()
        (root / "Tidisle.exe").write_bytes(b"")
        (root / "runtime").mkdir()
        (root / "runtime" / "pythonw.exe").write_bytes(b"")
        with mock.patch.object(app_mod, "ROOT", root):
            self.assertEqual(app_mod._autostart_cmd(), f'"{root / "Tidisle.exe"}"')

    def test_bundled_runtime_is_used_without_launcher(self):
        root = self.make_root()
        (root / "runtime").mkdir()
        pyw = root / "runtime" / "pythonw.exe"
        pyw.write_bytes(b"")
        (root / "run.pyw").write_text("", encoding="utf-8")
        with mock.patch.object(app_mod, "ROOT", root):
            self.assertEqual(
                app_mod._autostart_cmd(),
                f'"{pyw}" -B "{root / "run.pyw"}"',
            )

    def test_source_run_uses_current_pythonw_instead_of_vbs(self):
        root = self.make_root()
        run = root / "run.pyw"
        run.write_text("", encoding="utf-8")
        runtime = self.make_root()
        pyw = runtime / "pythonw.exe"
        pyw.write_bytes(b"")
        with mock.patch.object(app_mod, "ROOT", root), \
                mock.patch.object(app_mod.sys, "executable", str(runtime / "python.exe")):
            cmd = app_mod._autostart_cmd()
        self.assertEqual(cmd, f'"{pyw}" -B "{run}"')
        self.assertNotIn("wscript", cmd.casefold())
        self.assertNotIn("tidisle.vbs", cmd.casefold())

    def test_source_run_uses_current_interpreter_when_no_pythonw(self):
        root = self.make_root()
        run = root / "run.pyw"
        run.write_text("", encoding="utf-8")
        runtime = self.make_root()
        py = runtime / "python.exe"
        py.write_bytes(b"")
        with mock.patch.object(app_mod, "ROOT", root), \
                mock.patch.object(app_mod.sys, "executable", str(py)):
            cmd = app_mod._autostart_cmd()
        self.assertEqual(cmd, f'"{py}" -B "{run}"')

    def test_fix_autostart_migrates_old_wscript_vbs_entry(self):
        root = self.make_root()
        old = f'"C:\\Windows\\System32\\wscript.exe" "{root / "tidisle.vbs"}"'
        with mock.patch.object(app_mod, "ROOT", root), \
                mock.patch.object(app_mod, "_autostart_cmd", return_value='"new-command"'), \
                mock.patch.object(app_mod, "_registered_autostart", return_value=old), \
                mock.patch.object(app_mod, "set_autostart") as set_autostart:
            app_mod.fix_autostart()
        set_autostart.assert_called_once_with(True)

    def test_fix_autostart_leaves_unrelated_entry_untouched(self):
        with mock.patch.object(app_mod, "_autostart_cmd", return_value='"new-command"'), \
                mock.patch.object(app_mod, "_registered_autostart", return_value='"other-app"'), \
                mock.patch.object(app_mod, "set_autostart") as set_autostart:
            app_mod.fix_autostart()
        set_autostart.assert_not_called()

    def test_windows_script_launcher_has_unicode_bom(self):
        # WSH 不识别 UTF-8；带中文的 VBS 必须使用它支持的 Unicode（UTF-16 LE BOM）。
        raw = (ROOT / "tidisle.vbs").read_bytes()
        self.assertEqual(raw[:2], b"\xff\xfe")
        text = raw.decode("utf-16")
        self.assertIn("还没有安装运行环境", text)
        self.assertIn("tidisle launcher", text)


if __name__ == "__main__":
    unittest.main()
