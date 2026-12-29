import math
import unittest
from unittest.mock import Mock, call

from backend.detached_gyro import DetachedGyro, center, needs_bridge


class DetachedTests(unittest.TestCase):
    def setUp(self):
        self.packet = {
            "attachment": {"left": "detached", "right": "detached"},
            "left": ((100, 200, 300), (0, 4096, 0)),
            "right": ((300, 400, 500), (0, -4096, 0)),
        }

    def test_driver_versions(self):
        self.assertFalse(needs_bridge("0.84.0"))
        self.assertFalse(needs_bridge("unknown"))
        self.assertTrue(needs_bridge("0.85.0"))
        self.assertTrue(needs_bridge("0.86.1"))

    def test_both_and_each_side(self):
        for mode, degrees in (("native", (-14, -21, -28)), ("left", (-7, -14, -21)),
                              ("right", (-21, -28, -35))):
            gyro, accel = center(self.packet, mode)
            for value, expected in zip(gyro, degrees):
                self.assertAlmostEqual(math.degrees(value), expected)
            self.assertEqual(accel, (0, 9.80665, 0))

    def test_no_interference_with_native_stream(self):
        for side in ("left", "right"):
            packet = {**self.packet, "attachment": {**self.packet["attachment"], side: "portable"}}
            for mode in ("native", "left", "right"):
                self.assertIsNone(center(packet, mode))

    def test_first_wireless_handle_after_usb_reset(self):
        self.packet["attachment"]["left"] = "unknown"
        self.assertEqual(center(self.packet, "native"), center(self.packet, "right"))
        self.assertIsNotNone(center(self.packet, "right"))
        self.assertIsNone(center(self.packet, "left"))
        self.packet["attachment"]["right"] = "unknown"
        self.assertIsNone(center(self.packet, "native"))

    def test_disabled_sensor_does_not_halve_motion(self):
        self.packet["left"] = ((0, 0, 0), (0, 0, 0))
        self.assertIsNone(center(self.packet, "left"))
        self.assertEqual(center(self.packet, "native"), center(self.packet, "right"))

    def test_handoff_clears_last_rate_once(self):
        api, bus = Mock(), Mock()
        bridge = DetachedGyro(api, Mock())
        bridge.mode = "native"
        docked = {**self.packet, "attachment": dict.fromkeys(("left", "right"), "portable")}
        api.read_latest.side_effect = [None, self.packet, None, docked, docked, OSError()]
        bridge.stop.wait = Mock()
        with self.assertRaises(OSError):
            bridge._stream(bus, "/device", 1)
        gyro, accel = center(self.packet, "native")
        self.assertEqual(bus.send.call_args_list, [
            call("/device", "Gyroscope:Center", gyro),
            call("/device", "Accelerometer:Center", accel),
            call("/device", "Gyroscope:Center", (0, 0, 0)),
        ])
