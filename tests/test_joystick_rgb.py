import asyncio
import errno
import threading
import tempfile
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, Mock, patch

from backend import joystick_rgb
from backend.joystick_rgb import JoystickRgb, Reading


class JoystickRgbTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.offset = 0
        self.enterContext(patch.object(joystick_rgb, "suspend_offset", side_effect=lambda: self.offset))
        self.enterContext(patch.object(joystick_rgb, "WAKE_DELAYS", (.01, .01, .01, .01)))
        self.enterContext(patch.object(joystick_rgb, "CAPTURE_DELAY", .01))
        self.driver = self.enterContext(patch.object(Path, "readlink", return_value=Path("hid-lenovo-go")))
        self.snapshot = self.enterContext(patch.object(JoystickRgb, "_snapshot", return_value=Reading(
            {"enabled": "true", "brightness": "60"}, 100, (255, 255, 255), "1")))
        self.rgb = JoystickRgb(logger=Mock())
        self.rgb.steam_supported = True
        self.values = {"enabled": "true", "brightness": "0", "max_brightness": "100"}
        self.rgb._read = Mock(side_effect=self.values.__getitem__)
        self.rgb._write = Mock(side_effect=self.values.__setitem__)
        self.snapshot.reset_mock()

    async def start(self):
        self.done = asyncio.Event()
        self.notify = AsyncMock(side_effect=lambda *_: self.done.set())
        task = asyncio.create_task(self.rgb.watch(self.notify))

        async def stop():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.addAsyncCleanup(stop)
        await asyncio.sleep(0)

    async def complete(self):
        await asyncio.wait_for(self.done.wait(), 1)
        self.assertFalse(self.rgb.recovering)
        self.snapshot.assert_not_called()

    async def restart_with_measurement(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory())) / "rgb-brightness.json"
        self.rgb.cache_path = cache
        self.rgb.track_steam_brightness(True, 46)
        self.rgb.pending.clear()
        self.values["brightness"] = "18"
        await self.rgb._capture()
        self.rgb.track_steam_brightness(False, 0)
        self.values["brightness"] = "0"
        self.rgb = JoystickRgb(cache_path=cache)
        self.rgb._read = Mock(side_effect=self.values.__getitem__)
        self.rgb._write = Mock(side_effect=self.values.__setitem__)
        self.snapshot.reset_mock()

    async def test_disabled_restart_sleep_and_reactivation(self):
        await self.restart_with_measurement()
        self.values["enabled"] = "false"
        self.rgb.track_steam_brightness(False, 0)
        await self.start()
        self.rgb.request_resume()
        await self.complete()
        self.rgb._write.assert_not_called()
        self.done.clear()
        self.values["enabled"] = "true"
        self.rgb.track_steam_brightness(True, 46)
        await self.complete()
        self.rgb._write.assert_called_once_with("brightness", "18")
        self.notify.assert_awaited_with("rgb_resume", 46, False)

    async def test_restart_preserves_live_value_and_skips_duplicate_save(self):
        await self.restart_with_measurement()
        self.values["brightness"] = "19"
        self.rgb.track_steam_brightness(True, 46)
        self.rgb.pending.clear()
        await self.rgb._resume_once()
        self.rgb._write.assert_not_called()
        self.assertEqual(JoystickRgb(cache_path=self.rgb.cache_path).saved, (46, 19, 100))
        with patch.object(self.rgb, "_save_measurement") as save:
            await self.rgb._capture()
            save.assert_not_called()

    async def test_restart_different_slider_or_scale_never_writes_stale_raw(self):
        await self.restart_with_measurement()
        self.values["max_brightness"] = "255"
        self.rgb.track_steam_brightness(True, 46)
        self.rgb.pending.clear()
        await self.rgb._resume_once()
        self.assertTrue(self.rgb.replay_steam)
        self.rgb.reset_tracking()
        self.values["max_brightness"] = "100"
        self.rgb.track_steam_brightness(False, 46)
        self.rgb.track_steam_brightness(True, 47)
        self.rgb.pending.clear()
        await self.rgb._resume_once()
        self.assertTrue(self.rgb.replay_steam)
        self.rgb._write.assert_not_called()

    async def test_invalid_or_unwritable_cache_is_nonfatal(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory())) / "rgb.json"
        for content in ('{', 'null', '{"percent":46,"raw":101,"maximum":100}',
                        '{"percent":46,"raw":true,"maximum":100}'):
            cache.write_text(content)
            self.assertIsNone(JoystickRgb(cache_path=cache).saved)
        self.rgb.cache_path = cache
        with patch.object(self.rgb, "_save_measurement", side_effect=PermissionError()):
            await self.rgb._remember_measurement(46, (18, 100))
        self.assertEqual(self.rgb.physical, (18, 100))
        self.assertIsNone(self.rgb.saved)

    async def test_idle_and_post_confirmation_do_not_read_again(self):
        await self.start()
        await asyncio.sleep(.04)
        self.driver.assert_not_called()
        self.rgb.request_resume()
        await self.complete()
        self.rgb._write.assert_called_once_with("brightness", "60")
        self.rgb._read.reset_mock()
        await asyncio.sleep(.05)
        self.rgb._read.assert_not_called()
        self.notify.assert_awaited_once_with("rgb_resume", 60, False)

    async def test_hid_burst_and_desktop_transition_use_last_steam_value(self):
        await self.start()
        self.rgb.track_steam_brightness(True, 80)
        for _ in range(4):
            self.rgb.request_resume()
            await asyncio.sleep(0)
        self.rgb.track_steam_brightness(True, 0)
        await self.complete()
        self.rgb._write.assert_not_called()
        self.driver.assert_called_once()
        self.notify.assert_awaited_once_with("rgb_resume", 80, True)

    async def test_zero_notification_before_hid_event(self):
        await self.start()
        self.rgb.track_steam_brightness(True, 37)
        self.offset = 2
        self.rgb.track_steam_brightness(True, 0)
        await self.complete()
        self.rgb._write.assert_not_called()
        self.notify.assert_awaited_once_with("rgb_resume", 37, True)

    async def test_exact_physical_value_after_rapid_edits_and_repeated_wakes(self):
        await self.start()
        self.values["brightness"] = "18"
        for percent in (99, 98, 51, 47, 46, 46):
            self.rgb.track_steam_brightness(True, percent)
        await asyncio.sleep(.06)
        self.driver.assert_called_once()
        self.assertEqual(self.rgb.physical, (18, 100))
        self.rgb.track_steam_brightness(True, 46)
        await asyncio.sleep(.04)
        self.driver.assert_called_once()
        for _ in range(2):
            self.done.clear()
            self.values["brightness"] = "0"
            self.offset += 8
            self.rgb.track_steam_brightness(True, 0)
            self.rgb.request_resume()
            await self.complete()
            self.assertEqual(self.values["brightness"], "18")
            self.notify.assert_awaited_with("rgb_resume", 46, False)
        self.assertEqual(self.rgb._write.call_count, 2)

    async def test_reactivate_after_disabled_wake_from_decky_and_steam(self):
        await self.start()
        self.values["brightness"] = "18"
        captured = asyncio.Event()
        capture = self.rgb._capture

        async def initial_capture():
            await capture()
            captured.set()

        with patch.object(self.rgb, "_capture", initial_capture):
            self.rgb.track_steam_brightness(True, 46)
            await asyncio.wait_for(captured.wait(), 1)
        self.assertEqual(self.rgb.physical, (18, 100))
        for explicit in (True, False):
            self.rgb._write.reset_mock()
            self.rgb.track_steam_brightness(False, 46, explicit)
            self.values.update(enabled="false", brightness="0")
            self.offset += 8
            self.done.clear()
            self.rgb.request_resume()
            self.rgb.track_steam_brightness(False, 0)
            await self.complete()
            self.notify.assert_awaited_with("rgb_resume", 0, False)
            self.rgb._write.assert_not_called()
            self.assertEqual(self.rgb.physical, (18, 100))
            self.values["enabled"] = "true"
            self.done.clear()
            self.rgb.track_steam_brightness(True, 46, explicit)
            self.rgb.track_steam_brightness(True, 46)
            await self.complete()
            self.notify.assert_awaited_with("rgb_resume", 46, False)
            self.rgb._write.assert_called_once_with("brightness", "18")
            self.rgb._read.reset_mock()
            self.rgb.track_steam_brightness(True, 46)
            await asyncio.sleep(.05)
            self.rgb._read.assert_not_called()

    async def test_reactivation_respects_new_slider_and_scale(self):
        await self.start()
        for percent, maximum in [(70, "100"), (46, "255")]:
            self.rgb.track_steam_brightness(True, 46)
            self.rgb.physical = (18, 100)
            self.rgb.track_steam_brightness(False, 46)
            self.values["max_brightness"] = maximum
            self.done.clear()
            self.rgb.track_steam_brightness(True, percent)
            await self.complete()
            self.notify.assert_awaited_with("rgb_resume", percent, True)
            self.rgb._write.assert_not_called()

    async def test_reactivation_cancelled_by_off_or_zero(self):
        await self.start()
        for enabled in (False, True):
            self.rgb.track_steam_brightness(True, 46)
            self.rgb.physical = (18, 100)
            self.rgb.track_steam_brightness(False, 46)
            self.rgb.track_steam_brightness(True, 46)
            await asyncio.sleep(.001)
            self.rgb.track_steam_brightness(enabled, 0, True)
            await asyncio.sleep(.05)
            self.rgb._write.assert_not_called()
            self.assertEqual(self.rgb.target_percent(), 0)

    async def test_reactivation_keeps_nonzero_driver_value(self):
        await self.start()
        self.rgb.track_steam_brightness(False, 50)
        self.values["brightness"] = "21"
        self.rgb.track_steam_brightness(True, 50)
        await self.complete()
        self.rgb._write.assert_not_called()
        self.assertEqual(self.rgb.physical, (21, 100))

    async def test_existing_raw_value_never_becomes_steam_percent(self):
        self.rgb.track_steam_brightness(True, 46)
        self.values["brightness"] = "18"
        self.rgb.pending.clear()
        await self.rgb._capture()
        self.rgb.pending.clear()
        self.assertEqual(await self.rgb._resume_once(), 46)
        self.rgb._write.assert_not_called()

    async def test_changed_scale_or_new_setting_rejects_stale_measurement(self):
        self.rgb.track_steam_brightness(True, 46)
        self.values["brightness"] = "18"
        self.rgb.pending.clear()
        await self.rgb._capture()
        self.values.update(brightness="0", max_brightness="255")
        self.rgb.pending.clear()
        self.assertEqual(await self.rgb._resume_once(), 46)
        self.assertTrue(self.rgb.replay_steam)
        self.values["max_brightness"] = "100"
        self.rgb.track_steam_brightness(True, 70)
        self.rgb.pending.clear()
        self.assertEqual(await self.rgb._resume_once(), 70)
        self.assertTrue(self.rgb.replay_steam)
        self.rgb._write.assert_not_called()

    async def test_delayed_capture_cannot_replace_pre_suspend_reading(self):
        self.rgb.track_steam_brightness(True, 46)
        self.values["brightness"] = "18"
        self.rgb.pending.clear()
        await self.rgb._capture()
        self.offset = 9
        self.values["brightness"] = "100"
        self.rgb.pending.clear()
        await self.rgb._capture()
        self.assertTrue(self.rgb.recovering)
        self.assertEqual(self.rgb.physical, (18, 100))

    async def test_persistent_failure_warns_once_and_stops(self):
        await self.start()
        self.driver.side_effect = FileNotFoundError()
        self.rgb.request_resume()
        await self.complete()
        self.assertEqual(self.driver.call_count, 4)
        self.rgb.logger.warning.assert_called_once()
        self.notify.assert_awaited_once_with("rgb_resume", 0, False)

    async def test_driver_transient_failures_are_bounded(self):
        await self.start()
        self.driver.side_effect = [OSError(n, "test") for n in
                                   (errno.ENODEV, errno.ENOENT, errno.ETIMEDOUT)] + [Path("hid-lenovo-go")]
        self.rgb.request_resume()
        await self.complete()
        self.rgb._write.assert_called_once()
        self.rgb.logger.warning.assert_not_called()

    async def test_slow_capture_discards_superseded_value(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()

        def slow_read():
            loop.call_soon_threadsafe(started.set)
            self.assertTrue(release.wait(2))
            return 18, 100

        self.rgb.track_steam_brightness(True, 46)
        self.rgb.pending.clear()
        with patch.object(self.rgb, "_brightness", slow_read):
            task = asyncio.create_task(self.rgb._capture())
            try:
                await asyncio.wait_for(started.wait(), 1)
                self.rgb.track_steam_brightness(True, 70)
            finally:
                release.set()
            await task
        self.assertIsNone(self.rgb.physical)
        self.assertTrue(self.rgb.pending.is_set())

    async def test_cancel_drains_hid_before_next_command(self):
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def slow_read():
            loop.call_soon_threadsafe(started.set)
            release.wait(2)

        task = asyncio.create_task(self.rgb.run_io(slow_read))
        try:
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            await asyncio.sleep(0)
            self.assertTrue(self.rgb.io_lock.locked())
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self.rgb.io_lock.locked())

    async def test_timeout_count_survives_wake_retry(self):
        await self.start()
        self.rgb.track_steam_brightness(True, 46)
        self.rgb.physical = (18, 100)
        del self.rgb._read
        with patch.object(Path, "read_text", side_effect=[
                TimeoutError(errno.ETIMEDOUT, "HID")] * 4 + ["true", "100", "0", "18"]):
            self.rgb.request_resume()
            await self.complete()
        self.rgb._write.assert_called_once_with("brightness", "18")
        self.notify.assert_awaited_once_with("rgb_resume", 46, False)
        logs = [call.args for call in self.rgb.logger.info.call_args_list if "timeout" in call.args[0]]
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0][1:], ("lecture", self.rgb.path / "enabled", 4))
        self.rgb.logger.warning.assert_not_called()

    def test_read_only_retries_the_timed_out_attribute(self):
        with patch.object(Path, "read_text", side_effect=[TimeoutError(errno.ETIMEDOUT, "HID"), "42\n"]) as read:
            self.assertEqual(JoystickRgb._read(self.rgb, "brightness"), "42")
            self.assertEqual(read.call_count, 2)

    def test_read_timeout_stops_with_attribute_name(self):
        with patch.object(Path, "read_text", side_effect=TimeoutError(errno.ETIMEDOUT, "HID")) as read:
            with self.assertRaises(TimeoutError) as error:
                JoystickRgb._read(self.rgb, "effect")
            self.assertTrue(error.exception.filename.endswith("effect"))
            self.assertEqual(read.call_count, 3)

    def test_write_timeout_checks_before_repeating(self):
        with patch.object(Path, "write_text", side_effect=TimeoutError(errno.ETIMEDOUT, "HID")) as write:
            JoystickRgb._write(self.rgb, "brightness", "0")
            write.assert_called_once()
            self.assertEqual(self.rgb.logger.info.call_args.args[1:], ("écriture", self.rgb.path / "brightness", 1))
        with patch.object(Path, "write_text", side_effect=[TimeoutError(errno.ETIMEDOUT, "HID"), 2]) as write:
            JoystickRgb._write(self.rgb, "brightness", "50")
            self.assertEqual(write.call_count, 2)

    async def test_existing_brightness_is_preserved(self):
        self.values["brightness"] = "51"
        self.rgb.pending.clear()
        self.assertEqual(await self.rgb._resume_once(), 51)
        self.rgb._write.assert_not_called()

    async def test_zero_or_disabled_before_sleep_is_preserved(self):
        for enabled, brightness in [(False, 90), (True, 0)]:
            self.rgb.track_steam_brightness(enabled, brightness)
            self.rgb.pending.clear()
            self.assertEqual(await self.rgb._resume_once(), 0)
        self.rgb._write.assert_not_called()

    async def test_disabled_hardware_is_never_reenabled(self):
        self.values["enabled"] = "false"
        self.rgb.pending.clear()
        self.assertEqual(await self.rgb._resume_once(), 0)
        self.rgb._write.assert_not_called()

    async def test_explicit_decky_zero_during_wake_is_preserved(self):
        self.rgb.request_resume()
        self.rgb.track_steam_brightness(True, 0, explicit=True)
        self.rgb.pending.clear()
        self.assertEqual(await self.rgb._resume_once(), 0)
        self.rgb._write.assert_not_called()

    async def test_new_nonzero_preference_during_wake_wins(self):
        self.rgb.request_resume()
        self.rgb.track_steam_brightness(True, 45)
        self.values["max_brightness"] = "255"
        self.rgb.pending.clear()
        self.assertEqual(await self.rgb._resume_once(), 45)
        self.rgb._write.assert_not_called()
        self.assertTrue(self.rgb.replay_steam)
