import asyncio
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

with patch.dict(sys.modules, {"decky": MagicMock(), "pwd": MagicMock()}):
    from backend import overlay_supervisor as main


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plugin = main.OverlaySupervisor(MagicMock())
        self.children = []

        async def launch(*args, **kwargs):
            child = MagicMock()
            child.args = args
            child.stdout = asyncio.StreamReader()
            child.done = asyncio.Event()
            child.wait = child.done.wait
            self.children.append(child)
            return child

        for obj, target, value in ((asyncio, "create_subprocess_exec", launch),
                                   (main.os, "geteuid", lambda: 1000), (main, "time", MagicMock())):
            mock = patch.object(obj, target, value, create=True)
            mock.start()
            self.addCleanup(mock.stop)
        main.time.monotonic.return_value = 100
        await self.plugin.sync("555")

    async def crash(self):
        child = self.children[-1]
        child.stdout.feed_eof()
        child.done.set()
        await asyncio.wait_for(self.plugin.reader, 1)

    async def test_root_launch_drops_privileges_and_pins_game(self):
        account = MagicMock(pw_uid=1000, pw_gid=1000)
        pwd = MagicMock()
        pwd.getpwnam.return_value = account
        self.children[-1].done.set()
        with patch.dict(sys.modules, {"pwd": pwd}), patch.object(main.os, "geteuid", return_value=0), \
                patch.object(asyncio, "create_subprocess_exec", wraps=asyncio.create_subprocess_exec) as launch:
            await self.plugin.sync("4294967294")
            args, kwargs = launch.call_args
            self.assertEqual(args[-1], "4294967294")
            self.assertIn("--user", args)
            self.assertEqual(kwargs["user"], 1000)
            self.assertEqual(kwargs["extra_groups"], [])
            self.assertEqual(kwargs["env"]["XDG_RUNTIME_DIR"], "/run/user/1000")
        self.children[-1].done.set()
        await self.plugin.close()

    async def test_wake_survives_temporary_stop_once(self):
        p = self.plugin
        p.state, p.live_target = "active", "xbox-elite"
        p.suspend()
        p.resume()
        self.children[-1].done.set()
        await p.sync(None)
        main.time.monotonic.return_value = 103
        p.check_scope("555", "xbox-elite")
        await p.sync("555")
        self.assertEqual(self.children[-1].args[-3:], ("--wake", "xbox-elite", "110"))
        await self.crash()
        self.assertNotIn("--wake", self.children[-1].args)

    async def test_wake_invalidated_by_scope_expiry_or_inactive_menu(self):
        p = self.plugin
        for state, target, delay in (("idle", "xbox-elite", 1), ("active", "deck-uhid", 1),
                                     ("active", "ds5-edge", 1), ("active", None, 1),
                                     ("active", "xbox-elite", 10)):
            main.time.monotonic.return_value = 100
            p.state, p.live_target = state, "xbox-elite"
            p.suspend()
            p.resume()
            p.check_scope("555", target)
            main.time.monotonic.return_value += delay
            self.assertEqual(p._wake_args(), [])

    async def test_retention_pins_worker_with_one_expiry(self):
        p = self.plugin
        p.recheck = MagicMock()
        p.state, p.live_target = "active", "xbox-elite"
        p.suspend("xbox-elite")
        timer = p.expiry
        p.resume()
        self.assertTrue(p.retain("555", "xbox-elite"))
        self.assertFalse(p.retain("555", "deck-uhid"))
        self.assertFalse(p.retain("556", "xbox-elite"))
        self.assertTrue(p.retain("555", "xbox-elite"))
        self.assertIs(p.expiry, timer)
        p._expire()
        self.assertTrue(timer.cancelled())
        p.recheck.assert_called_once()
        self.assertFalse(p.retain("555", "xbox-elite"))

    async def test_idle_worker_retained_without_wake_interception(self):
        p = self.plugin
        p.state = "idle"
        p.suspend("ds5-edge")
        p.resume()
        self.assertTrue(p.retain("555", "ds5-edge"))
        self.assertIsNone(p.sleep_scope)
        timer = p.expiry
        await self.crash()
        self.assertTrue(timer.cancelled())
        self.assertFalse(p.retain("555", "ds5-edge"))
        self.assertNotIn("--wake", self.children[-1].args)

    async def test_scope_and_shutdown_cancel_grace(self):
        p = self.plugin
        p.state, p.live_target = "active", "ds5-edge"
        p.suspend("deck-uhid")
        self.assertIsNone(p.retained)
        p.suspend("ds5-edge")
        p.check_scope("555", "xbox-elite")
        self.assertFalse(p.retain("555", "ds5-edge"))
        p.suspend("ds5-edge")
        timer = p.expiry
        self.children[-1].done.set()
        await p.close()
        self.assertTrue(timer.cancelled())

    async def test_wait_for_helper(self):
        child = self.children[-1]
        child.stdout.feed_eof()
        await asyncio.sleep(0)
        child.stdin.close.assert_called_once()
        self.assertEqual(len(self.children), 1)
        child.done.set()
        await self.plugin.reader
        self.assertEqual(len(self.children), 2)

    async def test_limit_and_manual_reset(self):
        for _ in range(3):
            await self.crash()
        self.assertEqual(self.plugin.state, "offline")
        await self.plugin.sync("555")
        self.assertEqual(len(self.children), 3)
        await self.plugin.sync("555", restart=True)
        await self.crash()
        self.assertEqual(len(self.children), 5)

    async def test_rolling_window(self):
        for now in (100, 145, 160, 161):
            main.time.monotonic.return_value = now
            await self.crash()
        self.assertEqual(self.plugin.restarts, [145, 160])
        self.assertIsNone(self.plugin.process)

    async def test_intentional_stop(self):
        self.children[-1].done.set()
        await asyncio.wait_for(self.plugin.sync("555", restart=True), 1)
        self.children[-1].done.set()
        await asyncio.wait_for(self.plugin.close(), 1)
        self.assertEqual(len(self.children), 2)
        self.assertEqual(self.plugin.restarts, [])

    async def test_unload_during_exit(self):
        child = self.children[-1]
        child.stdout.feed_eof()
        await asyncio.sleep(0)
        shutdown = asyncio.create_task(self.plugin.close())
        await asyncio.sleep(0)
        child.done.set()
        await asyncio.wait_for(shutdown, 1)
        self.assertEqual(len(self.children), 1)
        self.assertIsNone(self.plugin.process)

    async def test_auto_spawn_error(self):
        self.plugin._spawn = AsyncMock(side_effect=OSError())
        await self.crash()
        self.assertEqual(self.plugin.state, "offline")
        self.plugin._spawn.assert_awaited_once()
