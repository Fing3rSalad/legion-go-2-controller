"""Decky shutdown and concurrent handoff of the plugin's hardware resources."""
import asyncio
from functools import partial
from inspect import iscoroutinefunction
import os
import sys
import time

import decky


def _needs_eof_guard(listener):
    # DeckyReloaded also reports v4.0.0, but its listener already checks
    # reader.at_eof(). Leave that loop and its shutdown to the loader.
    return listener is not None and "at_eof" not in listener.co_names


def guard_decky_eof():
    """Keep Decky 4.0.0's server responsive if EOF beats the SIGTERM callback."""
    if os.environ.get("DECKY_VERSION") != "v4.0.0":
        return
    # Decky runs each plugin in a dedicated process. Only intercept its
    # server task, never client reads or a final non-empty unterminated line.
    module = sys.modules.get("decky_loader.localplatform.localsocket") or sys.modules.get(
        "localplatform.localsocket")
    socket = getattr(module, "UnixSocket", None)
    read = getattr(socket, "_read_single_line", None)
    listener = getattr(getattr(socket, "_listen_for_method_call", None), "__code__", None)
    if not _needs_eof_guard(listener) or not iscoroutinefunction(read) or getattr(read, "_legion_eof", False):
        return

    async def read_line(self, reader):
        line = await read(self, reader)
        if line == "" and reader.at_eof():
            task = asyncio.current_task()
            if task and getattr(task.get_coro(), "cr_code", None) is listener:
                decky.logger.info("Decky socket EOF before reader cancellation")
                raise asyncio.CancelledError
        return line

    read_line._legion_eof = True
    socket._read_single_line = read_line


def _stop_decky_readers():
    # Decky 4.0.0 closes its client on SIGTERM. Its server loop dispatches
    # empty lines at EOF without yielding, starving the remaining handoffs.
    # This process hosts only this plugin. Match the exact Decky coroutine
    # before the first await, never the shutdown task or an in-flight call.
    readers = []
    for name in ("decky_loader.localplatform.localsocket", "localplatform.localsocket"):
        module = sys.modules.get(name)
        listener = getattr(getattr(module, "UnixSocket", None), "_listen_for_method_call", None)
        code = getattr(listener, "__code__", None)
        if not _needs_eof_guard(code):
            continue
        for task in asyncio.all_tasks():
            if task is not asyncio.current_task() and getattr(task.get_coro(), "cr_code", None) is code:
                task.cancel()
                readers.append(task)
        break
    return readers


