from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.diagnostics import downloads_directory, imu_state, redact, save_report


class DiagnosticTests(unittest.TestCase):
    def test_redacts_identifiers_without_losing_the_error(self):
        message = redact("Failed /home/tester/log 192.168.1.84 00:11:22:33:44:55 Authorization: Bearer abc",
                         "/home/tester", "tester")
        self.assertIn("Failed <home>/log", message)
        for value in ("tester", "192.168.1.84", "00:11:22:33:44:55", "abc"):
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
