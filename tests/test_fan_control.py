import errno
import logging
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from backend import fan_control
from backend import fan_logic


@unittest.skipUnless(os.name == "posix", "uses Linux advisory file locking")
class FanLeaseTests(unittest.TestCase):
    def test_guard_can_acquire_real_lease_after_failed_close(self):
        import fcntl

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        port = root / "fake-port"
        port.touch()
        self.enterContext(patch.object(fan_control, "_PORT", port))
        journal = root / "ownership.json"
        journal.write_text("[2500]")
        logger = logging.getLogger(__name__)
        fan = fan_control.FanControl(None, logger, None, None, None, journal)
        fan.available = True
        fan._word = Mock(return_value=2500)
        fan._ec = Mock(side_effect=OSError("simulated failure"))
        self.assertTrue(fan._claim(None))
        fan.guard_armed = True
        with journal.with_suffix(".lock").open("a") as probe:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertLogs(logger, level="ERROR"):
                fan.close()
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertTrue(journal.exists())
        guard = fan_control.FanControl(None, logger, None, None, None, journal)
        guard._word = Mock(side_effect=[2500, 2500, 0])
        guard._ec = Mock()
        guard._restore_once()
        self.assertEqual(guard._ec.call_count, 2)
        self.assertFalse(journal.exists())


