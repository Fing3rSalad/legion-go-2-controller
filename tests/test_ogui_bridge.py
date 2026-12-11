import json
from pathlib import Path
import tempfile
import time
import unittest
from zipfile import ZipFile

from ogui_bridge import Bridge, PLUGIN_ID, PROTOCOL


class BridgeTests(unittest.TestCase):
    def test_ready_status_uses_version_from_bundled_manifest(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bundle = root / "extension.zip"
        with ZipFile(bundle, "w") as archive:
            archive.writestr(f"plugins/{PLUGIN_ID}/plugin.json", json.dumps({"plugin.version": "1.2.3"}))
        bridge = Bridge(root / "data", root / "runtime", bundle)
        bridge.archive.parent.mkdir(parents=True)
        bridge.archive.write_bytes(bundle.read_bytes())
        bridge.runtime.mkdir(parents=True)
        status = bridge.runtime / "status.json"
        heartbeat = {"version": PROTOCOL, "extension": "1.2.2", "tick": time.time(),
                     "session": "active", "preferred": "deck-uhid"}
        status.write_text(json.dumps(heartbeat))
        self.assertEqual(bridge.status()["state"], "waiting")
        status.write_text(json.dumps({**heartbeat, "extension": "1.2.3"}))
        self.assertEqual(bridge.status()["state"], "ready")
