import hashlib
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PySide6 import QtWidgets

from tidisle.core.changelog import (
    find_changelog,
    load_changelog,
    parse_changelog,
    plain_changes,
    release_changes,
)
from tidisle.services.updater import (
    UpdateService,
    _fastest_source,
    _looks_like_executable,
    _release_result,
    _source_candidates,
    asset_sha256,
    installer_filename,
    mirrored_urls,
    mirror_prefixes,
    parse_checksums,
    parse_version,
    select_assets,
    verify_sha256,
)
from tidisle.services import updater as updater_module
from tidisle.version import __version__


def release(version: str):
    name = installer_filename(version)
    return {
        "tag_name": f"v{version}",
        "name": f"Tidisle v{version}",
        "body": f"## v{version} · 2026-12-27\n\n- 新内容",
        "published_at": "2026-12-27T12:00:00Z",
        "html_url": f"https://github.com/jeebry78/tidisle/releases/tag/v{version}",
        "assets": [
            {"name": name, "size": 1234, "browser_download_url": "https://example.test/setup.exe"},
            {"name": "SHA256SUMS.txt", "size": 80, "browser_download_url": "https://example.test/sums"},
        ],
    }


class UpdaterHelpersTests(unittest.TestCase):
    def test_version_parsing(self):
        self.assertEqual(parse_version("v1.0.0"), (1, 0, 0))
        self.assertEqual(parse_version("v1.0.9"), (1, 0, 9))
        self.assertEqual(parse_version("2.0.1-beta.1"), (2, 0, 1))
        self.assertIsNone(parse_version("latest"))
        self.assertIsNone(parse_version("v1.4"))

    def test_checksum_file_parsing(self):
        digest = "a" * 64
        parsed = parse_checksums(f"{digest}  tidisle-1.0.1-windows-x64-setup.exe\n{'B' * 64} *other.zip\n")
        self.assertEqual(parsed["tidisle-1.0.1-windows-x64-setup.exe"], digest)
        self.assertEqual(parsed["other.zip"], "b" * 64)
        self.assertEqual(parse_checksums("garbage"), {})

    def test_asset_selection_uses_expected_installer_and_checksum(self):
        data = release("1.0.1")
        installer, checksum = select_assets(data, "1.0.1")
        self.assertEqual(installer["name"], installer_filename("1.0.1"))
        self.assertEqual(checksum["name"], "SHA256SUMS.txt")
        installer, checksum = select_assets({"assets": [{"name": "tidisle-1.0.1-windows-x64-setup.exe"}]}, "9.9.9")
        self.assertEqual(installer["name"], "tidisle-1.0.1-windows-x64-setup.exe")
        self.assertIsNone(checksum)

    def test_sha256_verification(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "file.bin"
            path.write_bytes(b"tidisle")
            digest = hashlib.sha256(b"tidisle").hexdigest()
            self.assertTrue(verify_sha256(path, digest))
            self.assertTrue(verify_sha256(path, digest.upper()))
            self.assertFalse(verify_sha256(path, "0" * 64))

    def test_ssl_context_keeps_certificate_verification(self):
        context = updater_module._ssl_context()
        self.assertIsInstance(context, ssl.SSLContext)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreater(context.cert_store_stats()["x509_ca"], 0)

    def test_http_client_uses_verified_ssl_context(self):
        with mock.patch.object(updater_module.httpx, "Client") as client_class:
            updater_module._client(5.0)
        kwargs = client_class.call_args.kwargs
        self.assertIsInstance(kwargs["verify"], ssl.SSLContext)
        self.assertEqual(kwargs["verify"].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(kwargs["verify"].check_hostname)

    def test_mirrored_urls_only_wrap_https_github_addresses(self):
        asset = "https://github.com/jeebry78/tidisle/releases/download/v1.0.1/app.exe"
        self.assertEqual(
            mirrored_urls(asset, mirrors=["https://gh-proxy.com", "http://bad.example/", "https://gh-proxy.com/"]),
            [asset, "https://gh-proxy.com/" + asset],
        )
        self.assertEqual(
            mirrored_urls("https://example.com/app.exe", mirrors=["https://gh-proxy.com/"]),
            ["https://example.com/app.exe"],
        )
        api = "https://api.github.com/repos/jeebry78/tidisle/releases/latest"
        self.assertEqual(
            mirrored_urls(api, mirrors=["https://gh-proxy.com/"]),
            [api, "https://gh-proxy.com/" + api],
        )

    def test_mirror_prefixes_respect_config(self):
        def fake_get(key, default=None):
            values = {"update.accelerate": False, "update.mirrors": None}
            return values.get(key, default)

        with mock.patch.object(updater_module.cfg, "get", side_effect=fake_get):
            self.assertEqual(mirror_prefixes(), [])

        def custom_get(key, default=None):
            values = {
                "update.accelerate": True,
                "update.mirrors": ["https://custom.example", "http://insecure.example/"],
            }
            return values.get(key, default)

        with mock.patch.object(updater_module.cfg, "get", side_effect=custom_get):
            self.assertEqual(mirror_prefixes(), ["https://custom.example/"])

    def test_asset_digest_parsing(self):
        digest = "A" * 64
        self.assertEqual(asset_sha256({"digest": "sha256:" + digest}), digest.lower())
        self.assertIsNone(asset_sha256({"digest": "sha256:1234"}))
        self.assertIsNone(asset_sha256({}))
        self.assertIsNone(asset_sha256(None))

    def test_release_with_api_digest_needs_no_checksum_asset(self):
        data = release("1.0.1")
        installer = data["assets"][0]
        installer["digest"] = "sha256:" + "a" * 64
        data["assets"] = [installer]
        info = _release_result(data, "1.0.0")["info"]
        self.assertTrue(info["installable"])
        self.assertEqual(info["sha256"], "a" * 64)
        self.assertIsNone(info["checksum"])

        data = release("1.0.1")
        data["assets"] = [data["assets"][0]]
        info = _release_result(data, "1.0.0")["info"]
        self.assertFalse(info["installable"])
        self.assertEqual(info["sha256"], "")

        info = _release_result(release("1.0.1"), "1.0.0")["info"]
        self.assertTrue(info["installable"])
        self.assertEqual(info["sha256"], "")

    def test_source_race_picks_first_successful_probe(self):
        def fake_probe(url, validator, timeout):
            if "bad" in url:
                return None
            time.sleep(0.1 if ("slow" in url or "official" in url) else 0.01)
            return 0.01

        sources = ["https://official.example/a", "https://slow.example/a", "https://bad.example/a", "https://fast.example/a"]
        with mock.patch.object(
            updater_module,
            "_probe_source",
            side_effect=fake_probe,
        ):
            chosen = _fastest_source(sources, _looks_like_executable)
        self.assertEqual(chosen, "https://fast.example/a")
        self.assertEqual(
            _source_candidates(sources, chosen),
            [
                "https://fast.example/a",
                "https://slow.example/a",
                "https://bad.example/a",
                "https://official.example/a",
            ],
        )


class ChangelogTests(unittest.TestCase):
    def test_parse_sections(self):
        sections = parse_changelog(
            "# 日志\n\n## v1.0.2 · 2026-12-28\n\n- 新增 A\n- 修复 B\n\n## 1.0.1 - 2026-12-27\n\n- 旧版\n"
        )
        self.assertEqual([section["version"] for section in sections], ["1.0.2", "1.0.1"])
        self.assertEqual(sections[0]["date"], "2026-12-28")
        self.assertEqual(sections[0]["changes"], ["新增 A", "修复 B"])
        self.assertEqual(sections[1]["date"], "2026-12-27")

    def test_current_version_has_release_entry_and_changes(self):
        section = find_changelog(load_changelog(), __version__)
        self.assertIsNotNone(section)
        self.assertRegex(section["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertTrue(section["changes"])

    def test_release_notes_are_normalised(self):
        self.assertEqual(
            release_changes({"version": "1.0.1", "notes": "## v1.0.1 · 2026-12-28\n\n- 新增 A\n- 修复 B\n"}),
            ["新增 A", "修复 B"],
        )
        self.assertEqual(release_changes({"version": "1.0.1", "notes": "- A\n* B"}), ["A", "B"])
        self.assertEqual(release_changes({"version": "1.0.1", "notes": "一段说明"}), ["一段说明"])
        self.assertEqual(release_changes({"version": "1.0.1", "notes": ""}), [])
        self.assertEqual(plain_changes(["`v*` 标签和 **SHA256SUMS.txt**"]), ["v* 标签和 SHA256SUMS.txt"])


class UpdateServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def make_service(self, **kwargs):
        service = UpdateService(can_install=False, **kwargs)
        self.addCleanup(service.deleteLater)
        return service

    def test_available_and_up_to_date_states(self):
        service = self.make_service()
        available = []
        changed = []
        service.update_available.connect(available.append)
        service.changed.connect(lambda: changed.append(service.state))
        completed = []
        service.check_completed.connect(lambda: completed.append(True))
        service._on_checked({"ok": True, "info": {
            "version": "1.0.1", "date": "2026-12-27", "installable": True,
            "installer": {"name": installer_filename("1.0.1")}, "checksum": {"name": "SHA256SUMS.txt"},
        }})
        self.assertEqual(service.state, "available")
        self.assertEqual(available[-1]["version"], "1.0.1")
        self.assertEqual(changed[-1], "available")
        self.assertEqual(completed, [True])

        other = self.make_service()
        other._on_checked({"ok": True, "latest": "1.0.0"})
        self.assertEqual(other.state, "up_to_date")
        self.assertIn("1.0.0", other.message)

        missing = self.make_service()
        missing._on_checked({"ok": True, "not_published": True})
        self.assertEqual(missing.state, "not_published")

        failed = self.make_service()
        errors = []
        failed.check_failed.connect(errors.append)
        failed._on_checked({"ok": False, "state": "error", "message": "无法连接 GitHub"})
        self.assertEqual(failed.state, "error")
        self.assertEqual(errors, ["无法连接 GitHub"])

    def test_download_result_states(self):
        service = self.make_service()
        service.info = {"version": "1.0.1", "installable": True}
        service.state = "available"
        failures = []
        service.download_failed.connect(failures.append)
        service._on_downloaded({"ok": False, "message": "连接超时"})
        self.assertEqual(service.state, "available")
        self.assertIn("下载失败", service.message)
        self.assertEqual(failures, ["连接超时"])

        cancelled = []
        service.download_cancelled.connect(lambda: cancelled.append(True))
        service.state = "downloading"
        service._on_downloaded({"cancelled": True})
        self.assertEqual(service.state, "available")
        self.assertEqual(service.message, "已取消下载")
        self.assertEqual(cancelled, [True])

        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / installer_filename("1.0.1")
            file.write_bytes(b"installer")
            finished = []
            service.download_finished.connect(finished.append)
            service.state = "downloading"
            service._on_downloaded({"ok": True, "path": str(file), "version": "1.0.1"})
            self.assertEqual(service.state, "ready")
            self.assertEqual(service.ready_path, str(file))
            self.assertIn("SHA-256", service.message)
            self.assertEqual(finished, [str(file)])

    def test_source_run_cannot_install(self):
        service = self.make_service()
        failures = []
        service.install_failed.connect(failures.append)
        self.assertFalse(service.install())
        self.assertEqual(service.state, "idle")
        self.assertIn("源码运行", failures[-1])

    def test_download_and_install_require_ready_state(self):
        service = self.make_service()
        self.assertFalse(service.download())
        self.assertFalse(service.cancel_download())
        self.assertFalse(service.install())


if __name__ == "__main__":
    unittest.main()
