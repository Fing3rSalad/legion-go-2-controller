import errno
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.handle_gyro import HandleGyro, HandlesInitializing, HandlesUnavailable, read_switch, write_switch


class HandleGyroTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.driver = root / "driver"
        self.journal = root / "journal.json"
        self.gyro = HandleGyro(self.save, self.journal, self.driver)
        self.device = self.make_device("attached")
        self.enterContext(patch("backend.handle_gyro.handle_switches", side_effect=lambda _: self.switches()))

    def switches(self):
        return {side: self.device / f"{side}_handle" / "imu_enabled" for side in ("left", "right")}

    @staticmethod
    def save(path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    def make_device(self, name):
        device = self.driver / name
        for side in ("left", "right"):
            handle = device / f"{side}_handle"
            handle.mkdir(parents=True)
            (handle / "imu_enabled").write_text("true\n")
        return device

    def state(self):
        return tuple(read_switch(path) for path in self.switches().values())

    def test_offline_requires_both_unknown_switches_and_absent_firmware(self):
        from backend.handle_gyro import handles_offline
        self.device = self.make_device("61ED.0003")
        for path in self.switches().values():
            path.write_text("unknown\n")
            path.with_name("firmware_version").write_text("0\n")
        self.assertTrue(handles_offline(self.driver))
        right = self.switches()["right"]
        right.write_text("false")
        self.assertFalse(handles_offline(self.driver))
        right.write_text("unknown")
        right.with_name("firmware_version").write_text("260310a")
        self.assertFalse(handles_offline(self.driver))
        right.unlink()
        self.assertFalse(handles_offline(self.driver))

    def test_selects_sides_and_restores_original_values_after_restart(self):
        write_switch(self.device / "right_handle" / "imu_enabled", False)
        self.gyro.apply("right")
        self.assertEqual(self.state(), (False, True))
        self.gyro.apply("left")
        self.assertEqual(self.state(), (True, False))
        self.gyro.apply("both")
        self.assertEqual(self.state(), (True, True))
        HandleGyro(self.save, self.journal, self.driver).apply("native")
        self.assertEqual(self.state(), (True, False))
        self.assertFalse(self.journal.exists())

    def test_reapplies_after_discovery_returns_new_handles(self):
        self.gyro.apply("right")
        self.device = self.make_device("detached")
        self.gyro.apply("right")
        self.assertEqual(self.state(), (False, True))
        self.gyro.apply("native")
        self.assertEqual(self.state(), (True, True))

    def test_persistent_recovery_keeps_original_values_after_reboot(self):
        recovery = self.journal.with_name("settings.json")
        self.gyro.apply("right")
        HandleGyro(self.save, self.journal, self.driver, recovery=recovery).apply("right")
        self.journal.unlink()
        restarted = HandleGyro(self.save, self.journal, self.driver, recovery=recovery)
        restarted.apply("left")
        self.assertEqual(self.state(), (True, False))
        restarted.apply("native")
        self.assertEqual(self.state(), (True, True))
        self.assertFalse(recovery.exists())

    def test_confirmed_mode_avoids_driver_reads_until_resume(self):
        offset = 0.0
        self.gyro.suspend_offset = lambda: offset
        self.gyro.apply("right")
        with patch("backend.handle_gyro.read_switch", wraps=read_switch) as read:
            self.gyro.apply("right")
            read.assert_not_called()
            write_switch(self.switches()["left"], True)
            offset += 3
            self.gyro.apply("right")
            read.assert_called()
        self.assertEqual(self.state(), (False, True))

    def test_native_confirmation_waits_for_both_sides_without_changing_firmware(self):
        offset = 0
        self.gyro.suspend_offset = lambda: offset
        self.gyro.apply("native", verify_native=True)
        offset += 10
        self.switches()["right"].write_text("unknown")
        with self.assertRaises(HandlesInitializing):
            self.gyro.apply("native", verify_native=True)
        self.switches()["right"].write_text("false")
        with patch("backend.handle_gyro.write_switch") as write:
            self.gyro.apply("native", verify_native=True)
            write.assert_not_called()
        self.assertFalse(self.journal.exists())
        with patch("backend.handle_gyro.read_switch") as read:
            self.gyro.apply("native", verify_native=True)
            read.assert_not_called()
        self.assertEqual(self.state(), (True, False))

    def test_native_confirmation_does_not_skip_new_recovery(self):
        self.gyro.apply("native", verify_native=True)
        self.save(self.journal, {"left": False, "right": True})
        self.gyro.apply("native", verify_native=True)
        self.assertEqual(self.state(), (False, True))
        self.assertFalse(self.journal.exists())

    def test_timed_out_write_already_applied(self):
        with patch.object(Path, "write_text", side_effect=TimeoutError(errno.ETIMEDOUT, "Timeout")) as write:
            write_switch(self.switches()["right"], True)
            self.assertEqual(write.call_count, 1)

    def test_unconfirmed_write_retries_once_then_defers(self):
        with patch.object(Path, "write_text", side_effect=TimeoutError(errno.ETIMEDOUT, "Timeout")) as write:
            with self.assertRaises(HandlesInitializing):
                write_switch(self.switches()["right"], False)
            self.assertEqual(write.call_count, 2)

    def test_retries_a_driver_read_timeout(self):
        with patch.object(Path, "read_text", side_effect=[OSError(errno.ETIMEDOUT, "Timeout"), "true\n"]):
            self.assertTrue(read_switch(self.switches()["right"]))

    def test_waits_until_handle_state_is_known_then_reapplies_the_mode(self):
        self.gyro.apply("right")
        self.device = self.make_device("waking")
        left = self.switches()["left"]
        left.write_text("unknown\n")
        with self.assertRaises(HandlesUnavailable):
            self.gyro.apply("right")
        left.write_text("true\n")
        self.gyro.apply("right")
        self.assertEqual(self.state(), (False, True))

    def test_deferred_restore_waits_for_usable_sensors(self):
        self.gyro.apply("right")
        left = self.switches()["left"]
        left.write_text("unknown\n")
        with patch.object(self.gyro, "_exclusive", side_effect=AssertionError("Must not wait for the HID lock")), \
                patch("backend.handle_gyro.subprocess.run") as start:
            self.gyro.schedule_restore()
        command = start.call_args.args[0]
        token, recovery = command[-2:]
        self.assertIn("systemd-run", command[0])
        self.assertEqual(Path(recovery), self.journal)
        self.assertEqual(self.gyro.pending.read_text(), token)
        with patch("backend.handle_gyro.time.sleep", side_effect=lambda _: left.write_text("false\n")):
            self.gyro.restore_when_ready(token)
        self.assertEqual(self.state(), (True, True))
        self.assertFalse(self.journal.exists())
        self.assertFalse(self.gyro.pending.exists())

    def test_new_owner_cancels_the_old_deferred_restore(self):
        self.gyro.apply("right")
        self.gyro.pending.write_text("old")
        HandleGyro(self.save, self.journal, self.driver).apply("left")
        self.gyro.restore_when_ready("old")
        self.assertEqual(self.state(), (True, False))
        self.assertTrue(self.journal.exists())

    def test_rolls_back_first_write_if_second_write_fails(self):
        right = self.device / "right_handle" / "imu_enabled"
        left = self.device / "left_handle" / "imu_enabled"
        write_switch(right, False)

        def fail_left(path, enabled):
            if path == left:
                raise OSError("Disconnected")
            write_switch(path, enabled)

        with patch("backend.handle_gyro.write_switch", side_effect=fail_left):
            with self.assertRaises(OSError):
                self.gyro.apply("right")
        self.assertEqual(self.state(), (True, False))
