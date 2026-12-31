"""State transitions with no system services or real controller writes."""
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

modules = {k: MagicMock() for k in ("dbus", "dbus.mainloop", "dbus.mainloop.glib",
                                    "gi", "gi.repository", "Xlib")}
with patch.dict(sys.modules, modules):
    from backend import overlay_guard as guard

detect_route = guard.detect


class TestGuard(unittest.TestCase):
    def setUp(self):
        for name in ("report", "detect", "properties", "subprocess", "GLib", "dbus", "urllib", "display", "os"):
            mock = patch.object(guard, name).start()
            setattr(self, name, mock)
        self.addCleanup(patch.stopall)
        self.dbus.UInt32.side_effect = lambda value, variant_level: value
        self.mode = 1
        self.properties.return_value.Get.side_effect = lambda *a, **kw: self.mode
        self.properties.return_value.Set.side_effect = lambda *a, **kw: setattr(self, "mode", a[2])
        self.detect.return_value = (":1.1", "/composite", "/dbus0", "ds5-edge")
        self.subprocess.check_output.return_value = '0x123 "Steam Big Picture": ("steamwebhelper" "steam")'
        self.g = guard.Guard(555)
        self.g.current = (555, 1, 1)
        self.g.read = lambda: self.g.current
        self.g.display.pending_events.return_value = 0

    def begin(self, target="ds5-edge", kind=48, valid=True, previous=None):
        g = self.g
        g.started = time.monotonic()
        g.restore_mode = self.mode
        g.identity = self.detect.return_value = (":1.1", "/composite", "/dbus0", target)
        g.ws = MagicMock()
        g.ws.get_state.return_value = guard.Soup.WebsocketState.OPEN
        g.pending[1] = (True, 123)
        payload = MagicMock()
        value = [[555], kind, 1, 0, valid, previous or kind, True]
        payload.get_data.return_value = guard.json.dumps({"id": 1, "result": {"result": {"value": value}}})
        g.message(g.ws, 1, payload)

    def test_detect_only_unclaimed_modes_and_recheck_original(self):
        values = dict(GamepadOrder=["/composite"], Name="Lenovo Legion Go 2",
                      TargetDevices=["/gamepad0"], DbusDevices=["/dbus0"], DeviceType="ds5-edge")
        self.properties.return_value.Get.side_effect = lambda iface, key, **kw: values[key]
        self.g.bus.get_name_owner.return_value = ":1.1"
        for mode in range(4):
            values["InterceptMode"] = mode
            expected = self.detect.return_value if mode in (0, 1) else None
            self.assertEqual(detect_route(self.g.bus), expected)
            for initial in (0, 1):
                self.assertEqual(detect_route(self.g.bus, initial), expected if mode == initial else None)

    def test_standalone_menu_wake_and_restore(self):
        for target in guard.TYPES:
            self.mode = 0
            self.wake(target)
            self.assertEqual(self.mode, 3)
            self.assertEqual(self.subprocess.Popen.call_args.args[0][-4], "0")
            self.reset_mode(0)
            self.assertEqual(self.mode, 3)
            self.g.stop("idle")
            self.assertEqual(self.mode, 0)

    def test_wake_leaves_another_idle_mode_untouched(self):
        for initial in (0, 1):
            self.mode = initial
            self.wake()
            self.reset_mode(1 - initial)
            self.assertIsNone(self.g.backup)
            self.assertEqual(self.mode, 1 - initial)

    def test_other_game_releases_and_cannot_rearm(self):
        self.begin()
        self.g.update_focus((777, 1, 1))
        self.assertEqual(self.mode, 1)
        self.urllib.request.urlopen.assert_not_called()

    def test_cycles_and_repeat(self):
        for target, kind in guard.TYPES.items():
            self.begin(target, kind)
            self.assertEqual(self.mode, 3)
            g = self.g
            ws = g.ws
            g.event("ui_up", 1)
            g.event("ui_up", .4)
            self.assertIn(9, g.repeats)
            g.event("ui_l1", 1)
            g.event("ui_r1", 1)
            g.event("ui_back", 1)
            self.assertFalse(g.repeats)
            self.assertEqual(ws.send_text.call_count, 4)
            self.assertIn(f"OnButtonDown(6,1,0,false,{kind},1)", str(ws.send_text.call_args_list))
            g.stop("idle")
            self.assertEqual(ws.send_text.call_count, 8)
            self.assertFalse(g.held)
            self.assertEqual(self.mode, 1)

    def test_deck_transition(self):
        self.begin()
        self.detect.return_value = (":1.1", "/composite", "/dbus0", "deck-uhid")
        self.g.topology("/target/gamepad1", {})
        self.assertEqual(self.mode, 1)
        self.urllib.request.urlopen.assert_not_called()
        self.report.assert_called_with("bypass", "deck-uhid")

    def test_hot_switch_keeps_interception(self):
        self.begin()
        g = self.g
        lease = (g.backup, g.setup_timer, g.route, g.ws)
        g.event("ui_up", 1)
        for target, kind in (("xbox-elite", 46), ("ds5-edge", 48)):
            self.detect.return_value = (*g.identity[:3], target)
            g.topology("/target/gamepad0", {})
            g.topology("/target/gamepad1", {})
            self.assertEqual(self.mode, 3)
            self.assertEqual(g.args, (0, kind, 1))
            self.assertEqual(lease, (g.backup, g.setup_timer, g.route, g.ws))
            self.assertFalse(g.repeats)
            self.assertFalse(g.held)
            self.assertIn(f"ChangeNavigationSource(1,0,{kind},1)", str(g.ws.send_text.call_args))
        self.assertEqual(self.properties.return_value.Set.call_count, 1)
        g.stop("idle")
        self.assertEqual(self.mode, 1)

    def test_ambiguous_switch_releases(self):
        self.begin()
        self.detect.return_value = None
        self.g.topology("/target/gamepad1", {})
        self.assertEqual(self.mode, 1)

    def test_other_owner(self):
        self.begin()
        self.mode = 2
        self.g.changed(guard.COMPOSITE, {"InterceptMode": 2}, [], "/composite", ":1.1")
        self.assertEqual(self.mode, 2)
        self.assertIsNone(self.g.backup)

    def wake(self, target="ds5-edge"):
        self.begin(target, guard.TYPES[target])
        self.g.backup.poll.return_value = None
        self.g.sleep_changed(True)
        self.g.sleep_changed(False)

    def reset_mode(self, mode=1):
        self.mode = mode
        self.g.changed(guard.COMPOSITE, {"InterceptMode": mode}, [], "/composite", ":1.1")

    def test_native_menu_buttons_are_not_forwarded(self):
        for target in guard.TYPES:
            for button in ("ui_guide", "ui_quick", "guide", "quick"):
                with self.subTest(target=target, button=button):
                    self.wake(target)
                    g = self.g
                    ws = g.ws
                    g.event("ui_up", 1)
                    self.assertTrue(g.repeats)
                    ws.send_text.reset_mock()
                    g.event(button, 1)
                    g.event(button, 0)
                    ws.send_text.assert_not_called()
                    self.assertFalse(g.repeats)
                    self.assertEqual(g.held, {9})
                    self.assertEqual(self.mode, 3)
                    self.reset_mode()
                    self.assertEqual(self.mode, 1)
                    self.assertIsNone(g.backup)
                    self.assertEqual(ws.send_text.call_count, 1)
                    self.assertIn("OnButtonUp(9,", str(ws.send_text.call_args))

    def test_wake_video(self):
        for target in guard.TYPES:
            self.wake(target)
            g = self.g
            session = g.ws, g.route, g.setup_timer, g.backup
            for i in range(2):
                g.update_focus((555, 1, 0))
                g.event("ui_down", 1)
                self.assertFalse(g.held)
                g.update_focus((555, 1, 1))
                g.event("ui_up", 1)
                self.reset_mode()
                self.assertFalse(g.held or g.repeats)
                self.assertEqual(self.mode, 3)
                self.assertEqual(session, (g.ws, g.route, g.setup_timer, g.backup))
            self.reset_mode()
            self.assertEqual(self.mode, 1)
            self.assertIsNone(g.backup)

    def test_recreated_worker_restores_once_without_new_steam_session(self):
        for target, kind in guard.TYPES.items():
            g = self.g
            g.inherited_wake = (target, time.monotonic() + 8)
            self.detect.return_value = (":1.1", "/composite", "/dbus0", target)
            with patch.object(guard.json, "load", return_value=[
                    {"title": "SharedJSContext", "webSocketDebuggerUrl": "ws://127.0.0.1:8080/test"}]):
                g.resync()
            self.begin(target, kind)
            g.backup.poll.return_value = None
            session = g.ws, g.route, g.backup
            self.reset_mode()
            self.assertEqual(self.mode, 3)
            self.assertEqual(session, (g.ws, g.route, g.backup))
            self.reset_mode()
            self.assertEqual(self.mode, 1)
            self.assertIsNone(g.backup)

    def test_inheritance_invalidated_by_closed_menu_or_wrong_target(self):
        for state in ((555, 0, 0), (777, 1, 1), (555, 1, 1)):
            self.g.inherited_wake = ("xbox-elite", time.monotonic() + 8)
            self.g.current = state
            with patch.object(guard.json, "load", return_value=[
                    {"title": "SharedJSContext", "webSocketDebuggerUrl": "ws://127.0.0.1:8080/test"}]):
                self.g.resync()
            self.assertIsNone(self.g.inherited_wake)
            self.assertEqual(self.g.restores_left, 0)

    def test_wake_focus_timeout(self):
        self.wake()
        g = self.g
        g.read = lambda: (555, 1, 0)
        g.update_focus(g.read())
        self.assertEqual(self.mode, 3)
        g.focus_timeout()
        self.assertEqual(self.mode, 1)

    def test_wake_close(self):
        self.wake()
        self.g.update_focus((555, 1, 0))
        self.g.update_focus((555, 0, 0))
        self.assertIsNone(self.g.focus_timer)
        self.assertEqual(self.mode, 1)

    def test_wake_changed_route(self):
        for device in (None, (":1.1", "/composite", "/dbus0", "deck-uhid"),
                       (":1.2", "/composite", "/dbus0", "ds5-edge")):
            self.wake()
            self.detect.return_value = device
            self.reset_mode()
            self.assertEqual(self.mode, 1)

    def test_wake_unrelated_mode(self):
        self.wake()
        self.reset_mode(2)
        self.assertEqual(self.mode, 2)

    def test_wake_expired(self):
        self.wake()
        self.g.wake_until -= 11
        self.reset_mode()
        self.assertEqual(self.mode, 1)

    def test_wake_game_changed(self):
        self.wake()
        self.g.read = lambda: (123, 1, 1)
        self.reset_mode()
        self.assertEqual(self.mode, 1)

    def test_pass_outside_resume(self):
        self.begin()
        self.reset_mode()
        self.assertEqual(self.mode, 1)
        self.assertIsNone(self.g.backup)

    def test_late_window(self):
        self.subprocess.check_output.return_value = ""
        g = guard.Guard(555)
        g.xevent(None, guard.GLib.IO_IN)
        self.assertIsNone(g.window)
        self.subprocess.check_output.return_value = '0x123 "Steam Big Picture": ("steamwebhelper" "steam")'
        g.read = lambda: (769, 0, 1)
        g.display.pending_events.side_effect = [1, 0, 0, 0]
        g.display.next_event.return_value.type = guard.X.MapNotify
        g.xevent(None, guard.GLib.IO_IN)
        self.assertIsNotNone(g.window)
        self.assertEqual(g.current, (769, 0, 1))
        self.detect.assert_not_called()

    def test_lost_window_releases(self):
        self.begin()
        g = self.g
        self.subprocess.check_output.return_value = ""
        g.display.pending_events.side_effect = [1, 0, 0]
        event = g.display.next_event.return_value
        event.type, event.window = guard.X.DestroyNotify, g.window
        g.xevent(None, guard.GLib.IO_IN)
        self.assertIsNone(g.window)
        self.assertEqual(self.mode, 1)

    def test_no_menu_deadline(self):
        self.begin()
        self.assertIsNone(self.g.setup_timer)
        self.GLib.timeout_add_seconds.assert_not_called()
        self.assertIsNotNone(self.g.backup_watch)
        self.g.stop("idle")
        self.assertIsNone(self.g.backup_watch)
        self.subprocess.Popen.return_value.stdin.write.assert_called_once_with(b"D")
        self.assertEqual(self.mode, 1)

    def test_recovery_probe(self):
        self.begin()
        self.os.read.return_value = b"?"
        self.assertTrue(self.g.backup_event(5, guard.GLib.IO_IN))
        self.g.backup.stdin.write.assert_called_once_with(b"A")
        self.assertEqual(self.mode, 3)

    def test_recovery_exit(self):
        self.begin()
        self.assertFalse(self.g.backup_event(5, guard.GLib.IO_HUP))
        self.assertIsNone(self.g.backup)
        self.assertEqual(self.mode, 1)

    def test_setup_timeout(self):
        self.g.setup_timeout()
        self.assertEqual(self.mode, 1)

    def test_glyph_mismatch(self):
        self.begin(kind=46)
        self.properties.return_value.Set.assert_not_called()

    def test_controller_mismatch(self):
        self.begin(valid=False)
        self.properties.return_value.Set.assert_not_called()

    def test_corrected_glyphs(self):
        self.begin(previous=46)
        self.assertEqual(self.mode, 3)
        self.assertEqual(self.g.args, (0, 48, 1))
        self.g.stop("idle")

    def test_wait_for_steam(self):
        g = self.g
        g.identity = self.detect.return_value
        g.ws = MagicMock()
        g.snapshot(wait=True)
        payload = MagicMock()
        payload.get_data.return_value = guard.json.dumps({"id": 1, "result": {"result": {"value": "ready"}}})
        g.changed(guard.COMPOSITE, {"InterceptMode": 1}, [], "/composite", ":1.1")
        g.message(g.ws, 1, payload)
        self.assertIn(2, g.pending)
        self.properties.return_value.Set.assert_not_called()

    def test_deck_during_steam_callback(self):
        g = self.g
        g.identity = self.detect.return_value
        g.ws = MagicMock()
        g.snapshot(wait=True)
        self.detect.return_value = (":1.1", "/composite", "/dbus0", "deck-uhid")
        payload = MagicMock()
        payload.get_data.return_value = guard.json.dumps({"id": 1, "result": {"result": {"value": "ready"}}})
        g.message(g.ws, 1, payload)
        self.assertFalse(g.pending)
        self.properties.return_value.Set.assert_not_called()

    def test_incomplete_steam_response_only_retries_once(self):
        g = self.g
        g.identity = self.detect.return_value
        g.ws = MagicMock()
        g.snapshot(wait=True)
        payload = MagicMock()
        for key in (1, 2):
            payload.get_data.return_value = guard.json.dumps({"id": key, "error": {"message": "failed"}})
            g.message(g.ws, 1, payload)
        self.assertEqual(g.serial, 2)
        self.assertFalse(g.pending)
        self.properties.return_value.Set.assert_not_called()

    def test_close_during_setup(self):
        self.g.read = lambda: (555, 0, 0)
        self.begin()
        self.properties.return_value.Set.assert_not_called()

    def test_unresponsive_steam(self):
        self.begin()
        self.g.event("ui_accept", 1)
        self.g.no_reply(self.g.serial)
        self.assertEqual(self.mode, 1)

    def test_no_game(self):
        self.g.current = (769, 1, 1)
        self.g.resync()
        self.detect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
