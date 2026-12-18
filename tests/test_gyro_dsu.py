import logging
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.gyro_dsu import GyroDsu, remove_if_uninstalled


class GyroDsuTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.marker = self.root / "consent"
        self.marker.touch()
        self.package = self.root / "package"

    def test_existing_server_is_never_replaced_or_stopped(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as external:
            external.bind(("127.0.0.1", 0))
            dsu = GyroDsu(self.marker, logging.getLogger(__name__), address=external.getsockname())
            with patch("backend.gyro_dsu.subprocess.Popen") as launch:
                dsu.sync(True)
                self.assertEqual(dsu.error, "gyroDsuPortBusy")
                dsu.close()
                launch.assert_not_called()
            self.assertGreater(external.getsockname()[1], 0)

    def test_uninstall_removes_consent_after_grace(self):
        remove_if_uninstalled(self.package, self.marker, wait=0, grace=0, interval=0)
        self.assertFalse(self.marker.exists())

    def test_right_imu_status_updates_from_server(self):
        dsu = GyroDsu(self.marker, logging.getLogger(__name__))
        dsu.process = Mock()
        dsu.process.poll.return_value = None
        dsu.status_fd = 123
        with patch("backend.gyro_dsu.os.read", side_effect=[BlockingIOError(), b"01", b"0"]):
            self.assertFalse(dsu.status()["rightAvailable"])
            self.assertTrue(dsu.status()["rightAvailable"])
            self.assertFalse(dsu.status()["rightAvailable"])

    def test_replacing_package_during_update_keeps_consent(self):
        with patch("backend.gyro_dsu.time.sleep", side_effect=lambda _: self.package.mkdir()):
            remove_if_uninstalled(self.package, self.marker)
        self.assertTrue(self.marker.is_file())

    def test_cleanup_keeps_new_consent_from_a_later_install(self):
        stat = self.marker.stat()
        replacement = self.root / "replacement"
        replacement.touch()
        replacement.replace(self.marker)
        remove_if_uninstalled(self.package, self.marker, (stat.st_ino, stat.st_mtime_ns),
                              wait=0, grace=0, interval=0)
        self.assertTrue(self.marker.is_file())

    def test_scheduled_cleanup_runs_after_the_package_is_gone(self):
        dsu = GyroDsu(self.marker, logging.getLogger(__name__))
        with patch("backend.gyro_dsu.PACKAGE", self.package), patch("backend.gyro_dsu.subprocess.run") as launch:
            dsu.schedule_uninstall_cleanup()
        command = launch.call_args.args[0]
        python_args = command[command.index("/usr/bin/python3") + 1:]
        subprocess.run([sys.executable, *python_args], check=True, timeout=30)
        self.assertFalse(self.marker.exists())
