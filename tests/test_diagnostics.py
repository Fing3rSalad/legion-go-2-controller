from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.diagnostics import SessionTrace, downloads_directory, imu_state, redact, save_report


class DiagnosticTests(unittest.TestCase):
    def test_trace_counts_signals_and_keeps_only_recent_changes(self):
        trace = SessionTrace()
        for i in range(90):
            trace.count("signal.hid")
            trace.record("gyro", changes_only=True, mode=i % 2)
            trace.record("gyro", changes_only=True, mode=i % 2)
        snapshot = trace.snapshot()
        trace.count("signal.hid")
        trace.record("resume")
        self.assertEqual(snapshot["counts"], {"signal.hid": 90})
        events = snapshot["events"]
        self.assertEqual([e["mode"] for e in events], [0, 1] * 40)
        self.assertEqual([e["ms"] for e in events], sorted(e["ms"] for e in events))

    def test_redacts_identifiers_without_losing_the_error(self):
        message = redact("Failed /home/tester/log 192.0.2.84 00:11:22:33:44:55 Authorization: Bearer abc",
                         "/home/tester", "tester")
        self.assertIn("Failed <home>/log", message)
        for value in ("tester", "192.0.2.84", "00:11:22:33:44:55", "abc"):
            self.assertNotIn(value, message)

    def test_saves_each_snapshot_under_a_new_name(self):
        with TemporaryDirectory() as root:
            downloads = Path(root) / "Downloads"
            first = save_report("First diagnostic\n", downloads)
            second = save_report("Second diagnostic\n", downloads)
            self.assertNotEqual(first, second)
            self.assertEqual((downloads / first).read_text(encoding="utf-8"), "First diagnostic\n")
            self.assertEqual((downloads / second).read_text(encoding="utf-8"), "Second diagnostic\n")

    def test_resolves_localized_downloads_and_falls_back_when_unset(self):
        with TemporaryDirectory() as root:
            home = Path(root)
            with patch("backend.diagnostics.Path.home", return_value=home), \
                    patch("backend.diagnostics.subprocess.check_output", side_effect=[str(home / "Téléchargements"), str(home)]):
                self.assertEqual(downloads_directory(), home / "Téléchargements")
                self.assertEqual(downloads_directory(), home / "Downloads")

    def test_imu_reading_distinguishes_off_from_unavailable(self):
        reader = Mock(side_effect=[False, RuntimeError("handle unavailable")])
        self.assertEqual(imu_state(reader, Path("left")), "disabled")
        self.assertEqual(imu_state(reader, Path("right")), "unavailable")

    def test_driver_startup_is_distinct_from_disconnection(self):
        from backend.handle_gyro import HandlesInitializing, HandlesUnavailable
        reader = Mock(side_effect=[HandlesInitializing(), HandlesUnavailable()])
        self.assertEqual(imu_state(reader, Path("left"), HandlesInitializing), "initializing")
        self.assertEqual(imu_state(reader, Path("right"), HandlesInitializing), "unavailable")
