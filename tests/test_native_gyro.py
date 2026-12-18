import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from backend.native_gyro import NativeGyro


class NativeGyroTests(unittest.TestCase):
    def setUp(self):
        self.journal = Path(self.enterContext(tempfile.TemporaryDirectory())) / "filters.json"
        self.path = "/org/shadowblip/InputPlumber/CompositeDevice0"
        self.source = "hidraw://hidraw2"
        self.owner = ":1.19"
        self.other = "evdev://event3"
        self.axis = "Gamepad:Axis:LeftStick"
        self.imu = {f"{kind}:{side}" for side in ("Left", "Right", "Center")
                    for kind in ("Gyroscope", "Accelerometer")}
        self.initial = self.events("Left", "Right")
        self.filters = {self.source: sorted(self.initial | {self.axis}), self.other: ["Keyboard:KeyF1"]}
        self.api = Mock()
        self.api.IMU = self.imu
        self.api.SERVICE = "org.shadowblip.InputPlumber"
        self.api.parse_map.side_effect = lambda value: {key: values.copy() for key, values in value.items()}
        self.api.prop.side_effect = lambda _path, key: (
            self.filters if key == "FilteredEvents" else {self.source: sorted(self.imu)}
        )
        self.api.discover.side_effect = lambda **_: (self.path, self.source, "/dev/hidraw")
        self.api.owner.side_effect = lambda: self.owner
        self.api.busctl.side_effect = lambda *args: self.path
        self.api.write_map.side_effect = lambda _path, filters: setattr(self, "filters", filters)
        self.api.atomic_json.side_effect = lambda path, entry: path.write_text(json.dumps(entry))
        self.gyro = NativeGyro(self.api, self.journal)

    def events(self, *sides):
        return {event for event in self.imu if event.split(":")[1] in sides}

    def active(self):
        return set(self.filters[self.source]) & self.imu

    def test_selects_right_left_both_and_returns_to_original(self):
        for mode, excluded in (("right", ("Center", "Left")), ("left", ("Center", "Right")), ("both", ("Center",))):
            self.gyro.apply(mode)
            self.assertEqual(self.active(), self.events(*excluded))
            self.assertIn(self.axis, self.filters[self.source])
            self.assertEqual(self.filters[self.other], ["Keyboard:KeyF1"])
        self.gyro.apply("native")
        self.assertEqual(self.active(), self.initial)
        self.assertFalse(self.journal.exists())

    def test_reapplies_after_inputplumber_restores_its_defaults(self):
        self.gyro.apply("right")
        self.api.write_map.reset_mock()
        self.gyro.apply("right")
        self.api.write_map.assert_not_called()
        self.filters[self.source] = sorted(self.initial | {self.axis})
        self.gyro.apply("right")
        self.assertEqual(self.active(), self.events("Center", "Left"))

    def test_recovers_previous_instance_without_overwriting_other_sources(self):
        self.gyro.apply("both")
        self.filters[self.other] = ["Keyboard:KeyF2"]
        next_instance = NativeGyro(self.api, self.journal)
        next_instance.restore()
        self.assertEqual(self.active(), self.initial)
        self.assertEqual(self.filters[self.other], ["Keyboard:KeyF2"])

    def test_leaves_unrecognized_external_motion_filters_alone(self):
        self.gyro.apply("right")
        self.filters[self.source] = sorted(self.events("Right"))
        with self.assertRaises(RuntimeError):
            self.gyro.apply("right")
        self.gyro.restore()
        self.assertEqual(self.active(), self.events("Right"))
