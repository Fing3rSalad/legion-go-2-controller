import asyncio
import importlib
import json
import logging
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch


class GameProfileTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings = Path(self.enterContext(tempfile.TemporaryDirectory()))
        decky = SimpleNamespace(DECKY_PLUGIN_SETTINGS_DIR=self.settings, logger=logging.getLogger(__name__))
        with patch.dict(sys.modules, {"decky": decky}):
            source = Path(__file__).resolve().parents[1] / "backend" / "main.py"
            spec = importlib.util.spec_from_file_location("test_profile_backend", source)
            backend = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(backend)
        self.backend = backend
        self.enterContext(patch.object(backend.cpu_profile, "read_cpu",
                                      return_value=({"boost": True, "smt": True, "cores": 16}, 16)))
        self.cpu_policy = {}
        self.plugin = p = backend.Plugin()
        (self.settings / "gyro-bias.json").touch()
        (self.settings / "gyro-selector.json").write_text(json.dumps({
            "mode": "native", "auto": False, "buttons": {"desktop": "F1"},
        }))
        self.controller = "deck-uhid"
        self.temporary = ""
        self.extension_ready = True
        self.game_override = False

        async def target():
            p.target = self.controller
            return True

        async def ogui(action, *args):
            if action == "clear_cpu_policy":
                return {}
            if action == "cpu_policy":
                self.cpu_policy = json.loads(args[0])
            if action in ("upgrade", "status", "cpu_policy", "install"):
                return {"state": "ready" if self.extension_ready else "waiting",
                        "preferred": "deck-uhid", "temporary": self.temporary}
            if action == "temporary":
                if self.game_override and args[0]:
                    return {"result": "game_override"}
                self.temporary = args[0]
                self.controller = self.temporary or "deck-uhid"
                return {"result": "saved"}
            self.fail(f"Unexpected OGUI action {action}")

        p._refresh_target = target
        p._ogui_call = AsyncMock(side_effect=ogui)
        p._supervise = AsyncMock()
        p._watch_fan = AsyncMock()
        p._start = AsyncMock()
        p._apply_gyro_filter = Mock()
        with patch.object(backend.os, "geteuid", return_value=0, create=True):
            await p._main()
        self.addAsyncCleanup(self.stop_background_task)
        self.addCleanup(lambda: p.diagnostic_logger.removeHandler(p.diagnostic_messages))

    async def stop_background_task(self):
        self.plugin.rgb_watch.cancel()
        await asyncio.gather(self.plugin.rgb_watch, return_exceptions=True)

    async def test_cpu_override_leaves_unconfigured_games_on_global_settings(self):
        plugin = self.plugin
        await plugin.set_active_game(744, "Game")
        await plugin.set_game_profile_enabled(744, True)
        self.assertNotIn("cpu", plugin.profiles["744"])
        self.assertTrue((await plugin.set_cpu_boost_disabled("744", True))["cpuProfile"]["disabled"])
        await plugin.update_game_profile(744, "desktop", "F2")
        self.assertEqual(plugin.profiles["744"]["cpu"], {"boost": False})
        self.assertEqual(self.cpu_policy["games"], {"744": False})
        self.assertIsNone(self.cpu_policy["global"])
        await plugin.set_active_game(800, "Unconfigured")
        self.assertFalse(plugin._result()["cpuProfile"]["disabled"])
        await plugin.set_active_game(744, "Game")
        await plugin.set_game_profile_enabled(744, False)
        self.assertEqual(self.cpu_policy["games"], {})

    async def test_global_boost_preference_resumes_after_game_override(self):
        plugin = self.plugin
        self.assertFalse(plugin._result()["cpuProfile"]["disabled"])
        self.assertTrue((await plugin.set_cpu_boost_disabled(None, True))["cpuProfile"]["disabled"])
        self.assertIs(self.cpu_policy["global"], False)
        await plugin.set_active_game(744, "Game")
        await plugin.set_game_profile_enabled(744, True)
        self.assertEqual(plugin._result()["cpuProfile"]["scope"], "744")
        self.assertTrue((await plugin.set_cpu_boost_disabled(None, False))["cpuProfile"]["disabled"])
        self.assertFalse((await plugin.set_cpu_boost_disabled("744", False))["cpuProfile"]["disabled"])
        self.assertEqual(self.cpu_policy["games"], {"744": True})
        self.assertTrue(json.loads(plugin.pref.read_text())["disableCpuBoost"])
        await plugin.set_active_game(None, "", ambiguous=True)
        self.assertEqual(self.cpu_policy["games"], {})
        await plugin.set_active_game(None, "")
        self.assertTrue(plugin._result()["cpuProfile"]["disabled"])
        self.assertEqual(self.cpu_policy["games"], {"744": True})
        await plugin.set_cpu_boost_disabled(None, False)
        self.assertIsNone(self.cpu_policy["global"])

    async def test_cpu_confirmation_refreshes_ogui_without_showing_an_error_while_pending(self):
        plugin = self.plugin
        ready = {"state": "ready", "preferred": "deck-uhid"}
        plugin._cache_ogui({**ready, "cpu": {"pending": True, "error": True}})
        self.assertFalse(plugin._result()["cpuProfile"]["error"])
        self.assertLess(plugin.ogui_check_after, float("inf"))
        plugin._cache_ogui({**ready, "cpu": {"pending": False, "error": True}})
        self.assertTrue(plugin._result()["cpuProfile"]["error"])
        self.assertLess(plugin.ogui_check_after, float("inf"))
        plugin._cache_ogui({**ready, "cpu": {"pending": False, "error": False}})
        self.assertFalse(plugin._result()["cpuProfile"]["error"])
        self.assertEqual(plugin.ogui_check_after, float("inf"))

    async def test_cpu_module_withdraws_global_and_game_policy_and_preserves_preferences(self):
        plugin = self.plugin
        await plugin.set_cpu_boost_disabled(None, True)
        await plugin.set_active_game(744, "Game")
        await plugin.set_game_profile_enabled(744, True)
        await plugin.set_cpu_boost_disabled("744", False)
        self.assertEqual(self.cpu_policy["games"], {"744": True})

        status = await plugin.set_module("cpu", False)
        self.assertFalse(status["modules"]["cpu"])
        self.assertIsNone(self.cpu_policy["global"])
        self.assertEqual(self.cpu_policy["games"], {})
        self.assertIsNone(status["cpuProfile"]["scope"])
        await plugin.set_cpu_boost_disabled(None, False)
        await plugin.set_cpu_boost_disabled("744", True)
        saved = json.loads(plugin.pref.read_text())
        self.assertTrue(saved["disableCpuBoost"])
        self.assertEqual(saved["profiles"]["744"]["cpu"], {"boost": True})
        plugin._ogui_call.reset_mock()
        await plugin.set_active_game(None, "")
        self.assertNotIn("cpu_policy", [call.args[0] for call in plugin._ogui_call.await_args_list])

        await plugin.set_module("cpu", True)
        self.assertIs(self.cpu_policy["global"], False)
        self.assertEqual(self.cpu_policy["games"], {"744": True})

    async def test_cpu_module_can_install_ogui_without_the_controller_module(self):
        plugin = self.plugin
        await plugin.set_module("controller", False)
        await plugin.install_ogui_extension()
        plugin._ogui_call.assert_awaited_with("install")
        await plugin.set_module("cpu", False)
        calls = plugin._ogui_call.await_count
        await plugin.install_ogui_extension()
        self.assertEqual(plugin._ogui_call.await_count, calls)

    async def test_diagnostic_reports_live_target_and_individual_sensor_states(self):
        plugin = self.plugin
        plugin.target = "xbox-elite"
        plugin._read_target = Mock(return_value=("ds5-edge", "DualSense Edge"))
        plugin.relay_module = SimpleNamespace(read_controller_batteries=lambda _: {"right": 99})
        plugin.fan.diagnostic_control = Mock(return_value="plugin (1800 RPM target)")
        plugin.steam_filter = self.backend.steam_controller_filter.SteamFilter(self.settings)
        config = plugin.steam_filter.config
        config.parent.mkdir(parents=True)
        config.write_bytes(b'\t"controller_blacklist"\t"17ef/61eb,other-entry"\n')
        with patch.object(self.backend.handle_gyro, "handle_switches", return_value={"left": "l", "right": "r"}), \
                patch.object(self.backend.handle_gyro, "read_switch", side_effect=[True, OSError("offline")]):
            report = await asyncio.to_thread(plugin._collect_diagnostic)
        self.assertIn("DualSense Edge (ds5-edge)", report)
        self.assertIn("left enabled, right unavailable", report)
        self.assertIn("17ef/61eb present, 17ef/61ed absent", report)
        self.assertIn("plugin (1800 RPM target)", report)
        self.assertNotIn("other-entry", report)
        self.assertNotIn(str(self.settings), report)

    async def test_export_collects_a_fresh_report_and_saves_as_session_user(self):
        plugin = self.plugin
        plugin._collect_diagnostic = Mock(return_value="New report\n")
        with patch.object(self.backend.decky, "DECKY_USER_HOME", self.settings, create=True), \
                patch.object(self.backend.ogui_bridge, "run_in_session",
                             AsyncMock(return_value=(0, b"report.txt\n", b""))) as run:
            self.assertEqual(await plugin.save_diagnostic(), "report.txt")
        plugin._collect_diagnostic.assert_called_once_with()
        self.assertEqual(run.await_args.kwargs["input_data"], b"New report\n")

    async def test_keyboard_requests_do_not_block_the_reader_or_queue(self):
        p = self.plugin
        started = asyncio.Event()

        async def open_keyboard(action):
            self.assertEqual(action, "open_steam_keyboard")
            started.set()
            await asyncio.Future()

        p._ogui_call = AsyncMock(side_effect=open_keyboard)
        p.proc = proc = Mock(returncode=None)
        proc.stdout.readline = AsyncMock(side_effect=[
            b"OPEN STEAM KEYBOARD\n", b"OPEN STEAM KEYBOARD\n", b"BUTTONS ACTIVE\n", b"",
        ])
        proc.wait = AsyncMock()
        await p._read(proc)
        self.assertEqual(proc.stdout.readline.await_count, 4)
        await asyncio.wait_for(started.wait(), timeout=1)
        p._ogui_call.assert_awaited_once_with("open_steam_keyboard")
        p._terminate_relay()
        await asyncio.gather(p.keyboard_request, return_exceptions=True)
        self.assertTrue(p.keyboard_request.cancelled())
        proc.stdout.readline = AsyncMock(side_effect=[b"OPEN STEAM KEYBOARD\n", b""])
        await p._read(proc)
        self.assertTrue(p.keyboard_request.cancelled())

    async def test_saving_a_button_failure_keeps_previous_global_mapping(self):
        p = self.plugin
        p._stop = AsyncMock()
        p._save = Mock(side_effect=OSError("settings unavailable"))
        status = await p.set_button("m1", "MouseLeft")
        self.assertEqual(status["buttons"], {"desktop": "F1"})
        self.assertEqual(p.global_buttons, {"desktop": "F1"})
        self.assertEqual(status["buttonMessage"], "buttonsFailed")
        p._start.assert_awaited_once()

    async def test_vibration_settings_follow_the_active_game_without_restarting_buttons(self):
        p = self.plugin
        p.vibration.apply_profile = Mock(return_value=True)
        await p.set_active_game("123", "Roboquest")
        await p.set_game_profile_enabled("123", True)
        p._start.reset_mock()
        await p.update_game_profile("123", "vibrationIntensity", "low")
        status = await p.update_game_profile("123", "vibrationTouchpad", False)
        self.assertEqual(status["gameProfile"]["vibration"], {"intensity": "low", "touchpad": False})
        status = await p.update_game_profile("123", "vibrationIntensity", "global")
        self.assertEqual(status["gameProfile"]["vibration"], {"touchpad": False})
        p._start.assert_not_awaited()
        await p.set_active_game(None, "")
        self.assertEqual([call.args[0] for call in p.vibration.apply_profile.call_args_list], [
            {"intensity": "low"}, {"intensity": "low", "touchpad": False}, {"touchpad": False}, {},
        ])

    async def test_global_vibration_is_saved_separately_and_applied_immediately(self):
        p = self.plugin
        p.vibration.apply_profile = Mock(return_value=True)
        p.vibration.status = Mock(return_value={"intensity": "medium", "touchpad": True, "canTest": True})
        self.assertTrue((await p.set_vibration_setting("touchpad", "true"))["failed"])
        status = await p.set_vibration_setting("touchpad", True)
        self.assertFalse(status["failed"])
        self.assertEqual(json.loads(p.pref.read_text())["vibration"], {"touchpad": True})
        p.vibration.apply_profile.assert_called_once_with({}, global_settings={"touchpad": True})
        await p.set_active_game("123", "Roboquest")
        await p.set_game_profile_enabled("123", True)
        await p.update_game_profile("123", "vibrationTouchpad", False)
        self.assertEqual(json.loads(p.pref.read_text())["vibration"], {"touchpad": True})

    async def test_vibration_profile_is_reapplied_to_a_reconnected_device(self):
        p = self.plugin
        p.profiles["123"] = {"mode": "native", "controller": "", "buttons": {},
                             "vibration": {"intensity": "low"}}
        p.vibration.device = Mock(return_value=Path("first-device"))
        p.vibration.apply_profile = Mock(return_value=True)
        await p.set_active_game("123", "Roboquest")
        p.vibration.apply_profile.reset_mock()
        await p._sync_vibration()
        p.vibration.apply_profile.assert_not_called()
        previous_revision = p.vibration_revision
        p.vibration.device.return_value = Path("replacement-device")
        await p._sync_vibration()
        p.vibration.apply_profile.assert_called_once_with({"intensity": "low"}, global_settings={})
        self.assertGreater(p.vibration_revision, previous_revision)

    async def test_shortcut_profile_uses_temporary_controller_and_restores_global(self):
        p = self.plugin
        p.profiles["4000000001"] = {
            "controller": "ds5-edge", "mode": "right", "buttons": {"page": "Insert"},
        }
        status = await p.set_active_game(4_000_000_001, "Shortcut")
        self.assertTrue(status["profileEnabled"])
        self.assertEqual((status["target"], status["mode"], status["buttons"]),
                         ("ds5-edge", "right", {"page": "Insert"}))
        p._apply_gyro_filter.assert_called_with("right")
        p._start.assert_awaited_with()
        await p.set_active_game(123, "Other game")
        self.assertEqual((p.target, p.mode, p.buttons), ("deck-uhid", "native", {"desktop": "F1"}))
        self.assertFalse(self.temporary)
        p._apply_gyro_filter.assert_called_with("native")
        await p.set_active_game(4_000_000_001, "Shortcut")
        await p.set_game_profile_enabled("4000000001", False)
        self.assertEqual((p.target, p.mode, p.buttons), ("deck-uhid", "native", {"desktop": "F1"}))
        self.assertFalse(p.profiles["4000000001"]["enabled"])

    async def test_game_controls_save_immediately_and_toggle_restores_global(self):
        p = self.plugin
        status = await p.set_active_game(123, "Game")
        self.assertFalse(status["profileEnabled"])
        status = await p.set_game_profile_enabled("123", True)
        self.assertTrue(status["profileEnabled"])
        self.assertEqual(status["gameProfile"]["buttons"], {"desktop": "F1"})
        status = await p.update_game_profile("123", "controller", "ds5-edge")
        self.assertEqual(status["target"], "ds5-edge")
        await p.update_game_profile("123", "mode", "right")
        status = await p.update_game_profile("123", "page", "Insert")
        self.assertEqual(status["gameProfile"], {
            "controller": "ds5-edge", "mode": "right", "buttons": {"desktop": "F1", "page": "Insert"}, "dsu": False,
        })
        stored = json.loads(p.pref.read_text())
        self.assertEqual((stored["mode"], stored["buttons"]), ("native", {"desktop": "F1"}))
        self.assertEqual(stored["profiles"]["123"], status["gameProfile"])
        status = await p.update_game_profile("123", "mode", "left")
        self.assertEqual(status["mode"], "left")
        self.assertEqual(status["gameProfile"]["mode"], "left")
        await p.set_active_game(None, "")
        status = await p.set_active_game(123, "Game")
        self.assertEqual(status["mode"], "left")
        status = await p.set_game_profile_enabled("123", False)
        self.assertFalse(status["profileEnabled"])
        self.assertEqual((status["target"], status["mode"], status["buttons"]),
                         ("deck-uhid", "native", {"desktop": "F1"}))
        await p.set_mode("right")
        self.assertEqual(p.global_mode, "right")
        self.assertEqual(p.profiles["123"]["mode"], "left")
        await p.set_active_game(None, "")
        status = await p.set_active_game(123, "Game")
        self.assertFalse(status["profileEnabled"])
        status = await p.set_game_profile_enabled("123", True)
        self.assertEqual((status["target"], status["mode"]), ("ds5-edge", "left"))

    async def test_left_pauses_dsu_without_changing_the_profile_preference(self):
        p = self.plugin
        p.dsu_supported = True
        p.dsu.marker.touch()
        p.dsu.sync = Mock()
        await p.set_active_game("123", "Roboquest")
        await p.set_game_profile_enabled("123", True)
        await p.set_gyro_dsu("123", True)
        status = await p.update_game_profile("123", "mode", "left")
        self.assertTrue(status["gyroDsu"]["blocked"])
        self.assertFalse(status["gyroDsu"]["enabled"])
        self.assertTrue(status["gameProfile"]["dsu"])
        p.dsu.sync.assert_called_with(False, force=False)
        status = await p.update_game_profile("123", "mode", "native")
        self.assertFalse(status["gyroDsu"]["blocked"])
        self.assertTrue(status["gyroDsu"]["enabled"])
        p.dsu.sync.assert_called_with(True, force=False)

    async def test_modules_restore_global_settings_and_keep_game_profile(self):
        p = self.plugin
        p.dsu_supported = True
        p.dsu.marker.touch()
        p.dsu.sync = Mock()
        await p.set_active_game("123", "Roboquest")
        await p.set_game_profile_enabled("123", True)
        await p.update_game_profile("123", "controller", "ds5-edge")
        await p.update_game_profile("123", "mode", "right")
        await p.set_gyro_dsu("123", True)
        status = await p.set_module("profiles", False)
        self.assertIsNone(status["gameId"])
        self.assertFalse(status["profileEnabled"])
        self.assertEqual(status["target"], "deck-uhid")
        self.assertFalse(status["gyroDsu"]["enabled"])
        self.assertEqual(p.profiles["123"]["mode"], "right")
        self.assertTrue(p.profiles["123"]["dsu"])
        await p.set_active_game("123", "Roboquest")
        self.assertIsNone(p.game_id)
        self.assertTrue((await p.set_gyro_dsu(None, True))["gyroDsu"]["enabled"])
        await p.set_gyro_dsu(None, False)
        await p.set_module("profiles", True)
        status = await p.set_active_game("123", "Roboquest")
        self.assertEqual((status["target"], status["mode"]), ("ds5-edge", "right"))
        await p.set_module("gyro", False)
        self.assertEqual(p.mode, "native")
        self.assertTrue(p.dsu_enabled)
        await p.set_module("dsu", False)
        self.assertFalse(p.dsu_enabled)
        self.assertTrue(p.profiles["123"]["dsu"])
        self.assertFalse(json.loads(p.pref.read_text())["modules"]["gyro"])
        await p.set_module("gyro", True)
        self.assertEqual(p.mode, "right")

    async def test_disabling_controller_and_buttons_preserves_saved_profile(self):
        p = self.plugin
        await p.set_active_game("123", "Roboquest")
        await p.set_game_profile_enabled("123", True)
        await p.update_game_profile("123", "controller", "ds5-edge")
        await p.update_game_profile("123", "page", "Insert")
        self.assertEqual((p.target, p.buttons["page"]), ("ds5-edge", "Insert"))
        await p.set_module("controller", False)
        self.assertEqual(p.target, "deck-uhid")
        p._stop = AsyncMock(side_effect=lambda: setattr(p, "proc", None))
        p.proc = Mock()
        await p.set_module("buttons", False)
        p._stop.assert_awaited_once()
        self.assertEqual(p.buttons, {})
        self.assertEqual(p.profiles["123"]["buttons"]["page"], "Insert")
        await p.set_module("buttons", True)
        self.assertEqual(p.buttons["page"], "Insert")

    def test_legacy_both_is_loaded_as_native(self):
        self.assertEqual(self.backend.game_profiles.gyro_mode("both"), "native")
        profiles = self.backend.game_profiles.load(
            {"123": {"mode": "both", "controller": "deck-uhid", "buttons": {}, "dsu": True}},
            self.backend.button_keys)
        self.assertEqual(profiles["123"]["mode"], "native")
        self.assertTrue(profiles["123"]["dsu"])

    async def test_legacy_startup_flag_does_not_disable_saved_gyro_mode(self):
        p = self.plugin
        await self.stop_background_task()
        p.pref.write_text(json.dumps({"mode": "right", "auto": False}))
        p._apply_gyro_filter.reset_mock()
        with patch("os.geteuid", return_value=0, create=True):
            await p._main()
        p._apply_gyro_filter.assert_called_once_with("right")

    async def test_preserves_an_explicit_open_gamepad_ui_override(self):
        p = self.plugin
        self.game_override = True
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        status = await p.set_active_game(123, "Game")
        self.assertEqual(status["target"], "deck-uhid")
        self.assertEqual(status["mode"], "right")
        self.assertEqual(status["profileMessage"], "controllerGameOverride")
        calls = p._ogui_call.await_count
        await p._sync_game_profile()
        self.assertEqual(p._ogui_call.await_count, calls)

    async def test_edit_for_an_app_that_has_closed_is_ignored(self):
        p = self.plugin
        await p.set_active_game(123, "First game")
        await p.set_active_game(456, "Second game")
        await p.set_game_profile_enabled("123", True)
        await p.update_game_profile("123", "mode", "right")
        self.assertFalse(p.profiles)

    async def test_multiple_games_restore_global_and_block_edits_until_unambiguous(self):
        p = self.plugin
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        await p.set_active_game(123, "First game")
        status = await p.set_active_game(None, "", True)
        self.assertTrue(status["gameAmbiguous"])
        self.assertIsNone(status["gameId"])
        self.assertEqual((status["target"], status["mode"]), ("deck-uhid", "native"))
        await p.update_game_profile("123", "mode", "left")
        await p.set_mode("left")
        self.assertEqual(p.global_mode, "native")
        self.assertEqual(p.profiles["123"]["mode"], "right")
        status = await p.set_active_game(123, "First game")
        self.assertFalse(status["gameAmbiguous"])
        self.assertEqual((status["target"], status["mode"]), ("ds5-edge", "right"))

    async def test_enabling_the_current_target_keeps_the_button_worker(self):
        p = self.plugin
        p.proc = Mock()
        p._stop = AsyncMock()
        await p.set_active_game(123, "Game")
        status = await p.set_game_profile_enabled(123, True)
        self.assertEqual(status["target"], "deck-uhid")
        p._stop.assert_not_awaited()

    async def test_close_clears_profile_and_does_not_fight_external_target_changes(self):
        p = self.plugin
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        await p.set_active_game(123, "Game")
        p.target = "deck-uhid"
        p.controller_retry_at = 0
        calls = p._ogui_call.await_count
        await p._sync_game_profile()
        self.assertEqual(p._ogui_call.await_count, calls)
        self.assertEqual(p.profile_message, "controllerSavedUnverified")
        status = await p.set_active_game(None, "")
        self.assertIsNone(status["gameId"])
        self.assertIsNone(status["gameProfile"])
        self.assertEqual((status["target"], status["mode"]), ("deck-uhid", "native"))
        self.assertFalse(self.temporary)

    async def test_restart_message_clears_when_extension_is_ready(self):
        p = self.plugin
        p._check_ogui_after_session_change()
        p.ogui_message = "restartRequested"
        p._cache_ogui({"state": "waiting", "preferred": ""})
        self.assertEqual(p.ogui_message, "restartRequested")
        p._cache_ogui({"state": "ready", "preferred": "deck-uhid"})
        self.assertEqual(p.ogui_message, "")

    async def test_filter_restart_waits_for_a_successful_cleanup_schedule(self):
        p = self.plugin
        p._filter_status = Mock(return_value="pending")
        p._ogui_call = AsyncMock(return_value={"requested": True})
        with patch.object(self.backend.decky, "DECKY_USER_HOME", self.settings, create=True), \
                patch.object(self.backend.ogui_bridge, "schedule_steam_filter",
                             side_effect=[OSError("could not launch worker"), None]) as schedule:
            status = await p.restart_steam()
            self.assertTrue(status["steamFilterScheduleFailed"])
            p._ogui_call.assert_not_awaited()
            status = await p.restart_steam()
        self.assertFalse(status["steamFilterScheduleFailed"])
        self.assertEqual(schedule.call_count, 2)
        p._ogui_call.assert_awaited_once_with("restart_steam", "controller_filter")

    async def test_rgb_toggle_preserves_the_original_device_state(self):
        p = self.plugin
        original = p.rgb
        original.baseline = self.backend.joystick_rgb.Reading(
            {"enabled": "true", "brightness": "60"}, 100, (255, 255, 255), "1")
        original.last_applied = self.backend.joystick_rgb.Reading(
            {"enabled": "true", "brightness": "30"}, 100, (255, 255, 255), "1")
        await p.set_module("rgb", False)
        with patch.object(original, "_snapshot", return_value=original.last_applied), \
                patch.object(original, "_apply") as apply:
            await p.set_module("rgb", True)
            self.assertIs(p.rgb, original)
            p.rgb.restore()
            apply.assert_called_once_with({"enabled": "true", "brightness": "30"},
                                          {"enabled": "true", "brightness": "60"})

    async def test_dsu_install_opt_in_is_saved_in_active_profile_and_stops_on_exit(self):
        p = self.plugin
        p.dsu_supported = True
        p.dsu.binary = self.settings / "server"
        p.dsu.binary.touch()

        def sync(enabled, **kwargs):
            p.dsu.process = Mock(poll=Mock(return_value=None)) if enabled else None

        p.dsu.sync = Mock(side_effect=sync)
        p.dsu._read_right_status = Mock()
        p.profiles["123"] = {"mode": "left", "controller": "", "buttons": {}}
        self.controller = "xbox-elite"
        await p._refresh_target()
        await p.set_active_game("123", "Test")
        status = await p.set_gyro_dsu("123", True)
        self.assertFalse(status["gyroDsu"]["installed"])
        p.dsu.sync.assert_not_called()
        status = await p.set_gyro_dsu("123", True, True)
        self.assertTrue(status["gyroDsu"]["running"])
        p._apply_gyro_filter.assert_called_with("native")
        stored = json.loads(p.pref.read_text())
        self.assertFalse(stored["dsu"])
        self.assertTrue(stored["profiles"]["123"]["dsu"])
        status = await p.set_active_game(None, "")
        self.assertFalse(status["gyroDsu"]["running"])
        p._apply_gyro_filter.assert_called_with("native")
        p.dsu.sync.assert_called_with(False, force=False)

    async def test_dsu_profile_explicit_off_and_stale_scope_do_not_write_global(self):
        p = self.plugin
        p.dsu_supported = True
        p.dsu.marker.touch()
        p.dsu.sync = Mock()
        await p.set_gyro_dsu(None, True)
        await p.set_active_game("123", "Test")
        await p.set_game_profile_enabled("123", True)
        status = await p.set_gyro_dsu("123", False)
        self.assertFalse(status["gyroDsu"]["enabled"])
        self.assertTrue(p.global_dsu)
        await p.set_active_game(None, "")
        status = await p.set_gyro_dsu("123", False)
        self.assertTrue(status["gyroDsu"]["enabled"])
        self.assertFalse(p.profiles["123"]["dsu"])

    async def test_unload_schedules_restoration_before_waiting_for_hardware(self):
        p = self.plugin
        order = []
        p._stop = AsyncMock()
        with patch.object(self.backend.handle_gyro.HandleGyro, "schedule_restore",
                          side_effect=lambda: order.append("gyro")), \
                patch.object(self.backend.ogui_bridge, "schedule_removal",
                             side_effect=lambda *_: order.append("ogui")), \
                patch.object(self.backend.decky, "DECKY_USER_HOME", self.settings, create=True), \
                patch.object(p.fan, "close", side_effect=lambda: order.append("fan")):
            await p._unload()
        self.assertCountEqual(order[:2], ["gyro", "ogui"])
        self.assertEqual(order[2:], ["fan"])

    async def test_waiting_restart_is_checked_at_deadline_then_message_expires(self):
        p = self.plugin
        import time
        p.ogui_message = "restartRequested"
        p.ogui_load_until = time.monotonic() + 1
        status = {"state": "waiting", "preferred": ""}
        p._cache_ogui(status)
        self.assertEqual(p.ogui_check_after, p.ogui_load_until)
        p.ogui_load_until = time.monotonic() - 1
        p._cache_ogui(status)
        self.assertEqual(p.ogui_message, "")
