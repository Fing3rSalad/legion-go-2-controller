"""Event-driven recovery, hardware watchers and Decky notifications."""
import asyncio
import sys
import time

import decky


class EventSupervisor:
    """Mixin sharing the plugin's locks, state and sibling modules."""

    def _start_event_watchers(self):
        self._input_changed("startup")
        self.watch = asyncio.create_task(self._supervise())
        self.rgb_watch = asyncio.create_task(self.rgb.watch(self._emit_rgb)) if self.modules["rgb"] else None
        self.fan_watch = asyncio.create_task(self._watch_fan())
        self.power_button_watch = None
        session_home = getattr(decky, "DECKY_USER_HOME", "")
        if sys.platform == "linux":
            self.bus_watch = asyncio.create_task(self._system_events.watch(
                lambda: self._input_changed("system_bus"), self._resume, self._joystick_rgb.suspend_offset,
                self._joystick_rgb.SUSPEND_THRESHOLD_SECONDS, decky.logger,
                suspend=lambda: self.overlay.suspend(self.target if self.target_name else None)))
        if session_home and hasattr(time, "CLOCK_BOOTTIME"):
            self.controller_events = asyncio.create_task(self._watch_controller_events(session_home))
            self.power_button_watch = asyncio.create_task(self._power_button.watch(
                self._ogui_bridge.run_in_session, getattr(decky, "DECKY_USER", ""), session_home,
                self._joystick_rgb.suspend_offset, self._joystick_rgb.SUSPEND_THRESHOLD_SECONDS, decky.logger, self.resumed,
            ))

    async def _watch_controller_events(self, home):
        try:
            runtime = self._ogui_bridge.session_runtime(getattr(decky, "DECKY_USER", ""), home)
            await self._ogui_bridge.watch_controller_events(runtime, self._controller_event)
        except Exception as error:
            decky.logger.warning("Événements de manette OGUI indisponibles : %s", error)

    async def _watch_vibration(self):
        try:
            with self._vibration.listen(self._hardware_event):
                while True:
                    await self.vibration_changed.wait()
                    self.vibration_changed.clear()
                    # Coalesce the three HID interfaces and the OGUI wake marker.
                    try:
                        await asyncio.wait_for(self.vibration_changed.wait(), timeout=4)
                        continue
                    except asyncio.TimeoutError:
                        pass
                    async with self.lock:
                        if self.closing:
                            return
                        if not self.vibration_changed.is_set():
                            await self._sync_vibration(force=True)
                            self._notify_panel()
        except Exception as error:
            decky.logger.warning("Legion vibration events: %s", error)

    async def _emit_rgb(self, event, brightness, replay_steam):
        if not self.closing and self.modules["rgb"]:
            await decky.emit(event, brightness, replay_steam)

    def _resume(self):
        self.trace.record("resume")
        if self.ogui["state"] == "direct":
            self.cpu_resume_pending = True
        self.overlay.resume()
        self.resumed.set()
        self.fan_changed.set()
        self._check_ogui_after_session_change()
        self._controller_event("resume")

    def _input_changed(self, source="internal"):
        self.trace.count("signal." + source)
        self.input_retries = 0
        self.reconnect.set()

    def _hardware_event(self, source="hid"):
        self._input_changed(source)
        self.vibration_changed.set()
        if not self.closing and self.modules["rgb"]:
            self.rgb.request_resume()

    def _controller_event(self, source="ogui"):
        self._hardware_event(source)
        if self.closing or not self.modules["controller"]:
            return
        if self.controller_recovery is None or self.controller_recovery.done():
            self.controller_recovery = asyncio.create_task(self._recover_controller())

    async def _recover_controller(self):
        # Allow Steam and InputPlumber to settle. Never carry a game ID across a delay.
        try:
            for delay in (4, 3, 5):
                await asyncio.sleep(delay)
                async with self.lock:
                    if self.closing or not self.modules["controller"] or self.game_ambiguous:
                        return
                    profile = self._active_profile()
                    controller = profile.get("controller") if profile else ""
                    if self.controller_blocked == controller:
                        return
                    if not await self._refresh_target():
                        continue
                    async with self.ogui_lock:
                        await self._refresh_ogui()
                    if self.ogui["state"] not in ("ready", "direct"):
                        continue
                    expected = controller or self.ogui.get("preferred") or self.controller_fallback
                    if not expected and not self.ogui.get("temporary"):
                        return
                    if (self.target == expected and self.ogui.get("temporary") == controller
                            and self.scoped_controller == controller
                            and self.profile_message != "directControllerFailed"):
                        if self.profile_message == "controllerSavedUnverified" and (
                                not self.pending_restore_target or self.pending_restore_target == self.target):
                            self.profile_message = ""
                            self.pending_restore_target = ""
                        return
                    # A restarted extension must reclaim the scope even when the device
                    # is correct. Its keep_active path skips loading/recreating that device.
                    await self._sync_game_profile(recover=True, sync_vibration=False)
                    if not self.profile_message or self.controller_blocked == controller:
                        return
        except Exception as error:
            decky.logger.warning("Reprise de la manette du jeu : %s", error)
        finally:
            self._notify_panel()

    async def _watch_fan(self):
        while not self.closing:
            self.fan_changed.clear()
            pending = self.fan.handoff_pending
            releasing = self.fan.override
            try:
                interval = await asyncio.to_thread(self.fan.tick)
            except Exception:
                decky.logger.exception("Fan monitor failed, returning control to firmware")
                await asyncio.to_thread(self.fan.close)
                return
            if pending != self.fan.handoff_pending:
                self._notify_panel()
            if (not self.closing and hasattr(decky, "emit") and (interval or pending or releasing)
                    and (self.fan_notification is None or self.fan_notification.done())):
                # A disconnected frontend must never delay the next thermal sample.
                self.fan_notification = asyncio.create_task(self._emit_fan())
            try:
                await asyncio.wait_for(self.fan_changed.wait(), interval)
            except asyncio.TimeoutError:
                pass

    async def _emit_fan(self):
        try:
            await decky.emit("fan_status", await asyncio.to_thread(self.fan.status))
        except Exception as error:
            decky.logger.debug("Fan telemetry unavailable: %s", error)

    def _retry_after(self, delay):
        if self.closing:
            return
        loop = asyncio.get_running_loop()
        if self.recovery_timer is not None:
            if self.recovery_timer.when() <= loop.time() + delay:
                return
            self.recovery_timer.cancel()

        def wake():
            self.recovery_timer = None
            self.trace.count("signal.retry")
            self.reconnect.set()

        self.recovery_timer = loop.call_later(delay, wake)

    def _retry_input(self):
        # Driver creation and OGUI profile loads can trail a change signal.
        # After the settling window, wait for a fresh hardware/session event.
        delays = (1, 4, 5, 10)
        if self.input_retries < len(delays):
            self._retry_after(delays[self.input_retries])
            self.input_retries += 1

    def _notify_panel(self):
        if self.closing or not hasattr(decky, "emit"):
            return
        self.panel_dirty = True
        if self.panel_notification is None:
            self.panel_notification = asyncio.create_task(self._emit_panel())

    async def _emit_panel(self):
        try:
            while self.panel_dirty and not self.closing:
                await asyncio.sleep(.05)
                self.panel_dirty = False
                await decky.emit("panel_changed")
        except Exception as error:
            decky.logger.debug("Panel notification unavailable: %s", error)
        finally:
            self.panel_notification = None

    async def _supervise(self):
        while not self.closing:
            await self.reconnect.wait()
            self.reconnect.clear()
            self.trace.count("supervisor.wakes")
            async with self.lock:
                if self.closing:
                    continue
                if getattr(self, "cpu_resume_pending", False):
                    self.cpu_resume_pending = False
                    await self._sync_cpu()
                elif self.cpu_publish_failed:
                    if time.monotonic() >= self.cpu_retry_after:
                        await self._sync_cpu()
                    else:
                        self._retry_after(self.cpu_retry_after - time.monotonic())
                settling = (self.proc is not None or self.scoped_controller or self.ogui.get("temporary")
                            or (self.dir / self._handle_gyro.RECOVERY_NAME).is_file()
                            or self._handle_gyro.JOURNAL.is_file())
                if not settling and not any(self.modules[name] for name in ("controller", "gyro", "dsu", "buttons", "profiles")):
                    continue
                if not await self._refresh_target():
                    await self._sync_dsu()
                    self._notify_panel()
                    self._retry_input()
                    continue
                await self._sync_game_profile(sync_vibration=False)
                await self._refresh_gyro()
                running = self.proc is not None and self.proc.returncode is None
                try:
                    if not running and self.buttons:
                        await self._start()
                except Exception as e:
                    decky.logger.warning("Affectation des boutons : %s", e)
                    self.button_message = "buttonsFailed"
                    self._retry_input()
                    self._notify_panel()
                    continue
                if self.message in ("filterFailed", "waitingForGyroControllers") or self.profile_message in (
                        "controllerSavedUnverified", "profileControllerUnavailable", "profileApplyFailed",
                        "directControllerFailed"):
                    self._retry_input()
                else:
                    self.input_retries = 0
                self._notify_panel()
