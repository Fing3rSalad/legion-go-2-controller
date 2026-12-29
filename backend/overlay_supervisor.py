"""Supervise the unprivileged overlay worker for one opted-in Steam app."""
import asyncio
import json
import os
from pathlib import Path
import time

import decky

RESTART_WINDOW = 60
MAX_RESTARTS = 2
TARGETS = ("ds5-edge", "xbox-elite")


class OverlaySupervisor:
    def __init__(self, notify, recheck=None):
        self.notify = notify
        self.recheck = recheck
        self.retained = self.expiry = None
        self.waiting = False
        self.lock = asyncio.Lock()
        self.closing = False
        self.process = self.game = None
        self.restarts = []
        self.state = "off"
        self.live_target = None
        self.sleep_scope = None
        self.wake_until = 0

    def _release_retention(self):
        if self.expiry:
            self.expiry.cancel()
        self.expiry = self.retained = None
        self.waiting = False

    def _expire(self):
        waiting = self.waiting
        self._release_retention()
        if waiting and self.recheck and not self.closing:
            decky.logger.info("Overlay guard resume grace expired, checking profile")
            self.recheck()

    def suspend(self, target=None):
        self._release_retention()
        # The event loop's monotonic clock pauses during Linux suspend.
        # Pin this specific process, never extend the grace on status updates.
        if (self.process and self.game and target in TARGETS and not self.closing
                and (self.state == "idle" or (self.state == "active" and self.live_target == target))):
            self.retained = (self.game, target, self.process)
            self.expiry = asyncio.get_running_loop().call_later(10, self._expire)
            decky.logger.info("Overlay guard suspend game=%s target=%s launcher=%s state=%s",
                              self.game, target, self.process.pid, self.state)
        self.wake_until = 0
        self.sleep_scope = ((self.game, self.live_target) if self.state == "active"
                            and self.game and self.live_target in TARGETS else None)

    def retain(self, game, target):
        if not self.retained or self.retained != (game, target, self.process):
            return False
        if not self.waiting:
            decky.logger.info("Overlay guard keeping launcher=%s while OGUI resumes", self.process.pid)
            self.waiting = True
        return True

    def resume(self):
        if self.retained:
            decky.logger.info("Overlay guard resume launcher=%s", self.retained[2].pid)
        if self.sleep_scope and not self.wake_until:
            self.wake_until = time.monotonic() + 10

    def check_scope(self, game, target):
        # A stale OGUI heartbeat may temporarily stop the worker. Only the
        # original opted-in profile may inherit its wake deadline.
        if self.retained and self.retained[:2] != (game, target):
            self._release_retention()
        if self.sleep_scope != (game, target):
            self.sleep_scope = None

    def _wake_args(self):
        scope, self.sleep_scope = self.sleep_scope, None
        if scope and scope[0] == self.game and time.monotonic() < self.wake_until:
            decky.logger.info("Overlay guard recovering after resume for %s", scope[1])
            return ["--wake", scope[1], str(self.wake_until)]
        return []

    def _status(self, state):
        changed = self.state != state
        self.state = state
        if changed:
            self.notify()

    async def sync(self, game, *, restart=False):
        async with self.lock:
            self.waiting = False
            if self.closing or (self.game == game and not restart):
                return
            if restart or (game and self.sleep_scope and self.sleep_scope[0] != game):
                self.sleep_scope = None
            await self._stop()
            self.game = game
            if restart:
                self.restarts.clear()
            if game:
                await self._start()
            else:
                self._status("off")

    async def close(self):
        self.closing = True
        self._release_retention()
        async with self.lock:
            await self._stop()
            self.game = None

    async def _start(self):
        self._status("starting")
        try:
            await self._spawn()
        except Exception:
            decky.logger.exception("Overlay worker launch failed")
            self._status("offline")

    async def _spawn(self):
        args = {}
        if os.geteuid() == 0:
            import pwd
            account = pwd.getpwnam(decky.DECKY_USER)
            if account.pw_uid == 0:
                raise RuntimeError("Desktop account required")
            args.update(user=account.pw_uid, group=account.pw_gid, extra_groups=[])
        # Decky drops supplementary groups. The session manager launches the
        # worker with the desktop user's ordinary InputPlumber permissions.
        uid = args.get("user", os.geteuid())
        runtime = f"/run/user/{uid}"
        env = dict(PATH="/usr/bin:/bin", LANG="C.UTF-8", XDG_RUNTIME_DIR=runtime,
                   DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus")
        self.process = await asyncio.create_subprocess_exec(
            "/usr/bin/systemd-run", "--user", "--pipe", "--wait", "--collect",
            "--quiet", "--property=ExitType=cgroup",
            "/usr/bin/python3", "-IBu", str(Path(__file__).with_name("overlay_guard.py")), self.game,
            *self._wake_args(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            env=env, **args)
        self.reader = asyncio.create_task(self._read(self.process))

    async def _read(self, child):
        try:
            async for line in child.stdout:
                if child is not self.process or self.closing:
                    break
                status = json.loads(line)
                decky.logger.info("Overlay guard %s", status)
                self.live_target = status.get("target")
                if status.get("reason", "").startswith("wake "):
                    self.sleep_scope = None
                self._status(status["state"])
        except Exception:
            decky.logger.exception("Overlay worker status stream failed")
        finally:
            child.stdin.close()
        # Wait for the worker and its independent recovery process.
        code = await child.wait()
        async with self.lock:
            if self.closing or child is not self.process:
                return
            self._release_retention()
            self.process = None
            now = time.monotonic()
            self.restarts = [t for t in self.restarts if now - t < RESTART_WINDOW]
            if len(self.restarts) >= MAX_RESTARTS:
                decky.logger.error("Overlay worker exited (%s), manual restart required", code)
                self._status("offline")
                return
            self.restarts.append(now)
            decky.logger.warning("Overlay worker exited (%s), restarting", code)
            await self._start()

    async def _stop(self):
        self._release_retention()
        child, self.process = self.process, None
        if child:
            decky.logger.info("Overlay guard stopping launcher=%s game=%s state=%s",
                              child.pid, self.game, self.state)
            child.stdin.close()
            try:
                await asyncio.wait_for(child.wait(), 8)
            except asyncio.TimeoutError:
                child.kill()
                await child.wait()
            # The reader may already be waiting for our lifecycle lock.
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
