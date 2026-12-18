import importlib
from types import ModuleType
import unittest
from unittest.mock import patch


class ControllerBatteryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The packet decoder can also be tested on a non-Linux build host.
        with patch.dict("sys.modules", {"fcntl": ModuleType("fcntl")}):
            cls.relay = importlib.import_module("backend.relay")

    @staticmethod
    def report(left, right, length=64):
        packet = bytearray(length)
        packet[:3] = b"\x04\x3c\x74"
        packet[5], packet[6], packet[12] = left
        packet[7], packet[8], packet[13] = right
        return packet

    def test_reads_both_detached_handles_in_either_report_length(self):
        for length in (60, 64):
            with self.subTest(length=length):
                packet = self.report((75, 1, 1), (30, 1, 1), length)
                self.assertEqual(self.relay.decode_controller_batteries(packet), {"left": 75, "right": 30})

    def test_attached_powered_off_and_unconfirmed_handles_are_hidden(self):
        for side in ((100, 4, 2), (0, 0, 0), (0, 1, 1), (30, 1, 0), (255, 1, 1)):
            with self.subTest(side=side):
                packet = self.report(side, (30, 1, 1))
                self.assertEqual(self.relay.decode_controller_batteries(packet), {"right": 30})
        packet = self.report((100, 4, 2), (0, 0, 0))
        self.assertEqual(self.relay.decode_controller_batteries(packet), {})

    def test_ignores_reports_with_a_different_tag_or_an_invalid_length(self):
        packet = self.report((75, 1, 1), (30, 1, 1))
        self.assertIsNone(self.relay.decode_controller_batteries(packet[:14]))
        packet[2] = 0x10
        self.assertIsNone(self.relay.decode_controller_batteries(packet))
