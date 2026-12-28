import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

from backend.ogui_bridge import Bridge, PLUGIN_ID, PROTOCOL, call


class BridgeCallTests(unittest.IsolatedAsyncioTestCase):
    async def test_cpu_policy_is_passed_via_stdin(self):
        payload = json.dumps({"games": {"692890": False}})
        run = AsyncMock(return_value=(0, b'{"state":"ready"}', b""))
        with patch("backend.ogui_bridge.run_in_session", run):
            self.assertEqual(await call("deck", "/home/deck", "cpu_policy", payload), {"state": "ready"})
        self.assertEqual(run.await_args.args[-1], "cpu_policy")
        self.assertEqual(run.await_args.kwargs["input_data"], payload.encode("utf-8"))


class BridgeTests(unittest.TestCase):
    def test_update_compares_uncompressed_files(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bridge = Bridge(root / "data", root / "runtime", root / "extension.zip")
        bridge.plugins.mkdir(parents=True)
        prefix = f"plugins/{PLUGIN_ID}/"
        manifest = (prefix + "plugin.json", '{"plugin.version":"1.2.3"}')
        script = (prefix + "plugin.gd", "original")
        with ZipFile(bridge.bundle, "w", ZIP_DEFLATED) as archive:
            archive.writestr(*manifest)
            archive.writestr(*script)

        with ZipFile(bridge.archive, "w") as archive:
            archive.writestr(prefix, "")
            archive.writestr(*script)
            archive.writestr(*manifest)
        installed = bridge.archive.read_bytes()
        self.assertNotEqual(installed, bridge.bundle.read_bytes())
        self.assertEqual(bridge.install()["state"], "waiting")
        self.assertEqual(bridge.archive.read_bytes(), installed)

        for entries in ([manifest], [manifest, (script[0], "modified")],
                        [manifest, script, (prefix + "extra.gd", "")],
                        [manifest, (prefix + "other.gd", script[1])]):
            with self.subTest(entries=entries):
                with ZipFile(bridge.archive, "w") as archive:
                    for entry in entries:
                        archive.writestr(*entry)
                self.assertEqual(bridge.status()["state"], "update")

        bridge.archive.write_bytes(b"broken zip")
        self.assertEqual(bridge.status()["state"], "update")
        self.assertEqual(bridge.install()["state"], "waiting")
        self.assertEqual(bridge.archive.read_bytes(), bridge.bundle.read_bytes())

    def test_cpu_policy_migrates_a_baseline_and_rejects_stale_cleanup(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bridge = Bridge(root / "data", root / "runtime", root / "extension.zip")
        bridge.cpu_policy(json.dumps({"owner": 42, "instance": "old", "global": False,
                                      "games": {"744": True}, "recover": True}))
        policy = bridge.runtime / "cpu-boost.json"
        recovery = bridge.runtime / "cpu-boost-recovery.json"
        self.assertEqual(json.loads(policy.read_text())["games"], {"744": True})
        self.assertEqual(json.loads(recovery.read_text()), {"boost": True})
        bridge.cpu_policy(json.dumps({"owner": 42, "instance": "new", "global": None,
                                      "games": {}, "recover": False}))
        self.assertEqual(json.loads(recovery.read_text()), {"boost": True})
        bridge.clear_cpu_policy("42", "old")
        self.assertEqual(json.loads(policy.read_text())["instance"], "new")
        bridge.clear_cpu_policy("42", "new")
        self.assertFalse(policy.exists())
        self.assertTrue(recovery.exists())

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
