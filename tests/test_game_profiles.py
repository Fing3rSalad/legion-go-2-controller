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


@unittest.skipUnless(sys.platform == "linux", "Linux inotify")
class SteamExitTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_new_complete_matching_removal_ends_the_session(self):
        import os
        from backend.game_profiles import wait_for_exit
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gameprocess_log.txt"
            path.write_bytes(b"[old] Remove -2 from running list\n")
            task = asyncio.create_task(wait_for_exit(path, 4294967294, os.getuid()))
            await asyncio.sleep(0)
            with path.open("ab", buffering=0) as stream:
                stream.write(b"[now] Remove 42 from running list\n[now] Remove -2 from run")
                await asyncio.sleep(.03)
                self.assertFalse(task.done())
                stream.write(b"ning list\r\n")
                await asyncio.wait_for(task, 1)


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
        self.enterContext(patch.object(backend.targets, "os_id", return_value="bazzite"))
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
        self.enterContext(patch.object(backend.system_events, "watch", new_callable=AsyncMock))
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

    async def use_direct(self):
        p = self.plugin
        self.enterContext(patch.object(self.backend.targets, "direct_enabled", return_value=True))
        p._ogui_call.reset_mock()
        await p._upgrade_ogui()
        self.assertEqual(p.ogui["state"], "direct")

        def select(target):
            previous, self.controller = self.controller, target
            return previous

        p.direct.select = Mock(side_effect=select)
        p.direct.restore = Mock()
        return p

    async def test_direct_game_restores_saved_global_and_recovers_recreated_device(self):
        p = await self.use_direct()
        await p.set_controller("ds5-edge")
        self.assertEqual(json.loads(p.pref.read_text())["directController"], "ds5-edge")
        for game, mode in [(123, "left"), (3801199253, "right")]:
            p.profiles[str(game)] = {"controller": "xbox-elite", "mode": mode, "buttons": {}}
            await p.set_active_game(game, "Game")
            self.assertEqual((self.controller, p.mode), ("xbox-elite", mode))
            await p.update_game_profile(game, "controller", "deck-uhid")
            self.assertEqual(self.controller, "deck-uhid")
            self.assertEqual(json.loads(p.pref.read_text())["directController"], "ds5-edge")
            await p.set_active_game(456, "No profile")
            self.assertEqual((self.controller, p.mode), ("ds5-edge", "native"))
            self.controller = p.target = "xbox-elite"
            await p._sync_game_profile()
            self.assertEqual(self.controller, "ds5-edge")
            await p.set_active_game(None, "")
        p._ogui_call.assert_not_called()
        with patch.object(self.backend.cpu_profile, "BOOST", self.settings / "missing"):
            self.assertFalse(p._result()["cpuProfile"]["available"])

    async def test_direct_boost_profile_global_restore_and_reload(self):
        p = await self.use_direct()
        cpu = self.backend.cpu_profile
        boost = self.settings / "boost"
        boot = self.settings / "boot"
        boot.write_text("boot1")
        boost.write_text("1")
        self.enterContext(patch.object(cpu, "BOOST", boost))
        self.enterContext(patch.object(cpu, "BOOT_ID", boot))
        self.assertTrue(p._result()["cpuProfile"]["available"])
        await p.set_cpu_boost_disabled(None, True)
        self.assertEqual(boost.read_text(), "0")
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "native", "buttons": {}, "cpu": {"boost": True}}
        await p.set_active_game(123, "Game")
        self.assertEqual(boost.read_text(), "1")
        await p.set_active_game(None, "")
        self.assertEqual(boost.read_text(), "0")
        boost.write_text("1")
        await p._sync_cpu()
        self.assertEqual(boost.read_text(), "0")
        p.direct_boost = cpu.DirectBoost(self.settings)
        await p.set_module("cpu", False)
        self.assertEqual(boost.read_text(), "1")
        self.assertFalse(p.direct_boost.journal.exists())
        await p.set_module("cpu", True)
        self.assertEqual(boost.read_text(), "0")
        boot.write_text("boot2")
        await p.set_module("cpu", False)
        self.assertEqual(boost.read_text(), "0")
        p._ogui_call.assert_not_called()

    async def test_portal_change_leaves_session_intact(self):
        p = await self.use_direct()
        p.portal = False
        p.direct.session_disabled = True
        boot = self.settings / "boot"
        boot.write_text("boot1")
        self.enterContext(patch.object(self.backend.cpu_profile, "BOOT_ID", boot))
        self.enterContext(patch.object(self.backend.targets, "portal_enabled", side_effect=[False, True, True, False, None]))
        call = self.enterContext(patch.object(self.backend.ogui_bridge, "run_in_session", return_value=(0, "", "")))
        for enabled in (True, False):
            status = await p.set_ogui_enabled(enabled)
            self.assertEqual(status["oguiEnabled"], enabled)
            self.assertEqual(status["oguiReboot"], enabled)
            self.assertEqual(status["ogui"]["state"], "direct")
            self.assertEqual(call.await_args.args[-1], "enable" if enabled else "disable")
        with self.assertRaises(RuntimeError):
            await p.set_ogui_enabled(True)
        self.assertEqual(call.await_count, 2)

    async def test_direct_first_game_without_preference_restores_live_target(self):
        p = await self.use_direct()
        p.overlay_supported = True
        p.target_name = "Steam Deck"
        await p.set_active_game(123, "Game")
        await p.set_game_profile_enabled(123, True)
        self.assertEqual(p._active_profile()["controller"], "deck-uhid")
        await p.update_game_profile(123, "controller", "ds5-edge")
        self.assertTrue(p._overlay_available())
        await p.set_active_game(None, "")
        self.assertEqual(self.controller, "deck-uhid")
        self.assertEqual(p.direct_preferred, "")
        p._ogui_call.assert_not_called()

    async def test_direct_late_global_confirmation_rechecks_layout_before_clearing_error(self):
        p = await self.use_direct()
        await p.set_controller("ds5-edge")
        self.controller = p.target = "xbox-elite"
        select = p.direct.select.side_effect
        p.direct.select.side_effect = RuntimeError("incomplete layout")
        await p._sync_game_profile()
        self.assertEqual(p.profile_message, "directControllerFailed")
        self.controller = p.target = "ds5-edge"
        p.controller_retry_at = 0
        await p._sync_game_profile()
        self.assertEqual(p.profile_message, "directControllerFailed")
        p.direct.select.side_effect = select
        p.controller_retry_at = 0
        await p._sync_game_profile()
        self.assertEqual(p._result()["profileMessage"], "")
        self.assertEqual(p.direct_preferred, "ds5-edge")
        p._ogui_call.assert_not_called()

    async def test_direct_failed_change_does_not_save_or_call_extension(self):
        p = await self.use_direct()
        p.direct.select.side_effect = RuntimeError("FPS")
        result = await p.set_controller("ds5-edge")
        self.assertEqual(result["oguiMessage"], "directControllerFailed")
        self.assertFalse(p.direct_preferred)
        p._ogui_call.assert_not_called()

    async def test_direct_persistence_failure_rolls_back(self):
        p = await self.use_direct()
        p._save = Mock(side_effect=OSError("disk full"))
        await p.set_controller("xbox-elite")
        self.assertEqual((self.controller, p.direct_preferred), ("deck-uhid", ""))

    async def test_direct_disable_restores_original(self):
        p = await self.use_direct()
        await p.set_controller("ds5-edge")
        p.direct.original = ["deck-uhid", "keyboard", "mouse"]
        await p.set_module("controller", False)
        p.direct.restore.assert_called_once()

    async def test_direct_resume_reapplies_game_and_preserves_gyro_and_buttons(self):
        p = await self.use_direct()
        await p.set_controller("deck-uhid")
        for mode in ("native", "left", "right"):
            p.profiles["123"] = {"controller": "ds5-edge", "mode": mode, "buttons": {"page": "Insert"}}
            await p.set_active_game(123, "Game")
            self.controller = "xbox-elite"
            with patch.object(asyncio, "sleep", new_callable=AsyncMock):
                await p._recover_controller()
            self.assertEqual((self.controller, p.mode, p.buttons), ("ds5-edge", mode, {"page": "Insert"}))
            await p.set_active_game(None, "")
            self.assertEqual((self.controller, p.buttons), ("deck-uhid", {"desktop": "F1"}))
        p._ogui_call.assert_not_called()

    async def test_waiting_ogui_never_falls_back_to_direct_control(self):
        p = self.plugin
        self.extension_ready = False
        p.direct.select = Mock()
        await p._refresh_ogui()
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "native", "buttons": {}}
        await p.set_active_game(123, "Game")
        self.assertEqual(p.ogui["state"], "waiting")
        p.direct.select.assert_not_called()

    async def prepare_overlay(self):
        p = self.plugin
        p.overlay._spawn = AsyncMock()
        p.overlay_supported = True
        await p.set_active_game(4294967294, "Shortcut")
        await p.set_game_profile_enabled(4294967294, True)
        p.target_name = "DualSense Edge"
        await p.update_game_profile(4294967294, "controller", "ds5-edge")
        self.assertTrue(p._result()["overlayAvailable"])
        self.assertFalse(p._active_profile().get("overlayGuard", False))
        p.overlay._spawn.assert_not_called()
        return p

    async def test_resume_keeps_existing_guard_only_for_matching_target(self):
        p = await self.prepare_overlay()
        await p.update_game_profile(p.game_id, "overlayGuard", True)
        worker = p.overlay.process = Mock(pid=42)
        p.overlay.state, p.overlay.live_target = "active", "ds5-edge"
        p.overlay.suspend(p.target)
        p.overlay.resume()
        p.ogui["state"] = "waiting"
        await p._sync_overlay()
        self.assertTrue(p.overlay.waiting)
        self.assertIs(p.overlay.process, worker)
        self.assertFalse(p._overlay_available())
        p.overlay.sleep_scope = None  # The worker already restored GamepadOnly.
        p.ogui["state"] = "unavailable"
        await p._sync_overlay()
        worker.stdin.close.assert_not_called()
        p.ogui["state"] = "ready"
        await p._sync_overlay()
        p.overlay._spawn.assert_awaited_once()
        self.assertTrue(p._overlay_available())
        p.target = "deck-uhid"
        worker.wait = AsyncMock()
        p.overlay.reader = asyncio.create_task(asyncio.sleep(0))
        await p._sync_overlay()
        worker.stdin.close.assert_called_once()
        self.assertIsNone(p.overlay.game)
        self.assertIsNone(p.overlay.retained)

    async def test_overlay_scope_and_persistence(self):
        p = await self.prepare_overlay()
        await p.update_game_profile(p.game_id, "overlayGuard", True)
        self.assertEqual(p.overlay.game, "4294967294")
        saved = json.loads(p.pref.read_text())["profiles"]
        restored = self.backend.game_profiles.load(saved, self.backend.button_keys)
        self.assertTrue(restored[p.game_id]["overlayGuard"])
        await p.update_game_profile(p.game_id, "controller", "xbox-elite")
        p.overlay._spawn.assert_awaited_once()
        await p.update_game_profile(p.game_id, "controller", "deck-uhid")
        self.assertIsNone(p.overlay.game)
        self.assertFalse(p._result()["overlayAvailable"])
        await p.update_game_profile(p.game_id, "controller", "ds5-edge")
        self.assertEqual(p.overlay.game, p.game_id)
        await p.set_module("overlayGuard", False)
        self.assertFalse(p._result()["overlayAvailable"])
        self.assertIsNone(p.overlay.game)
        self.assertTrue(p._active_profile()["overlayGuard"])
        await p.set_module("overlayGuard", True)
        self.assertEqual(p.overlay.game, p.game_id)
        await p.set_active_game(800, "Unconfigured")
        self.assertIsNone(p.overlay.game)
        await p.set_active_game(4294967294, "Shortcut")
        self.assertEqual(p.overlay.game, p.game_id)
        await p.set_active_game(None, "", ambiguous=True)
        self.assertIsNone(p.overlay.game)

    async def test_overlay_write_requires_confirmed_target_and_current_profile(self):
        p = await self.prepare_overlay()
        await p.update_game_profile(999, "overlayGuard", True)
        await p.update_game_profile(p.game_id, "overlayGuard", 1)
        p.target_name = ""
        await p.update_game_profile(p.game_id, "overlayGuard", True)
        p.target_name, p.target = "Steam Deck", "deck-uhid"
        await p.update_game_profile(p.game_id, "overlayGuard", True)
        p.overlay._spawn.assert_not_called()
        self.assertNotIn("overlayGuard", p._active_profile())

    async def test_overlay_profile_disable_and_exit(self):
        p = await self.prepare_overlay()
        await p.update_game_profile(p.game_id, "overlayGuard", True)
        await p.set_game_profile_enabled(p.game_id, False)
        self.assertIsNone(p.overlay.game)
        await p.set_game_profile_enabled(p.game_id, True)
        self.assertEqual(p.overlay.game, p.game_id)
        await p.set_active_game(None, "")
        self.assertIsNone(p.overlay.game)

    async def test_detached_motion_continues_during_hid_retry(self):
        p = self.plugin
        p.detached = Mock(mode="left")
        p.gyro_filter = Mock()
        pending = self.backend.handle_gyro.HandlesInitializing
        p.gyro_filter.apply.side_effect = [pending(), None, None]
        apply = self.backend.Plugin._apply_gyro_filter
        with patch.object(self.backend.targets, "composite_name", return_value="Lenovo Legion Go 2"), \
                patch.object(self.backend.native_gyro, "JOURNAL", self.settings / "missing"):
            with self.assertRaises(pending):
                apply(p, "right")
            p.detached.configure.assert_not_called()
            apply(p, "right")
            p.detached.configure.assert_called_once_with("right")
            p.target = "xbox-elite"
            apply(p, "native")
            p.detached.configure.assert_called_with(None)

    async def test_gyro_initialization_uses_latest_mode_without_rescanning_targets(self):
        p = self.plugin
        p._refresh_target = AsyncMock()
        p._apply_gyro_filter.side_effect = [self.backend.handle_gyro.HandlesInitializing(), None]
        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await p._refresh_gyro()
            self.assertEqual(p.message, "gyroInitializing")
            p.mode = "left"
            await p.gyro_retry
        self.assertEqual(p.message, "leftActive")
        trace = p.trace.snapshot()
        self.assertEqual(trace["counts"]["retry.gyroInitializing"], 1)
        self.assertEqual([e["result"] for e in trace["events"] if e["event"] == "gyro"][-2:],
                         ["gyroInitializing", "leftActive"])
        p._refresh_target.assert_not_called()
        self.assertIsNone(p.gyro_retry)

    async def test_gyro_warning_only_when_offline_state_is_unconfirmed(self):
        p = self.plugin
        p._apply_gyro_filter.side_effect = self.backend.handle_gyro.HandlesInitializing()
        for offline in (True, False):
            with patch.object(asyncio, "sleep", new_callable=AsyncMock), \
                    patch.object(self.backend.handle_gyro, "handles_offline", return_value=offline), \
                    patch.object(self.backend.decky.logger, "warning") as warn:
                await p._refresh_gyro()
                await p.gyro_retry
                self.assertEqual(warn.call_count, int(not offline))
                self.assertIsNone(p.gyro_retry)
        p._apply_gyro_filter.side_effect = None
        await p._refresh_gyro()
        self.assertEqual(p.message, "nativeRestored")

    async def test_unknown_gyro_retries_are_bounded_and_coalesced(self):
        p = self.plugin
        p._apply_gyro_filter.reset_mock()
        p._apply_gyro_filter.side_effect = self.backend.handle_gyro.HandlesInitializing()
        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            async with p.lock:
                await p._refresh_gyro()
                task = p.gyro_retry
                await p._refresh_gyro()
                self.assertIs(task, p.gyro_retry)
            await task
        self.assertIsNone(p.gyro_retry)
        self.assertEqual(p._apply_gyro_filter.call_count, 12)
        self.assertEqual(p.message, "gyroInitializing")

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
        self.assertEqual(self.cpu_policy["games"], {})
        await plugin.set_active_game(744, "Game")
        self.assertEqual(self.cpu_policy["games"], {"744": False})
        await plugin.set_active_game(744, "Game", reason="lifetime")
        await plugin.set_active_game(None, "", reason="removed")
        self.assertEqual(self.cpu_policy["games"], {})
        self.assertEqual(plugin.profiles["744"]["cpu"], {"boost": False})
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
        self.assertEqual(self.cpu_policy["games"], {})
        self.assertIs(self.cpu_policy["global"], False)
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
        self.assertEqual(self.cpu_policy["games"], {})
        await plugin.set_active_game(744, "Game")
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
        self.assertIn("Session counters", report)
        self.assertIn('"overlay_guard"', report)
        self.assertIn('"backend_python"', report)
        self.assertIn("signal.startup", report)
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
        self.assertEqual(run.await_args.args[-1], "--export")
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

    async def test_vibration_events_coalesce_and_use_profile_at_recovery_time(self):
        from contextlib import nullcontext
        p = self.plugin
        p.global_vibration = {"intensity": "high"}
        p.profiles["123"] = {"vibration": {"intensity": "low"}}
        p.game_id = "123"
        p.vibration.device = Mock(return_value=Path("device"))
        p.vibration.apply_profile = Mock(return_value=True)
        p.modules["controller"] = False
        with patch.object(self.backend.vibration, "listen", return_value=nullcontext()):
            task = asyncio.create_task(p._watch_vibration())
            try:
                await asyncio.sleep(0)
                p.vibration.device.assert_not_called()
                p._controller_event()
                await asyncio.sleep(.05)
                p.vibration_changed.set()
                p.game_id = None
                await asyncio.sleep(4.3)
                p.vibration.apply_profile.assert_called_once_with({}, global_settings={"intensity": "high"})
                p.vibration.device.assert_called_once()
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_supervisor_does_not_probe_vibration_hardware(self):
        p = self.plugin
        p.vibration.device = Mock()
        p.reconnect.set()
        p._refresh_gyro = AsyncMock(side_effect=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            await self.backend.Plugin._supervise(p)
        p.vibration.device.assert_not_called()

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

    async def test_controller_switch_keeps_relay_only_for_unchanged_buttons(self):
        p = self.plugin
        await p.set_active_game("123", "Roboquest")
        await p.set_game_profile_enabled("123", True)
        p._stop = AsyncMock(side_effect=lambda: setattr(p, "proc", None))
        p.proc = Mock()
        await p.update_game_profile("123", "controller", "ds5-edge")
        self.assertEqual(p.target, "ds5-edge")
        await p.set_active_game(None, "")
        self.assertEqual(p.target, "deck-uhid")
        p._stop.assert_not_awaited()
        p.profiles["123"]["buttons"]["page"] = "Insert"
        await p.set_active_game("123", "Roboquest")
        p._stop.assert_awaited_once()
        self.assertEqual(p.buttons["page"], "Insert")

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

    async def test_resume_keeps_correct_device_and_repairs_only_drift(self):
        p = self.plugin
        for controller in ("ds5-edge", "xbox-elite", "deck-uhid"):
            with self.subTest(controller=controller):
                p.profiles["123"] = {"controller": controller, "mode": "right", "buttons": {}}
                await p.set_active_game(123, "Game")
                p._ogui_call.reset_mock()
                with patch.object(asyncio, "sleep", AsyncMock()):
                    p._controller_event()
                    p._controller_event()
                    await p.controller_recovery
                    p._ogui_call.assert_awaited_once_with("status")
                    self.controller = "ds5-edge" if controller == "deck-uhid" else "deck-uhid"
                    await p._recover_controller()
                self.assertEqual(p.target, controller)
                self.assertEqual(p._ogui_call.await_args.args[0:2], ("temporary", controller))
                self.assertEqual(p.mode, "right")
                await p.set_active_game(None, "")
                self.assertEqual(p.target, "deck-uhid")

    async def test_restart_reclaims_temporary_scope_even_if_device_survived(self):
        p = self.plugin
        p.profiles["4000000001"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        await p.set_active_game(4000000001, "Shortcut")
        for current in ("ds5-edge", "deck-uhid"):
            self.controller, self.temporary = current, ""
            p._stop = AsyncMock()
            with patch.object(asyncio, "sleep", AsyncMock()):
                await p._recover_controller()
            self.assertEqual((self.temporary, p.target), ("ds5-edge", "ds5-edge"))
            self.assertEqual(p._ogui_call.await_args.args[-1], "deck-uhid")
            p._stop.assert_not_awaited()

    async def test_resume_honors_override_and_does_not_retry_it(self):
        p = self.plugin
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        await p.set_active_game(123, "Game")
        self.controller, self.temporary, self.game_override = "deck-uhid", "", True
        with patch.object(asyncio, "sleep", AsyncMock()):
            await p._recover_controller()
            self.assertEqual(p.profile_message, "controllerGameOverride")
            p._ogui_call.reset_mock()
            await p._recover_controller()
            p._ogui_call.assert_not_awaited()

    async def test_resume_limits_retries_and_reads_current_game_after_delay(self):
        p = self.plugin
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        await p.set_active_game(123, "Game")
        self.extension_ready = False
        with patch.object(asyncio, "sleep", AsyncMock()) as delay:
            await p._recover_controller()
            self.assertEqual(delay.await_count, 3)
        self.extension_ready = True
        async def close_game(seconds):
            await p.set_active_game(None, "")
        with patch.object(asyncio, "sleep", close_game):
            await p._recover_controller()
        self.assertEqual((p.target, self.temporary), ("deck-uhid", ""))

    async def test_close_requires_actual_restored_target(self):
        p = self.plugin
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        await p.set_active_game(123, "Game")
        p._refresh_target = AsyncMock(return_value=True)  # Still reports the old DS5.
        with patch.object(asyncio, "sleep", AsyncMock()):
            await p.set_active_game(None, "")
        self.assertEqual(p._refresh_target.await_count, 8)
        self.assertEqual(p.profile_message, "controllerSavedUnverified")

        p._ogui_call.reset_mock()
        p._start.reset_mock()
        for target in ("xbox-elite", "deck-uhid"):
            p.target = target
            await p._sync_game_profile(sync_vibration=False)
            self.assertEqual(p.profile_message, "" if target == "deck-uhid" else "controllerSavedUnverified")
        p._ogui_call.assert_not_awaited()
        p._start.assert_not_awaited()
        self.assertEqual(p._refresh_target.await_count, 8)
        events = p.trace.snapshot()["events"]
        self.assertEqual([e["event"] for e in events if e["event"].startswith("target.")][-3:],
                         ["target.expected", "target.unconfirmed", "target.confirmed_late"])
        self.assertNotIn("Game", json.dumps(events))

    async def test_failed_global_restore_retries_until_success(self):
        p = self.plugin
        p.global_vibration = {"intensity": "high"}
        p.profiles["123"] = {"controller": "", "mode": "native", "buttons": {},
                             "vibration": {"intensity": "low"}}
        p.vibration.device = Mock(return_value=self.settings)
        p.vibration.apply_profile = Mock(side_effect=[True, False, False, True])
        await p.set_active_game(123, "Game")
        with patch.object(asyncio, "sleep", AsyncMock()) as wait:
            await p.set_active_game(None, "")
            self.assertTrue(p.vibration_profile_failed)
            await p.vibration_retry
        self.assertEqual([call.args[0] for call in wait.await_args_list], [2, 5])
        self.assertEqual([call.args[0] for call in p.vibration.apply_profile.call_args_list],
                         [{"intensity": "low"}, {}, {}, {}])
        p.vibration.apply_profile.assert_called_with({}, global_settings={"intensity": "high"})
        self.assertFalse(p.vibration_profile_failed)
        self.assertIsNone(p.vibration_retry)

    async def test_offline_vibration_waits_for_reconnect_and_uses_current_profile(self):
        p = self.plugin
        p.global_vibration = {"intensity": "high"}
        p.profiles["123"] = {"controller": "", "mode": "native", "buttons": {},
                             "vibration": {"intensity": "low"}}
        p.vibration.device = Mock(return_value=Path("receiver"))
        p.vibration.apply_profile = Mock(side_effect=[None, None, True])
        await p.set_active_game(123, "Game")
        self.assertFalse(p.vibration_profile_failed)
        await p.set_active_game(None, "")
        self.assertIsNone(p.applied_vibration)
        self.assertFalse(p.vibration_profile_failed)
        self.assertIsNone(p.vibration_retry)
        await p._sync_vibration(force=True)
        p.vibration.apply_profile.assert_called_with({}, global_settings={"intensity": "high"})
        self.assertEqual(p.applied_vibration, {})

    async def test_global_vibration_retries_are_bounded(self):
        p = self.plugin
        p.vibration.apply_profile = Mock(return_value=False)
        with patch.object(asyncio, "sleep", AsyncMock()) as wait:
            await p._sync_vibration({}, force=True)
            await p.vibration_retry
        self.assertEqual(wait.await_count, 3)
        self.assertEqual(p.vibration.apply_profile.call_count, 4)
        self.assertIsNone(p.vibration_retry)

    async def test_new_game_cancels_pending_global_vibration(self):
        p = self.plugin
        p.profiles["123"] = {"controller": "", "mode": "native", "buttons": {},
                             "vibration": {"intensity": "low"}}
        p.vibration.apply_profile = Mock(side_effect=[False, True])
        await p._sync_vibration({}, force=True)
        task = p.vibration_retry
        await asyncio.sleep(0)
        await p.set_active_game(123, "Game")
        await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(task.cancelled())
        self.assertIsNone(p.vibration_retry)
        self.assertEqual(p.applied_vibration, {"intensity": "low"})
        self.assertEqual(p.vibration.apply_profile.call_count, 2)

    async def test_close_after_restart_uses_effective_ogui_override(self):
        p = self.plugin
        p.profiles["123"] = {"controller": "ds5-edge", "mode": "right", "buttons": {}}
        await p.set_active_game(123, "Game")
        self.temporary = ""
        original = p._ogui_call.side_effect
        async def override(action, *args):
            if action == "temporary":
                self.controller = "xbox-elite"
                return {"result": "saved", "expected": self.controller}
            return await original(action, *args)
        p._ogui_call.side_effect = override
        await p.set_active_game(456, "Other game")
        self.assertEqual((p.target, p.profile_message), ("xbox-elite", ""))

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

    async def test_input_retries_stop_until_the_next_change(self):
        p = self.plugin
        p._retry_after = Mock()
        for _ in range(10):
            p._retry_input()
        self.assertEqual(p._retry_after.call_count, 4)
        p._input_changed()
        p._retry_input()
        self.assertEqual(p._retry_after.call_count, 5)

    async def test_decky_relay_discovers_sensors_without_plugin_on_sys_path(self):
        with patch.dict(sys.modules, {"fcntl": SimpleNamespace(), "targets": None}):
            relay = self.plugin._relay_api()
            reply = json.dumps({"data": ['<node><node name="CompositeDevice0"/></node>']})
            with patch.object(relay, "busctl", return_value=reply):
                self.assertEqual(relay._composite_paths(), ["/org/shadowblip/InputPlumber/CompositeDevice0"])

    async def test_target_query_failure_does_not_repeat_with_busctl(self):
        p = self.plugin
        p.relay_module = Mock()
        with patch.object(self.backend.targets, "current", side_effect=OSError("missing")) as current:
            with self.assertRaises(OSError):
                p._read_target()
        current.assert_called_once_with(p.relay_module.SD.return_value)
        p.relay_module.SD.return_value.close.assert_called_once()
        self.assertNotIn("target.busctl_fallback.OSError", p.trace.snapshot()["counts"])

    async def test_target_fallback_counts_only_failed_bus_open(self):
        p = self.plugin
        p.relay_module = Mock()
        p.relay_module.SD.side_effect = OSError("private details")
        with patch.object(self.backend.targets, "current") as current:
            p._read_target()
        current.assert_called_once_with()
        self.assertEqual(p.trace.snapshot()["counts"]["target.busctl_fallback.OSError"], 1)
        self.assertNotIn("private details", json.dumps(p.trace.snapshot()))

    async def test_supervisor_waits_for_an_event_without_a_periodic_timeout(self):
        p = self.plugin
        p.reconnect.clear()
        p.reconnect.wait = AsyncMock(side_effect=asyncio.CancelledError)
        with patch.object(self.backend.asyncio, "wait_for", side_effect=AssertionError("periodic wait")):
            with self.assertRaises(asyncio.CancelledError):
                await self.backend.Plugin._supervise(p)
        p.reconnect.wait.assert_awaited_once()

    async def test_resume_wakes_hardware_and_power_checks(self):
        p = self.plugin
        p.reconnect.clear()
        p.modules["controller"] = False
        p._resume()
        for event in (p.reconnect, p.fan_changed, p.resumed, p.vibration_changed):
            self.assertTrue(event.is_set())

    async def test_fan_monitor_failure_closes_controller(self):
        p = self.plugin
        with patch.object(p.fan, "tick", side_effect=RuntimeError("test")), patch.object(
            p.fan, "close"
        ) as close, self.assertLogs(self.backend.decky.logger, level="ERROR"):
            await self.backend.Plugin._watch_fan(p)
        close.assert_called_once()

    async def test_decky_eof_before_unload_stops_only_server_on_400(self):
        class UnixSocket:
            async def _read_single_line(self, reader):
                try:
                    return (await reader.readuntil()).decode()
                except asyncio.IncompleteReadError as error:
                    return error.partial.decode()

            async def _listen_for_method_call(self, reader):
                # Bound the loop so a regression fails without hanging asyncio.
                for _ in range(3):
                    messages.append(await self._read_single_line(reader))

        messages = []
        guard = self.backend.plugin_unload.guard_decky_eof
        original = UnixSocket._read_single_line
        with patch.dict(sys.modules, {"decky_loader.localplatform.localsocket":
                                      SimpleNamespace(UnixSocket=UnixSocket)}):
            with patch.dict("os.environ", DECKY_VERSION="v4.0.1"):
                guard()
                self.assertIs(UnixSocket._read_single_line, original)
            with patch.dict("os.environ", DECKY_VERSION="v4.0.0"):
                guard()
                wrapped = UnixSocket._read_single_line
                guard()
                self.assertIs(UnixSocket._read_single_line, wrapped)
            stream = asyncio.StreamReader()
            stream.feed_data(b"first\nlast")
            stream.feed_eof()
            socket = UnixSocket()
            task = asyncio.create_task(socket._listen_for_method_call(stream))
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(messages, ["first\n", "last"])
            self.assertEqual(await socket._read_single_line(stream), "")

    async def test_reloaded_handles_eof_itself_even_when_reporting_decky_400(self):
        class UnixSocket:
            async def _read_single_line(self, reader):
                return (await reader.readline()).decode()

            async def _listen_for_method_call(self, reader):
                while True:
                    line = await self._read_single_line(reader)
                    if reader.at_eof():
                        return line

        unload = self.backend.plugin_unload
        original = UnixSocket._read_single_line
        stream = asyncio.StreamReader()
        with patch.dict(sys.modules, {"decky_loader.localplatform.localsocket":
                                      SimpleNamespace(UnixSocket=UnixSocket)}), \
                patch.dict("os.environ", DECKY_VERSION="v4.0.0"):
            unload.guard_decky_eof()
            self.assertIs(UnixSocket._read_single_line, original)
            task = asyncio.create_task(UnixSocket()._listen_for_method_call(stream))
            await asyncio.sleep(0)
            readers = unload._stop_decky_readers()
            stream.feed_eof()
            self.assertEqual(await task, "")
            self.assertEqual(readers, [])

    async def test_unload_stops_only_decky_socket_reader_before_eof(self):
        class UnixSocket:
            async def _listen_for_method_call(self, stream):
                await stream.readuntil()

        async def unrelated(stream):
            await stream.readuntil()

        stream = asyncio.StreamReader()
        other = asyncio.StreamReader()
        listener = asyncio.create_task(UnixSocket()._listen_for_method_call(stream))
        peer = asyncio.create_task(unrelated(other))
        await asyncio.sleep(0)
        try:
            with patch.dict(sys.modules, {"decky_loader.localplatform.localsocket":
                                          SimpleNamespace(UnixSocket=UnixSocket)}):
                readers = self.backend.plugin_unload._stop_decky_readers()
                stream.feed_eof()
                await asyncio.gather(listener, return_exceptions=True)
            self.assertEqual(readers, [listener])
            self.assertTrue(listener.cancelled())
            self.assertFalse(peer.done())
        finally:
            peer.cancel()
            await asyncio.gather(peer, return_exceptions=True)

    async def test_shutdown_detection_requires_explicit_stopping(self):
        events = self.backend.system_events
        for state in (b"running", b"degraded", b"offline", b"stopping"):
            with patch.object(events.subprocess, "run", return_value=SimpleNamespace(stdout=state+b"\n")):
                self.assertEqual(events.system_stopping(), state == b"stopping")
        for error in (OSError(), events.subprocess.TimeoutExpired("systemctl", .4)):
            with patch.object(events.subprocess, "run", side_effect=error):
                self.assertFalse(events.system_stopping())

    async def test_system_shutdown_returns_hardware_without_transient_units(self):
        p = self.plugin
        p.rgb.steam_supported = True
        p.vibration_in_flight = True
        p._return_native = AsyncMock()
        p.dsu = Mock(installed=True)
        p.vibration = Mock(owner="test")
        with patch.object(p._system_events, "system_stopping", return_value=True), \
                patch.object(self.backend.decky, "DECKY_USER_HOME", self.settings, create=True), \
                patch.object(self.backend.handle_gyro, "HandleGyro") as gyro, \
                patch.object(self.backend.ogui_bridge, "schedule_removal") as removal, \
                patch.object(self.backend.ogui_bridge, "schedule_steam_filter") as steam, \
                patch.object(p.fan, "close") as fan:
            await p._unload()
        for action in (removal, steam, p.dsu.schedule_uninstall_cleanup, gyro.return_value.schedule_restore,
                       p.vibration.schedule_restore, p._return_native):
            action.assert_not_called()
        gyro.return_value.apply.assert_called_once_with("native")
        p.vibration.apply_profile.assert_called_once_with({}, expected_owner="test")
        p.dsu.close.assert_called_once()
        fan.assert_called_once()

    async def test_unload_schedules_restoration_before_waiting_for_hardware(self):
        p = self.plugin
        import threading
        released = threading.Event()
        order = []
        p._stop = AsyncMock()

        def removal(*_):
            order.append(("ogui", released.wait(2)))
        with patch.object(p._system_events, "system_stopping", return_value=False), \
                patch.object(self.backend.handle_gyro.HandleGyro, "schedule_restore",
                          side_effect=lambda: order.append("gyro")), \
                patch.object(self.backend.ogui_bridge, "schedule_removal",
                             side_effect=removal), \
                patch.object(self.backend.decky, "DECKY_USER_HOME", self.settings, create=True), \
                patch.object(p.fan, "close", side_effect=released.set):
            await p._unload()
        self.assertCountEqual(order, ["gyro", ("ogui", True)])
        p._stop.assert_awaited_once()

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
