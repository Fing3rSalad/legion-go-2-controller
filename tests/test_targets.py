from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend import targets


class CompositeDetectionTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(targets.composite_name.cache_clear)
        self.product = Path(self.enterContext(TemporaryDirectory())) / "product_name"
        self.enterContext(patch.object(targets, "PRODUCT_NAME", self.product))
        self.go1 = f"{targets.ROOT}/CompositeDevice0"
        self.go2 = f"{targets.ROOT}/CompositeDevice1"
        self.bus = Mock()
        self.bus.string_reply.return_value = '<node><node name="CompositeDevice0"/><node name="CompositeDevice1"/></node>'
        names = {self.go1: "Lenovo Legion Go", self.go2: "Lenovo Legion Go 2"}
        self.bus.string_property.side_effect = lambda path, *_: names[path]

    def test_selects_go1_composite_only_on_original_legion_go(self):
        self.product.write_text("83E1\n")
        self.assertEqual(targets.composite(self.bus), self.go1)

    def test_keeps_go2_selection_on_both_go2_models_and_unknown_hardware(self):
        for model in ("83N0", "83N1", "unknown"):
            with self.subTest(model=model):
                targets.composite_name.cache_clear()
                self.product.write_text(model + "\n")
                self.assertEqual(targets.composite(self.bus), self.go2)


class DirectTargetTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(targets, "os_id", return_value="bazzite"))
        self.direct = targets.DirectController(self.home)

    def test_only_explicit_override_without_running_ogui(self):
        proc = self.home / "123"
        proc.mkdir()
        comm = proc / "comm"
        comm.write_text("steam\n")
        with patch.object(Path, "iterdir", return_value=[proc]):
            self.assertFalse(targets.direct_enabled(self.home))
            marker = self.home / ".config/gamescope-session-plus/sessions.d/ogui-steam"
            marker.parent.mkdir(parents=True)
            marker.touch()
            self.assertTrue(targets.direct_enabled(self.home))
            comm.write_text("opengamepad-ui.\n")
            self.assertFalse(targets.direct_enabled(self.home))

    def test_steamos_direct_without_portal(self):
        with patch.object(targets, "os_id", return_value="steamos"), patch.object(Path, "iterdir", return_value=[]):
            self.assertIsNone(targets.portal_enabled(self.home))
            self.assertTrue(targets.direct_enabled(self.home))

    def test_pending_portal_change_does_not_change_live_routing(self):
        with patch.object(Path, "iterdir", return_value=[]):
            self.assertTrue(targets.direct_enabled(self.home, True))
            marker = self.home / targets.OGUI_OVERRIDE
            marker.parent.mkdir(parents=True)
            marker.touch()
            self.assertFalse(targets.direct_enabled(self.home, False))

    def simulate(self, pad):
        self.devices = [pad, "keyboard", "mouse"]
        if pad == "xbox-elite":
            self.devices.append("touchpad")
        self.enabled = self.enterContext(patch.object(targets, "direct_enabled", return_value=True))
        self.enterContext(patch.object(targets, "composite", return_value="legion"))
        self.enterContext(patch.object(Path, "glob", return_value=[]))
        self.enterContext(patch.object(targets.time, "sleep"))
        self.enterContext(patch.object(targets, "prop", side_effect=lambda *_: ["as", "3", *self.devices]))
        self.enterContext(patch.object(targets, "_read_string", side_effect=lambda p, *_: p))
        self.enterContext(patch.object(targets, "_current", side_effect=lambda _: (self.devices[0], "")))
        self.send = self.enterContext(patch.object(targets, "_send",
            side_effect=lambda _, devices: setattr(self, "devices", devices)))

    def test_switch_and_restore_preserve_original_xbox_layout(self):
        self.simulate("xbox-elite")
        self.direct.select("ds5-edge")
        self.assertEqual(self.devices, ["ds5-edge", "keyboard", "mouse"])
        self.direct.select("deck-uhid")
        self.direct.select("deck-uhid")
        self.assertEqual(self.send.call_count, 2)
        self.direct.restore()
        self.assertEqual(self.devices, ["xbox-elite", "keyboard", "mouse", "touchpad"])

    def test_partial_xbox_switch_rolls_back_without_touchpad(self):
        self.simulate("ds5-edge")
        original = self.devices.copy()

        def apply(path, devices):
            self.devices = [device for device in devices if device != "touchpad"]

        self.send.side_effect = apply
        with self.assertRaises(RuntimeError):
            self.direct.select("xbox-elite")
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.devices, original)
        self.assertIsNone(self.direct.original)

    def test_confirmation_waits_for_accessories_in_any_order(self):
        requested = ["xbox-elite", "keyboard", "mouse", "touchpad"]
        with patch.object(targets.time, "sleep"), patch.object(
                targets, "_layout", side_effect=[requested[:-1], requested[::-1]]) as read:
            self.assertTrue(targets._confirmed("legion", requested))
            self.assertEqual(read.call_count, 2)

    def test_same_pad_repairs_missing_device_and_restores_original_layout(self):
        for pad, missing in (("xbox-elite", "touchpad"), ("deck-uhid", "keyboard"), ("ds5-edge", "mouse")):
            with self.subTest(pad=pad, missing=missing):
                self.simulate(pad)
                self.devices.remove(missing)
                original = self.devices.copy()
                self.direct.select(pad)
                self.assertIn(missing, self.devices)
                self.devices.reverse()
                self.direct.select(pad)
                self.send.assert_called_once()
                self.direct.restore()
                self.assertEqual(self.devices, original)

    def test_active_ogui_or_ambiguous_layout_prevents_write(self):
        self.simulate("deck-uhid")
        self.enabled.return_value = False
        with self.assertRaises(RuntimeError):
            self.direct.select("xbox-elite")
        self.enabled.return_value = True
        self.devices.append("ds5-edge")
        with self.assertRaises(RuntimeError):
            self.direct.select("xbox-elite")
        self.send.assert_not_called()

    def test_failed_confirmation_restores_previous_target(self):
        self.simulate("ds5-edge")
        with patch.object(targets, "_confirmed", side_effect=[False, True]):
            with self.assertRaises(RuntimeError):
                self.direct.select("xbox-elite")
        self.assertIn("touchpad", self.send.call_args_list[0].args[1])
        self.assertEqual(self.devices, ["ds5-edge", "keyboard", "mouse"])
        self.assertIsNone(self.direct.original)

    def test_restore_does_not_overwrite_external_selection(self):
        self.simulate("xbox-elite")
        self.direct.select("ds5-edge")
        self.devices[0] = "deck-uhid"
        self.direct.restore()
        self.send.assert_called_once()
