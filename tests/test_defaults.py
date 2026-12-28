import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6 import QtWidgets

import tidisle.core.config as config_module
from tidisle.core.config import (
    DEFAULTS,
    default_launcher_items,
    merge_default_launcher,
)


class DefaultLauncherTests(unittest.TestCase):
    def test_default_dock_apps_are_recycle_bin_explorer_and_edge(self):
        items = default_launcher_items()
        self.assertEqual(
            [item["name"] for item in items],
            ["回收站", "文件资源管理器", "Microsoft Edge"],
        )
        self.assertEqual(items[0]["path"], "shell:RecycleBinFolder")
        self.assertEqual(items[0]["icon"], "builtin:recycle_bin")
        self.assertEqual(items[1]["path"], "C:/Windows/explorer.exe")
        self.assertTrue(items[2]["path"].lower().endswith("msedge.exe"))
        asset = Path(__file__).resolve().parents[1] / "tidisle" / "assets" / "recycle_bin.png"
        self.assertTrue(asset.is_file())

    def test_default_list_is_part_of_defaults(self):
        self.assertEqual(
            [item["name"] for item in DEFAULTS["launcher"]],
            ["回收站", "文件资源管理器", "Microsoft Edge"],
        )
        self.assertTrue(DEFAULTS["desktop"]["double_click_hide_icons"])

    def test_merge_puts_defaults_first_and_keeps_custom_items(self):
        merged = merge_default_launcher([
            {"name": "我的资源管理器", "path": "c:/windows/EXPLORER.EXE", "args": ["/e"]},
            {"name": "Tool", "path": "D:/tools/tool.exe"},
        ])
        self.assertEqual(
            [item["name"] for item in merged],
            ["回收站", "我的资源管理器", "Microsoft Edge", "Tool"],
        )
        self.assertEqual(merged[1]["args"], ["/e"])
        self.assertEqual(len(merged), 4)

    def test_merge_does_not_duplicate_default_paths(self):
        merged = merge_default_launcher([
            {"name": "first", "path": "shell:RecycleBinFolder"},
            {"name": "second", "path": "shell:recyclebinfolder"},
            {"name": "Tool", "path": "D:/tools/tool.exe"},
        ])
        recycle = [
            item for item in merged
            if str(item.get("path", "")).lower() == "shell:recyclebinfolder"
        ]
        self.assertEqual(len(recycle), 1)
        self.assertEqual(len(merged), 4)
        self.assertEqual(merged[-1]["name"], "Tool")


class ConfigMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_load_seeds_default_apps_once(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text(
                json.dumps({"launcher": [{"name": "Tool", "path": "D:/tools/tool.exe"}]}),
                encoding="utf-8",
            )
            # 整个测试都在临时 CONFIG_PATH 下运行，避免任何 set/save 写进真实配置。
            with mock.patch.object(config_module, "CONFIG_PATH", path):
                config = config_module.Config()
                self.assertEqual(
                    [item["name"] for item in config.get("launcher")],
                    ["回收站", "文件资源管理器", "Microsoft Edge", "Tool"],
                )
                self.assertTrue(config.get("dock.default_apps_seeded"))
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(saved["dock"]["default_apps_seeded"])

                # 用户之后主动移除的默认应用不会被再次补回。
                config.set("launcher", [
                    item for item in config.get("launcher") if item["name"] != "回收站"
                ])
                reloaded = config_module.Config()
                self.assertNotIn(
                    "回收站", [item["name"] for item in reloaded.get("launcher")]
                )
                self.assertEqual(len(reloaded.get("launcher")), 3)

    def test_new_config_gets_default_apps(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            with mock.patch.object(config_module, "CONFIG_PATH", path):
                config = config_module.Config()
                self.assertEqual(
                    [item["name"] for item in config.get("launcher")],
                    ["回收站", "文件资源管理器", "Microsoft Edge"],
                )
                self.assertTrue(path.exists())
                self.assertTrue(config.get("dock.default_apps_seeded"))

    def test_old_shared_edge_strip_is_copied_to_desktop_card_once(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text(
                json.dumps({
                    "island": {"edge_strip": True},
                    "desktop_card": {"enabled": True},
                }),
                encoding="utf-8",
            )
            with mock.patch.object(config_module, "CONFIG_PATH", path):
                config = config_module.Config()
                self.assertTrue(config.get("island.edge_strip"))
                self.assertTrue(config.get("desktop_card.edge_strip"))
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(saved["desktop_card"]["edge_strip"])

                # 拆分后互不影响，也不再从主岛覆盖桌面卡片。
                config.set("island.edge_strip", False)
                reloaded = config_module.Config()
                self.assertFalse(reloaded.get("island.edge_strip"))
                self.assertTrue(reloaded.get("desktop_card.edge_strip"))

    def test_desktop_card_edge_strip_defaults_to_false(self):
        self.assertFalse(DEFAULTS["desktop_card"]["edge_strip"])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text(json.dumps({"island": {}}), encoding="utf-8")
            with mock.patch.object(config_module, "CONFIG_PATH", path):
                config = config_module.Config()
                self.assertFalse(config.get("desktop_card.edge_strip"))

    def test_old_shared_edge_strip_migrates_without_desktop_card_section(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text(
                json.dumps({"island": {"edge_strip": True}}), encoding="utf-8"
            )
            with mock.patch.object(config_module, "CONFIG_PATH", path):
                config = config_module.Config()
                self.assertTrue(config.get("island.edge_strip"))
                self.assertTrue(config.get("desktop_card.edge_strip"))


if __name__ == "__main__":
    unittest.main()
