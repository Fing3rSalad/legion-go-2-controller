import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import ogui_bridge
from backend.steam_controller_filter import CONTROLLERS, SteamFilter, read_entry


EMPTY = b'"InstallConfigStore"\n{\n\t"Unrelated"\t"keep"\n}\n'


class SteamControllerFilterTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.filter = SteamFilter(self.home)
        self.config = self.filter.config
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(EMPTY)
        self.steam_pid = self.enterContext(patch("backend.steam_controller_filter.steam_pid", return_value=None))
        self.enterContext(patch.dict("os.environ", {"XDG_RUNTIME_DIR": str(self.home)}))

    def ids(self):
        return read_entry(self.config.read_bytes())[1]

    def test_module_can_remove_and_reapply_its_entries_with_plugin_installed(self):
        plugin = self.home / "plugin"
        plugin.mkdir()
        preferences = self.home / "preferences.json"
        self.config.write_bytes(EMPTY.replace(b'}\n', b'\t"controller_blacklist"\t"17EF/61EB"\n}\n'))
        self.filter.configure(plugin, preferences)
        self.assertEqual(self.ids(), ["17EF/61EB", "17ef/61ed"])
        preferences.write_text('{"modules":{"filter":false}}')
        self.filter.configure(plugin, preferences)
        self.assertEqual(self.ids(), ["17EF/61EB"])
        self.assertFalse(self.filter.record.exists())
        preferences.write_text('{"modules":{"filter":true}}')
        self.filter.configure(plugin, preferences)
        self.assertEqual(self.ids(), ["17EF/61EB", "17ef/61ed"])

    def test_restart_stays_pending_until_both_ids_are_present(self):
        self.assertEqual(self.filter.status(), "pending")
        self.config.write_bytes(EMPTY.replace(b'}\n', b'\t"controller_blacklist"\t"17EF/61EB"\n}\n'))
        self.assertEqual(self.filter.status(), "pending")
        self.filter.apply_if_closed(remove=False)
        self.assertEqual(self.ids(), ["17EF/61EB", "17ef/61ed"])
        self.assertEqual(self.filter.status(), "ready")
        self.filter.apply_if_closed(remove=True)
        self.assertEqual(self.filter.status(), "pending")

    def test_ambiguous_or_missing_steam_config_is_unverified(self):
        self.filter.apply_if_closed(remove=False)
        self.assertEqual(self.filter.status(), "ready")
        ambiguous = self.config.read_bytes().replace(b'}\n', b'\t"controller_blacklist"\t"17ef/61eb"\n}\n')
        self.config.write_bytes(ambiguous)
        self.assertEqual(self.filter.status(), "unverified")
        with self.assertRaises(ValueError):
            self.filter.apply_if_closed(remove=False)
        self.assertEqual(self.config.read_bytes(), ambiguous)
        self.config.unlink()
        self.assertEqual(self.filter.status(), "unverified")

    def test_round_trip_removes_only_the_new_entry(self):
        self.filter.apply_if_closed(remove=False)
        self.assertEqual(self.ids(), list(CONTROLLERS))
        self.filter.apply_if_closed(remove=False)
        self.filter.apply_if_closed(remove=True)
        self.assertEqual(self.config.read_bytes(), EMPTY)
        self.assertFalse(self.filter.record.exists())

    def test_keeps_existing_entries_and_new_entries_from_other_tools(self):
        original = EMPTY.replace(b'}\n', b'\t"controller_blacklist"\t"1234/5678,17EF/61EB"\n}\n')
        self.config.write_bytes(original)
        self.filter.apply_if_closed(remove=False)
        self.assertEqual(self.ids(), ["1234/5678", "17EF/61EB", "17ef/61ed"])
        self.assertEqual(json.loads(self.filter.record.read_text())["added"], ["17ef/61ed"])
        self.config.write_bytes(self.config.read_bytes().replace(b'17ef/61ed"', b'17ef/61ed,1111/2222"'))
        self.filter.apply_if_closed(remove=True)
        self.assertEqual(self.ids(), ["1234/5678", "17EF/61EB", "1111/2222"])

    def test_does_not_touch_steam_configuration_until_client_exits(self):
        self.steam_pid.return_value = 1234
        self.assertEqual(self.filter.apply_if_closed(remove=False), 1234)
        self.assertEqual(self.config.read_bytes(), EMPTY)
        self.assertFalse(self.filter.record.exists())
        self.steam_pid.return_value = None
        self.filter.apply_if_closed(remove=False)
        self.steam_pid.return_value = 4321
        self.assertEqual(self.filter.apply_if_closed(remove=True), 4321)
        self.assertEqual(self.ids(), list(CONTROLLERS))
        self.steam_pid.return_value = None
        self.filter.apply_if_closed(remove=True)
        self.assertEqual(self.config.read_bytes(), EMPTY)

    def test_install_waits_for_existing_client_then_writes_once(self):
        plugin = self.home / "plugin"
        plugin.mkdir()
        self.steam_pid.side_effect = [1234, None]
        with patch("backend.steam_controller_filter.wait_for_steam") as wait:
            self.filter.run(plugin, remove=False)
        wait.assert_called_once()
        self.assertEqual(wait.call_args.args, (1234, plugin))
        self.assertEqual(self.ids(), list(CONTROLLERS))

    def test_plugin_update_does_not_remove_filter(self):
        plugin = self.home / "plugin"
        plugin.mkdir()
        self.filter.apply_if_closed(remove=False)
        first_sleep = True

        def replace_plugin(_):
            nonlocal first_sleep
            if first_sleep:
                plugin.rmdir()
                first_sleep = False
            else:
                plugin.mkdir()

        with patch("backend.steam_controller_filter.time.sleep", side_effect=replace_plugin):
            self.filter.run(plugin, remove=True)
        self.assertEqual(self.ids(), list(CONTROLLERS))
        self.assertTrue(self.filter.record.exists())

    def test_uninstall_preserves_a_manual_filter_for_both_ids(self):
        manual = EMPTY.replace(b'}\n', b'\t"controller_blacklist"\t"17ef/61eb,17ef/61ed"\n}\n')
        self.config.write_bytes(manual)
        self.filter.apply_if_closed(remove=False)
        self.filter.apply_if_closed(remove=True)
        self.assertEqual(self.config.read_bytes(), manual)
        self.assertFalse(self.filter.record.exists())

    def test_uninstall_uses_steam_exit_even_during_update_grace_period(self):
        plugin = self.home / "plugin"
        self.filter.apply_if_closed(remove=False)
        self.steam_pid.side_effect = [1234, None, None]
        with patch("backend.steam_controller_filter.time.monotonic", return_value=0):
            self.filter.run(plugin, remove=True)
        self.assertEqual(self.config.read_bytes(), EMPTY)
        self.assertFalse(self.filter.record.exists())

    def test_steam_and_ogui_workers_are_handed_to_systemd_under_the_session_user(self):
        session = {"env": {"HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.home)},
                   "user": 1000, "group": 1000}
        with patch("backend.ogui_bridge.os.geteuid", return_value=0, create=True), \
                patch("backend.ogui_bridge._session_user", return_value=session), \
                patch("backend.ogui_bridge.subprocess.run") as launch:
            ogui_bridge.schedule_steam_filter("player", self.home)
            ogui_bridge.schedule_steam_filter("player", self.home, remove=True)
            ogui_bridge.schedule_removal("player", self.home)
        self.assertEqual(launch.call_count, 3)
        for action, call in zip(("ensure", "remove", "remove_if_uninstalled"), launch.call_args_list):
            with self.subTest(action=action):
                args = call.args[0]
                self.assertEqual(args[0], "/usr/bin/systemd-run")
                self.assertIn("--uid=1000", args)
                self.assertIn("--gid=1000", args)
                self.assertIn(f"--setenv=HOME={self.home}", args)
                self.assertIn("class Bridge:" if action == "remove_if_uninstalled" else "class SteamFilter:", args[-3])
                self.assertEqual(args[-2], action)
