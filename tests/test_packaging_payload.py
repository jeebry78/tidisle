import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "tidisle_build_installer", ROOT / "packaging" / "build_installer.py"
)
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


class PackagingPayloadTests(unittest.TestCase):
    def test_assets_and_application_files_are_copied(self):
        with tempfile.TemporaryDirectory() as temp:
            payload = Path(temp) / "payload"
            payload.mkdir()
            builder.copy_application(payload)
            recycle = payload / "tidisle" / "assets" / "recycle_bin.png"
            self.assertTrue(recycle.is_file())
            self.assertGreater(recycle.stat().st_size, 0)
            self.assertTrue((payload / "tidisle" / "assets" / "tidisle.ico").is_file())
            self.assertTrue((payload / "run.pyw").is_file())
            self.assertTrue((payload / "tidisle" / "app.py").is_file())
            builder.check_payload(payload)


if __name__ == "__main__":
    unittest.main()