class FanControlTests(unittest.TestCase):
    def setUp(self):
        settings_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.temperature = 58
        self.offset = 0
        self.fan = fan_control.FanControl(
            Path(settings_dir) / "fan-control.json", logging.getLogger(__name__),
            fan_logic, lambda: self.offset, 1, Path(settings_dir) / "ownership.json",
        )
        self.fan.available = True
        self.guard = self.enterContext(patch.object(fan_control.subprocess, "run"))
        self.registers = {0xC683: 177, 0xC6C0: 0x08, 0xC6C1: 0x07}
        self.writes = []
        self.enterContext(patch.object(self.fan, "_ec", side_effect=self.ec))
        self.sensor = self.enterContext(patch.object(self.fan, "_temperature", side_effect=lambda: self.temperature))
        self.enterContext(patch.object(fan_control.os, "open", return_value=42))
        self.enterContext(patch.object(fan_control.os, "close"))
        self.enterContext(patch.object(fan_control.os, "O_NOFOLLOW", 0, create=True))
        self.flock = Mock()
        self.enterContext(patch.dict(sys.modules, {"fcntl": SimpleNamespace(
            flock=self.flock, LOCK_EX=2, LOCK_NB=4,
        )}))

    def ec(self, _fd, register, value=None):
        if value is None:
            return self.registers.get(register, 0)
        self.registers[register] = value
        self.writes.append((register, value))

    def override_rpm(self):
        return self.registers.get(0xC6C8, 0) | (self.registers.get(0xC6C9, 0) << 8)

    def test_module_disable_releases_firmware_and_keeps_saved_settings(self):
        self.fan.update({"enabled": True, "mode": "fixed", "fixedRpm": 2500})
        self.assertEqual(self.override_rpm(), 2500)
        self.fan.set_module_enabled(False)
        self.assertEqual(self.override_rpm(), 0)
        self.assertTrue(self.fan.settings["enabled"])
        self.assertIsNone(self.fan.tick())
        self.fan.set_module_enabled(True)
        self.assertEqual(self.override_rpm(), 2500)

    def test_module_handoff_stays_pending_until_firmware_readback_succeeds(self):
        self.fan.update({"enabled": True, "mode": "fixed", "fixedRpm": 2500})
        with patch.object(self.fan, "_ec", side_effect=self.ignore_fan_override_write):
            self.fan.set_module_enabled(False)
            self.assertTrue(self.fan.handoff_pending)
            self.assertIsNotNone(self.fan.tick())
            self.assertEqual(self.override_rpm(), 2500)
        self.assertIsNone(self.fan.tick())
        self.assertFalse(self.fan.handoff_pending)
        self.assertEqual(self.override_rpm(), 0)
        self.assertTrue(self.fan.settings["enabled"])

    def ignore_fan_override_write(self, fd, register, value=None):
        if register in (0xC6C8, 0xC6C9) and value is not None:
            return None
        return self.ec(fd, register, value)

    def test_failed_close_yields_lease_and_journal_to_guard(self):
        fan = self.fan
        fan.update({"enabled": True, "mode": "fixed", "fixedRpm": 2500})
        with patch.object(fan, "_ec", side_effect=self.ignore_fan_override_write):
            fan.close()
        self.assertIsNone(fan.lease)
        self.assertTrue(fan.handoff_pending)
        self.assertTrue(fan.ownership.exists())
        self.assertEqual(self.override_rpm(), 2500)
        writes = len(self.writes)
        fan.set_module_enabled(True)
        fan.close()
        self.assertIsNone(fan.tick())
        self.assertEqual(len(self.writes), writes)
        guard = fan_control.FanControl(None, fan.logger, None, None, None, fan.ownership)
        with patch.object(guard, "_ec", side_effect=self.ec):
            guard._restore_orphan()
        self.assertEqual(self.override_rpm(), 0)
        self.assertFalse(fan.ownership.exists())

    def test_original_legion_go_disables_fan_module(self):
        dmi = self.fan.path.parent
        (dmi / "product_version").write_text("Legion Go 8APU1")
        (dmi / "product_name").write_text("83E1")
        self.fan.available = False
        with patch.object(fan_control, "_DMI", dmi):
            self.fan.start()
        self.assertFalse(self.fan.status()["modelSupported"])
        self.assertFalse(self.fan.status()["available"])
        self.assertTrue(self.fan.update({"enabled": True})["failed"])
        self.assertEqual(self.writes, [])

    def test_go2_still_exposes_fan_module(self):
        dmi = self.fan.path.parent
        with patch.object(fan_control, "_DMI", dmi), \
                patch.object(fan_control.os, "geteuid", return_value=0, create=True), \
                patch.object(fan_control.os.path, "exists", return_value=True):
            for model in ("8ASP2", "8AHP2"):
                with self.subTest(model=model):
                    (dmi / "product_version").write_text(f"Legion Go 2 {model}")
                    self.fan.start()
                    self.assertTrue(self.fan.status()["modelSupported"])
                    self.assertTrue(self.fan.status()["available"])

    def test_idle_and_disable_without_touching_another_controller(self):
        self.registers[0xC6C8] = 50
        self.assertIsNone(self.fan.tick())
        self.assertTrue(self.fan.update({"enabled": True})["conflict"])
        self.fan.update({"enabled": False})
        self.fan.close()
        self.assertEqual(self.writes, [])

    def test_fixed_mode_protection_and_shutdown(self):
        self.fan.update({"enabled": True, "mode": "fixed", "fixedRpm": 1500})
        self.assertEqual(self.override_rpm(), 1500)
        self.temperature = 95
        self.fan.tick()
        self.assertEqual(self.override_rpm(), 3800)
        self.temperature = 101
        self.fan.tick()
        self.assertEqual(self.override_rpm(), 5200)
        self.fan.close()
        self.assertEqual(self.override_rpm(), 0)

    def test_sensor_loss_releases_and_can_recover(self):
        self.fan.update({"enabled": True})
        self.sensor.side_effect = OSError("Sensor disappeared")
        self.fan.tick()
        self.assertEqual(self.override_rpm(), 0)
        self.assertTrue(self.fan.status()["fault"])
        self.sensor.side_effect = None
        self.sensor.return_value = 58
        self.fan.tick()
        self.assertEqual(self.override_rpm(), 1800)

    def test_short_resume_reapplies_the_same_target(self):
        self.fan.update({"enabled": True})
        self.writes.clear()
        self.fan.tick()
        self.assertEqual(self.writes, [])
        self.offset = 2
        self.registers.update({0xC6C8: 0, 0xC6C9: 0})
        self.fan.tick()
        self.assertEqual(self.override_rpm(), 1800)

    def test_power_profiles_and_invalid_curve(self):
        points = [[0, 1500], [50, 2000], [65, 2300], [75, 2800], [85, 3200], [100, 4000]]
        status = self.fan.update({"enabled": True, "curves": {"quiet": points}})
        self.assertEqual(status["stats"]["target"], 1800)
        self.registers[0xC683] = 178
        self.fan.tick()
        self.assertEqual(self.override_rpm(), 2000)
        points = [[0, 1500], [50, 0], *points[2:]]
        self.assertTrue(self.fan.update({"curves": {"quiet": points}})["failed"])
        self.assertEqual(self.override_rpm(), 2000)
        self.fan.update({"enabled": False})
        self.assertEqual(self.override_rpm(), 0)

    def test_handoff_after_forced_exit_recovers_known_override(self):
        self.fan.ownership.write_text("[1800]")
        self.registers.update({0xC6C8: 8, 0xC6C9: 7})
        status = self.fan.update({"enabled": True, "mode": "fixed", "fixedRpm": 2500})
        self.assertFalse(status["conflict"])
        self.assertEqual(self.override_rpm(), 2500)
        self.assertEqual(self.fan.ownership.read_text(), "[2500]")
        self.fan.close()
        self.assertEqual(self.override_rpm(), 0)
        self.assertFalse(self.fan.ownership.exists())

    def test_guard_launches_before_first_override_write(self):
        self.guard.side_effect = lambda *args, **kwargs: self.assertEqual(self.writes, [])
        self.fan.update({"enabled": True})
        self.fan.tick()
        self.guard.assert_called_once()
        self.assertIn("--property=Before=plugin_loader.service", self.guard.call_args.args[0])
        self.assertEqual(self.override_rpm(), 1800)

    def test_no_override_if_guard_cannot_be_started(self):
        self.guard.side_effect = fan_control.subprocess.TimeoutExpired("systemd-run", 3)
        status = self.fan.update({"enabled": True})
        self.assertTrue(status["fault"])
        self.assertEqual(self.writes, [])
        self.assertIsNone(self.fan.lease)

    def test_guard_restores_only_the_recorded_override(self):
        self.registers.update({0xC6C8: 8, 0xC6C9: 7})
        self.fan._restore_orphan()
        self.assertEqual(self.writes, [])
        self.fan.ownership.write_text("[1800]")
        self.fan._restore_orphan()
        self.assertEqual(self.override_rpm(), 0)
        self.assertFalse(self.fan.ownership.exists())
        self.flock.assert_called_with(42, 2)

    def test_guard_retries_after_a_partial_ec_write(self):
        self.fan.ownership.write_text("[1800]")
        self.registers.update({0xC6C8: 8, 0xC6C9: 7})
        failed = False

        def ec(fd, address, value=None):
            nonlocal failed
            if address == 0xC6C9 and value == 0 and not failed:
                failed = True
                raise OSError(errno.EIO, "Temporary EC error")
            return self.ec(fd, address, value)

        with patch.object(self.fan, "_ec", side_effect=ec), patch("backend.fan_control.time.sleep") as wait:
            self.fan._restore_orphan()
        wait.assert_called_once_with(0.25)
        self.assertEqual(self.flock.call_count, 2)
        self.assertEqual(self.override_rpm(), 0)
        self.assertFalse(self.fan.ownership.exists())

    def test_disabled_start_recovers_partial_write(self):
        self.fan.ownership.write_text("[8, 1800]")
        self.registers[0xC6C8] = 8
        self.assertIsNone(self.fan.tick())
        self.assertEqual(self.override_rpm(), 0)
        self.assertFalse(self.fan.ownership.exists())

    def test_live_owner_or_foreign_override_is_left_alone(self):
        self.fan.ownership.write_text("[1800]")
        self.registers.update({0xC6C8: 8, 0xC6C9: 7})
        self.flock.side_effect = BlockingIOError
        self.assertTrue(self.fan.update({"enabled": True})["conflict"])
        self.assertEqual(self.writes, [])
        self.assertTrue(self.fan.ownership.exists())
        self.flock.side_effect = None
        self.registers[0xC6C8] = 50
        self.fan.tick()
        self.assertTrue(self.fan.status()["conflict"])
        self.assertEqual(self.writes, [])
