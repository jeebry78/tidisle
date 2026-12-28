import unittest
from unittest import mock

from tidisle.core import bg


class LaunchShellTests(unittest.TestCase):
    def test_shell_path_opens_with_explorer(self):
        with mock.patch.object(bg.subprocess, "Popen") as popen:
            self.assertTrue(bg.launch("shell:RecycleBinFolder"))
        popen.assert_called_once()
        args = popen.call_args.args[0]
        self.assertEqual(args, ["explorer.exe", "shell:RecycleBinFolder"])

    def test_exe_still_launches_directly(self):
        with mock.patch.object(bg.subprocess, "Popen") as popen:
            self.assertTrue(bg.launch("C:/Windows/explorer.exe"))
        self.assertEqual(popen.call_args.args[0][0], "C:/Windows/explorer.exe")


if __name__ == "__main__":
    unittest.main()
