import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

try:
    from backend import profile_route as route
except ModuleNotFoundError as error:
    if error.name != "yaml":
        raise
    raise unittest.SkipTest("PyYAML required for InputPlumber")


class ButtonCopyTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(route, "BUTTON_COPY", root / "buttons.json"))
        self.enterContext(patch.object(route, "JOURNAL", root / "journal.json"))
        self.buttons = {"desktop": "F1", "page": "Insert"}
        self.original = {"name": "OpenGamepadUI Default", "mapping": []}
        self.path = root / "global_default_overlay_ds5-edge.json"
        self.path.write_text(json.dumps(self.original))
        self.worker = route.ProfileRouting("/org/shadowblip/InputPlumber/CompositeDevice0",
            "owner", Mock(), lambda: "owner", lambda p, x: p.write_text(json.dumps(x)),
            mute_gyro=False, buttons=self.buttons, profile_name=lambda _: self.label)
        self.label = self.worker.name + route.COPY_SUFFIX

    def test_copy_matches_even_with_touchpad_added_last(self):
        active = route.build_profile(self.original, self.label, False, self.buttons)
        active["mapping"].append({"source_event": {"touchpad": {"name": "LeftPad"}}})
        with patch.object(route, "_profile", return_value=active), patch.object(route, "_load_yaml") as load:
            self.assertFalse(self.worker.ensure())
            load.assert_not_called()
        active["mapping"].append(active["mapping"][0])
        self.assertFalse(route.mappings_match(active, self.buttons))

    def test_missing_mapping_repaired(self):
        with patch.object(route, "_profile", return_value=self.original), patch.object(route, "_load_yaml") as load:
            self.assertTrue(self.worker.ensure())
            self.assertTrue(route.mappings_match(load.call_args.args[-1], self.buttons))

    def test_custom_path_and_foreign_session(self):
        self.worker._publish_buttons(Path("custom.json"), self.original)
        self.assertFalse(route.BUTTON_COPY.exists())
        self.worker._publish_buttons(self.path, self.original)
        self.assertEqual(json.loads(route.BUTTON_COPY.read_text())["name"], self.label)
        self.label = route.PROFILE_PREFIX + "a" * 32 + route.COPY_SUFFIX
        with patch.object(route.time, "sleep") as sleep, self.assertRaises(RuntimeError):
            self.worker.ensure()
        self.assertEqual(sleep.call_count, 5)
        self.assertFalse(route.JOURNAL.exists())

    def test_previous_copy_released_before_reapplying_buttons(self):
        stale = route.PROFILE_PREFIX + "b" * 32 + route.COPY_SUFFIX
        self.worker.profile_name = Mock(side_effect=[stale, self.original["name"]])
        with patch.object(route.time, "sleep"), patch.object(route, "_read", return_value=str(self.path)), \
                patch.object(route, "_profile", return_value=self.original), patch.object(route, "_load_yaml") as load:
            self.assertTrue(self.worker.ensure())
        self.assertTrue(route.mappings_match(load.call_args.args[-1], self.buttons))
        self.assertEqual(json.loads(route.JOURNAL.read_text())["profile"], self.original)
        published = json.loads(route.BUTTON_COPY.read_text())["name"]
        self.assertNotEqual(published, self.label)
        self.assertEqual(published, self.worker.name + route.COPY_SUFFIX)
        self.assertEqual(json.loads(route.JOURNAL.read_text())["name"], self.worker.name)

    def test_target_change_renews_copy_without_restarting_relay(self):
        deck = self.path.with_name("global_default_overlay_deck-uhid.json")
        deck.write_text(json.dumps(self.original))
        self.label = self.original["name"]
        with patch.object(route, "_read", side_effect=[self.path] * 5 + [deck] * 3), \
                patch.object(route, "_profile", return_value=self.original), patch.object(route, "_load_yaml"):
            self.worker.ensure()
            first = self.worker.name
            self.worker.ensure()
            self.assertEqual(self.worker.name, first)
            self.worker.ensure()
        self.assertNotEqual(first, self.worker.name)
        request = json.loads(route.BUTTON_COPY.read_text())
        self.assertEqual(request["target"], "deck-uhid")
        self.assertEqual(request["name"], self.worker.name + route.COPY_SUFFIX)
        self.assertEqual(json.loads(route.JOURNAL.read_text())["profile_path"], str(deck))

    def test_owner_change_during_copy_release(self):
        self.label = route.PROFILE_PREFIX + "c" * 32 + route.COPY_SUFFIX
        self.worker.owner = Mock(side_effect=["owner", "new"])
        with patch.object(route.time, "sleep"), self.assertRaisesRegex(RuntimeError, "redémarré"):
            self.worker.ensure()
        self.assertFalse(route.JOURNAL.exists())

    def test_recover_only_our_copy(self):
        route.JOURNAL.write_text(json.dumps({"name": self.worker.name, "owner": "owner",
            "path": self.worker.path, "profile": self.original, "profile_path": str(self.path)}))
        bus = Mock(return_value=json.dumps({"data": ['<node><node name="CompositeDevice0"/></node>']}))
        with patch.object(route, "_read", return_value=self.label), patch.object(route, "_profile", return_value=self.original):
            self.assertTrue(route.recover(bus, lambda: "owner"))
        self.assertEqual(bus.call_args.args[-3:], ("LoadProfilePath", "s", str(self.path)))
        self.assertFalse(route.JOURNAL.exists())
