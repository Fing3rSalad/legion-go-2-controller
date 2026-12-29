import errno
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.vibration import FpsDpi, Vibration, controller_event


class VibrationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.device = self.root / "controller-61EB"
        (self.device / "touchpad").mkdir(parents=True)
        self.intensity = self.device / "rumble_intensity"
        self.haptics = self.device / "touchpad/vibration_enabled"
        self.intensity.write_text("medium\n")
        self.haptics.write_text("true\n")
        # Windows cannot create names containing the colons used by Linux HID sysfs.
        self.enterContext(patch("backend.vibration.PRODUCT", re.compile(r"controller-(61E[B-E])")))
        driver = Mock()
        driver.glob.side_effect = lambda _: self.root.iterdir()
        self.journal = self.root / "vibration-profile.json"
        self.vibration = Vibration(Mock(), driver=driver, inputs=self.root / "input", journal=self.journal)

    def test_offline_receiver_defers_writes_and_preserves_pending_restore(self):
        device = self.device.rename(self.root / "controller-61ED")
        for side in ("left_handle", "right_handle"):
            (device / side).mkdir()
            (device / side / "rumble_mode").write_text("unknown")
        haptics = device / "touchpad/vibration_enabled"
        haptics.write_text("unknown")
        with patch("backend.vibration.write_setting") as write:
            self.assertIsNone(self.vibration.apply_profile({"intensity": "low"}))
            self.assertFalse(self.journal.exists())
            self.assertIsNone(self.vibration.status()["intensity"])
            self.assertFalse(self.vibration.status()["canTest"])
            write.assert_not_called()
        # DInput with one handle online must still work.
        mode = device / "left_handle/rumble_mode"
        mode.write_text("fps")
        self.assertTrue(self.vibration.apply_profile({"intensity": "low"}))
        saved = self.journal.read_bytes()
        mode.write_text("unknown")
        self.assertIsNone(self.vibration.apply_profile({}))
        self.assertEqual(self.journal.read_bytes(), saved)
        haptics.write_text("true")
        self.assertTrue(self.vibration.apply_profile({}))
        self.assertEqual((device / "rumble_intensity").read_text().strip(), "medium")
        self.assertFalse(self.journal.exists())

    def test_touchpad_haptics_and_controller_intensity_are_independent(self):
        self.assertTrue(self.vibration.apply_profile({}, global_settings={"touchpad": False}))
        status = self.vibration.status()
        self.assertEqual((status["intensity"], status["touchpad"]), ("medium", False))
        self.assertTrue(self.vibration.apply_profile({}, global_settings={"intensity": "high"}))
        status = self.vibration.status()
        self.assertEqual((status["intensity"], status["touchpad"]), ("high", False))

    def test_fps_dpi_uses_the_driver_options_and_leaves_vibration_settings_alone(self):
        dpi = FpsDpi(Mock(), self.vibration.lock, driver=self.vibration.driver)
        path = self.device / "fps_mode_dpi"
        self.assertEqual(dpi.update(), {"dpi": None, "options": [], "failed": False})
        path.write_text("800\n")
        (self.device / "fps_mode_dpi_index").write_text("500 800 1200 1800\n")
        self.assertEqual(dpi.update(), {"dpi": 800, "options": [500, 800, 1200, 1800], "failed": False})
        self.assertTrue(dpi.update(1000)["failed"])
        self.assertEqual(path.read_text().strip(), "800")
        self.assertEqual(dpi.update(1800), {"dpi": 1800, "options": [500, 800, 1200, 1800], "failed": False})
        self.assertEqual(path.read_text().strip(), "1800")
        self.assertEqual(self.intensity.read_text().strip(), "medium")
        self.assertEqual(self.haptics.read_text().strip(), "true")

    def test_force_feedback_test_is_only_available_when_vibration_is_enabled(self):
        node = Path("/dev/input/event3")
        with patch.object(self.vibration, "endpoint", return_value=node), patch("backend.vibration._play_rumble") as play:
            self.assertTrue(self.vibration.status()["canTest"])
            self.assertFalse(self.vibration.test()["failed"])
            play.assert_called_once_with(node, 0x61EB)
            play.reset_mock()
            self.assertTrue(self.vibration.apply_profile({}, global_settings={"intensity": "off"}))
            self.assertFalse(self.vibration.status()["canTest"])
            self.assertTrue(self.vibration.test()["failed"])
            play.assert_not_called()

    def test_zero_dpi_is_unavailable_until_the_driver_returns_a_valid_value(self):
        dpi = FpsDpi(Mock(), self.vibration.lock, driver=self.vibration.driver)
        path = self.device / "fps_mode_dpi"
        path.write_text("0")
        (self.device / "fps_mode_dpi_index").write_text("500 800 1200 1800")
        self.assertIsNone(dpi.update()["dpi"])
        self.assertTrue(dpi.update(1800)["failed"])
        self.assertEqual(path.read_text(), "0")
        path.write_text("1800")
        self.assertEqual(dpi.update()["dpi"], 1800)

    def test_rejects_ambiguous_devices(self):
        second = self.root / "controller-61ED"
        second.mkdir()
        (second / "rumble_intensity").write_text("medium\n")
        self.assertFalse(self.vibration.apply_profile({}, global_settings={"intensity": "off"}))
        self.assertEqual(self.intensity.read_text().strip(), "medium")

    def test_game_profiles_inherit_and_restore_each_setting_independently(self):
        self.assertTrue(self.vibration.apply_profile({"intensity": "high", "touchpad": False}))
        self.assertEqual((self.intensity.read_text().strip(), self.haptics.read_text().strip()), ("high", "false"))
        self.assertTrue(self.vibration.apply_profile({"intensity": "low"}))
        self.assertEqual((self.intensity.read_text().strip(), self.haptics.read_text().strip()), ("low", "true"))
        restored = Vibration(Mock(), driver=self.vibration.driver, inputs=self.root / "input", journal=self.journal)
        self.assertTrue(restored.apply_profile({}))
        self.assertEqual(self.intensity.read_text().strip(), "medium")
        self.assertFalse(self.journal.exists())

    def test_stale_cleanup_leaves_new_session_profile_active(self):
        self.assertTrue(self.vibration.apply_profile({"intensity": "high"}))
        new_session = Vibration(Mock(), driver=self.vibration.driver, inputs=self.root / "input", journal=self.journal)
        self.assertTrue(new_session.apply_profile({"intensity": "low"}))
        self.assertTrue(self.vibration.apply_profile({}, expected_owner=self.vibration.owner))
        self.assertEqual(self.intensity.read_text().strip(), "low")
        self.assertTrue(new_session.apply_profile({}, expected_owner=new_session.owner))
        self.assertEqual(self.intensity.read_text().strip(), "medium")

    def test_unload_restores_after_more_than_ten_attempts_without_the_device(self):
        self.assertTrue(self.vibration.apply_profile({"intensity": "high"}))
        self.vibration.retiring = True
        self.assertFalse(self.vibration.apply_profile({"intensity": "off"}))
        with patch.object(self.vibration, "device", side_effect=[None] * 11 + [self.device]), \
                patch("backend.vibration.event_socket"), patch("backend.vibration.controller_event", return_value=True) as event, \
                patch("backend.vibration.time.sleep") as wait:
            self.vibration.restore_when_available(self.vibration.owner)
        self.assertEqual(event.call_count, 11)
        wait.assert_not_called()
        self.assertEqual(self.intensity.read_text().strip(), "medium")
        self.assertFalse(self.journal.exists())

    def test_hid_events_filter_virtual_and_untrusted_devices(self):
        sock = Mock()
        for header, pid, expected in [
            (b"bind@/devices/controller-61EB", 0, True),
            (b"unbind@/devices/controller-61ED", 0, True),
            (b"change@/devices/controller-61EB", 0, False),
            (b"bind@/devices/0003:054C:0DF2.0032", 0, False),
            (b"bind@/devices/controller-61EB", 123, False),
        ]:
            sock.recvfrom.return_value = (header + b"\0SUBSYSTEM=hid\0", (pid, 1))
            self.assertEqual(controller_event(sock), expected)

    def test_transient_io_error_recovers_without_rewriting_correct_value(self):
        from backend import vibration
        original = vibration.read_setting
        calls = []

        def read(path):
            calls.append(path)
            if len(calls) == 1:
                raise OSError(errno.EIO, "reset")
            return original(path)

        with patch("backend.vibration.read_setting", side_effect=read), \
                patch.object(Path, "write_text") as write, patch("backend.vibration.time.sleep") as wait:
            self.assertTrue(self.vibration.apply_profile({}, global_settings={"intensity": "medium"}))
        wait.assert_called_once()
        write.assert_not_called()
        self.vibration.logger.warning.assert_not_called()

    def test_permanent_io_error_is_bounded_and_identifies_attribute(self):
        with patch.object(Path, "write_text", side_effect=lambda *a, **k: self._fail_write()), \
                patch("backend.vibration.time.sleep") as wait:
            self.assertFalse(self.vibration.apply_profile({}, global_settings={"intensity": "low"}))
        self.assertEqual(wait.call_count, 3)
        self.vibration.logger.warning.assert_called_once()
        message = str(self.vibration.logger.warning.call_args.args[1])
        self.assertIn("rumble_intensity", message)
        self.assertIn("write", message)

    @staticmethod
    def _fail_write():
        raise OSError(errno.EIO, "reset")

    def test_reapplies_saved_global_values_after_a_driver_reset(self):
        global_settings = {"touchpad": True, "intensity": "high"}
        self.haptics.write_text("false\n")
        self.assertTrue(self.vibration.apply_profile({}, global_settings=global_settings))
        self.assertEqual((self.intensity.read_text().strip(), self.haptics.read_text().strip()), ("high", "true"))
        self.assertFalse(self.journal.exists())
        self.assertTrue(self.vibration.apply_profile({"touchpad": False}, global_settings=global_settings))
        self.assertEqual(self.haptics.read_text().strip(), "false")
        self.assertTrue(self.vibration.apply_profile({}, expected_owner=self.vibration.owner))
        self.assertEqual(self.haptics.read_text().strip(), "true")