async def unload(self, *, ogui_bridge, handle_gyro):
    started = time.monotonic()
    self.closing = True
    readers = _stop_decky_readers()
    if getattr(self, "detached", None):
        await asyncio.to_thread(self.detached.close)

    def trace(label):
        decky.logger.info("Unload +%.0f ms | %s", (time.monotonic() - started) * 1000, label)

    trace(f"Decky socket readers stopped: {len(readers)}")
    if getattr(self, "dsu_reader", None) is not None:
        self._detach_dsu()
    if getattr(self, "recovery_timer", None):
        self.recovery_timer.cancel()
    controller_tasks = [task for task in (getattr(self, "bus_watch", None),
                                           getattr(self, "gyro_retry", None),
                                           getattr(self, "panel_notification", None),
                                           getattr(self, "fan_notification", None),
                                           getattr(self, "controller_events", None),
                                           getattr(self, "controller_recovery", None),
                                           getattr(self, "vibration_retry", None),
                                           getattr(self, "vibration_events", None)) if task]
    if getattr(self, "game_exit", None):
        controller_tasks.append(self.game_exit)
    for task in controller_tasks:
        task.cancel()
    if hasattr(self, "diagnostic_messages"):
        self.diagnostic_logger.removeHandler(self.diagnostic_messages)
    if hasattr(self, "dsu"):
        self.dsu.retiring = True
    if hasattr(self, "vibration"):
        self.vibration.retiring = True
    # Start independent hardware handoffs before waiting for any worker.
    user = getattr(decky, "DECKY_USER", "")
    home = decky.DECKY_USER_HOME
    submit = asyncio.get_running_loop().run_in_executor
    handoffs = {}
    if hasattr(self, "overlay"):
        handoffs["Arrêt de la protection overlay"] = asyncio.create_task(self.overlay.close())
    fan_watch = getattr(self, "fan_watch", None)
    if fan_watch is not None:
        fan_watch.cancel()
        controller_tasks.append(fan_watch)
    if hasattr(self, "fan"):
        handoffs["Restitution du ventilateur"] = submit(None, self.fan.close)
    stopping = submit(None, self._system_events.system_stopping)
    cpu_handoff = (asyncio.create_task(self._ogui_call("clear_cpu_policy", str(os.getpid()), self.cpu_owner))
                   if getattr(self, "cpu_policy", None) is not None else None)
    if hasattr(self, "dsu"):
        handoffs["Arrêt du serveur DSU"] = submit(None, self.dsu.close)
    power_button_watch = getattr(self, "power_button_watch", None)
    if power_button_watch is not None:
        power_button_watch.cancel()
    self._terminate_relay()
    self.reconnect.set()
    self.system_stopping = await stopping
    if self.system_stopping:
        trace("System shutdown: skipping deferred uninstall checks")
    else:
        handoffs["Vérification de la désinstallation OGUI"] = submit(
            None, ogui_bridge.schedule_removal, user, home)
        if getattr(getattr(self, "dsu", None), "installed", False):
            handoffs["Nettoyage de l’installation DSU"] = submit(None, self.dsu.schedule_uninstall_cleanup)
        if getattr(getattr(self, "rgb", None), "steam_supported", False):
            handoffs["Retrait du filtre des manettes Steam"] = submit(
                None, partial(ogui_bridge.schedule_steam_filter, user, home, remove=True))
    if getattr(self, "has_root", False):
        gyro = handle_gyro.HandleGyro(None, recovery=self.dir / handle_gyro.RECOVERY_NAME)
        # PID 1 refuses transient units during shutdown. Return hardware directly.
        handoffs["Restauration des capteurs"] = submit(
            None, partial(gyro.apply, "native") if self.system_stopping else gyro.schedule_restore)
        if self.vibration_in_flight or self.vibration.journal.is_file():
            handoffs["Restauration des vibrations globales"] = submit(
                None, partial(_restore_vibration, self.vibration) if self.system_stopping
                else self.vibration.schedule_restore)
    handoffs["Restauration du relais"] = asyncio.create_task(_finish_relay(self))
    if cpu_handoff is not None:
        handoffs["Restitution du Boost CPU à OGUI"] = cpu_handoff
    for label, future in handoffs.items():
        future.add_done_callback(lambda _, name=label: trace(name))
    results = await asyncio.gather(*handoffs.values(), return_exceptions=True)
    await asyncio.gather(*readers, *controller_tasks, return_exceptions=True)
    trace("Background tasks stopped")
    for label, result in zip(handoffs, results):
        if isinstance(result, Exception):
            decky.logger.warning("%s : %s", label, result)
    if power_button_watch is not None:
        await asyncio.gather(power_button_watch, return_exceptions=True)
    rgb_watch = getattr(self, "rgb_watch", None)
    if rgb_watch:
        rgb_watch.cancel()
        try:
            await rgb_watch
        except asyncio.CancelledError:
            pass
    try:
        await self.rgb.run_io(self.rgb.restore)
    except OSError as error:
        decky.logger.warning("Restauration des anneaux RGB : %s", error)
    trace("RGB restore finished")
    if self.watch:
        await asyncio.gather(self.watch, return_exceptions=True)
    trace("Unload complete")


def _restore_vibration(vibration):
    if not vibration.apply_profile({}, expected_owner=vibration.owner):
        raise RuntimeError("Vibration settings unavailable during shutdown")


async def _finish_relay(self):
    async with self.lock:
        try:
            await self._stop()
        finally:
            if getattr(self, "direct_boost", None):
                try:
                    await asyncio.to_thread(self.direct_boost.sync, None)
                except Exception as error:
                    decky.logger.warning("Restauration du Boost CPU : %s", error)
            if getattr(self, "direct", None):
                await asyncio.to_thread(self.direct.restore)
