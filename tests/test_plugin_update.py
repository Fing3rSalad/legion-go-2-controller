import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from backend import plugin_update as update


class PluginUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for name in ("main.py", "plugin.json", "dist/index.js"):
                archive.writestr(update.ROOT + name, "test")
            archive.writestr(update.ROOT + "package.json", '{"version":"1.3.2"}')
        self.content = data.getvalue()
        name = "LegionGo2Controller-v1.3.2.zip"
        url = f"https://github.com/{update.REPO}/releases/download/v1.3.2/{name}"
        self.asset = dict(name=name, browser_download_url=url,
                          digest="sha256:" + hashlib.sha256(self.content).hexdigest())
        self.release = dict(tag_name="v1.3.2", prerelease=False, draft=False, assets=[self.asset])

        def fetch(address, destination=None):
            if destination is None:
                return json.dumps(self.release)
            self.assertEqual(address, url)
            destination.write_bytes(self.content)

        mock = patch.object(update, "fetch", fetch)
        mock.start()
        self.addCleanup(mock.stop)

    def test_release_notes_before_download(self):
        for body, expected in ((None, ""), ("  ", ""), ("  ## Notes\n- Amélioration  ", "## Notes\n- Amélioration")):
            self.release["body"] = body
            result = update.check(self.home, "1.3.2-beta.5")
            self.assertEqual(result["notes"], expected)
            self.assertFalse(Path(result["path"]).exists())

    def test_stable_only(self):
        self.assertEqual(update.check(self.home, "1.3.2-beta1")["status"], "available")
        for version in ("1.3.2", "1.3.3-beta.1", "1.10.0"):
            self.assertEqual(update.check(self.home, version)["status"], "current")
        self.release["prerelease"] = True
        with self.assertRaises(ValueError):
            update.check(self.home, "1.3.1")

    def test_final_supersedes_beta_and_never_overwrites(self):
        version = "1.3.2-beta.10"
        proposal = update.check(self.home, version)
        path = Path(proposal["path"])
        self.assertFalse(path.exists())
        self.assertEqual(update.check(self.home, version, proposal["token"])["status"], "saved")
        self.assertEqual(update.check(self.home, version)["status"], "saved")
        path.write_bytes(b"keep")
        self.assertEqual(update.check(self.home, version, proposal["token"])["status"], "conflict")
        self.assertEqual(path.read_bytes(), b"keep")

    def test_changed_release_and_corrupt_download(self):
        proposal = update.check(self.home, "1.3.1")
        self.content += b"corrupt"
        for token in ("wrong", proposal["token"]):
            with self.assertRaises(ValueError):
                update.check(self.home, "1.3.1", token)
            self.assertFalse(Path(proposal["path"]).exists())
