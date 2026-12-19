"""Decky backend for native gyro filtering and Legion Go 2 settings."""
import asyncio
from contextlib import closing
from datetime import datetime
from functools import partial
import json
import os
import platform
import subprocess
import threading
import time
import uuid
from pathlib import Path

import decky
import importlib.util


def _load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"gyro_selector_{name}", Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


targets = _load_sibling("targets")
button_keys = _load_sibling("button_keys")
ogui_bridge = _load_sibling("ogui_bridge")
joystick_rgb = _load_sibling("joystick_rgb")
fan_logic = _load_sibling("fan_logic")
fan_control = _load_sibling("fan_control")
vibration = _load_sibling("vibration")
game_profiles = _load_sibling("game_profiles")
cpu_profile = _load_sibling("cpu_profile")
gyro_dsu = _load_sibling("gyro_dsu")
native_gyro = _load_sibling("native_gyro")
handle_gyro = _load_sibling("handle_gyro")
steam_controller_filter = _load_sibling("steam_controller_filter")
power_button = _load_sibling("power_button")
diagnostics = _load_sibling("diagnostics")

_BATTERY_CHARGE_TYPES = Path("/sys/class/power_supply/BAT0/charge_types")
_BATTERY_PRODUCT_VERSION = Path("/sys/class/dmi/id/product_version")

MODES = game_profiles.MODES
MODULES = ("controller", "gyro", "dsu", "buttons", "vibration", "fps", "rgb", "fan", "filter", "profiles", "cpu")

class Plugin:
    async def _main(self):
        self.dir = Path(decky.DECKY_PLUGIN_SETTINGS_DIR)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pref = self.dir / "gyro-selector.json"
        self.diagnostic_logger = getattr(decky.logger, "logger", decky.logger)
        if hasattr(self, "diagnostic_messages"):
            self.diagnostic_logger.removeHandler(self.diagnostic_messages)
        self.diagnostic_messages = diagnostics.RecentMessages()
        self.diagnostic_logger.addHandler(self.diagnostic_messages)
        self.relay_module = None
        self.gyro_reader = None
        self.gyro_test_lock = asyncio.Lock()
        self.gyro_filter = None
        self.gyro_filter_lock = threading.Lock()
        self.relay = Path(__file__).with_name("relay.py")
        self.mode = "native"
        self.buttons = {}
        self.profiles = {}
        self.cpu_policy = None
        self.cpu_owner = uuid.uuid4().hex
        self.cpu_owner_start = cpu_profile.process_start()
        self.cpu_publish_failed = False
        self.cpu_retry_after = 0
        self.global_boost_disabled = False
        self.modules = dict.fromkeys(MODULES, True)
        self.rgb = joystick_rgb.JoystickRgb(logger=decky.logger)
        self.dsu = gyro_dsu.GyroDsu(self.dir / "gyro-dsu-installed", decky.logger)
        self.dsu_supported = self.rgb.steam_supported or targets.composite_name() == "Lenovo Legion Go"
        self.global_dsu = False
        self.dsu_enabled = False
        self.vibration = vibration.Vibration(decky.logger, journal=self.dir / "vibration-profile.json")
        self.fps_dpi = vibration.FpsDpi(decky.logger, self.vibration.lock)
        self.applied_vibration = None
        self.vibration_device = None
        self.vibration_revision = 0
        self.vibration_suspend_offset = joystick_rgb.suspend_offset()
        self.vibration_in_flight = False
        self.vibration_profile_failed = False
        self.global_vibration = {}
        self.steam_filter = (steam_controller_filter.SteamFilter(Path(decky.DECKY_USER_HOME))
                             if self.rgb.steam_supported else None)
        self.filter_schedule_failed = False
        self.fan = fan_control.FanControl(self.dir / "fan-control.json", decky.logger,
                                          fan_logic, joystick_rgb.suspend_offset,
                                          joystick_rgb.SUSPEND_THRESHOLD_SECONDS)
        self.fan_changed = asyncio.Event()
        await asyncio.to_thread(self.fan.start)
        try:
            s = json.loads(self.pref.read_text())
            if not isinstance(s, dict):
                s = {}
            self.mode = game_profiles.gyro_mode(s.get("mode")) or self.mode
            self.buttons = button_keys.configured_keys(s.get("buttons"))
            self.profiles = game_profiles.load(s.get("profiles"), button_keys, cpu_profile.validate)
            self.global_boost_disabled = s.get("disableCpuBoost") is True
            self.global_vibration = game_profiles.vibration_settings(s.get("vibration")) or {}
            self.global_dsu = s.get("dsu") is True
            modules = s.get("modules")
            if isinstance(modules, dict):
                self.modules.update({key: value for key, value in modules.items()
                                     if key in MODULES and type(value) is bool})
        except (OSError,ValueError,TypeError):
            pass
        self.proc = None
        self.reader = None
        self.stopping_proc = None
        self.keyboard_request = None
        self.buttons_active = False
        self.button_message = ""
        self.lock = asyncio.Lock()
        self.global_mode, self.global_buttons = self.mode, self.buttons.copy()
        if not self.modules["gyro"]:
            self.mode = "native"
        if not self.modules["buttons"]:
            self.buttons = {}
        self.game_id, self.game_name = None, ""
        self.game_ambiguous = False
        self.profile_active = False
        self.profile_message = ""
        self.scoped_controller = ""
        self.controller_blocked = None
        self.controller_retry_at = 0
        self.ogui_lock = asyncio.Lock()
        self.ogui = {"state": "checking", "preferred": ""}
        self.ogui_check_after = 0
        self.ogui_load_until = time.monotonic() + 15
        self.ogui_suspend_offset = joystick_rgb.suspend_offset()
        self.ogui_message = ""
        self.reconnect = asyncio.Event()
        self.status = "native" if self.mode == "native" else "waiting"
        self.message = "nativeActive" if self.mode == "native" else "inputConnecting"
        self.closing = False
        self.target = ""
        self.target_name = ""
        self.has_root = os.geteuid() == 0
        if self.steam_filter is not None:
            await self._schedule_filter()
        if not self.modules["fan"]:
            await asyncio.to_thread(self.fan.set_module_enabled, False)
        if not self.has_root:
            self.status = "error"
            self.message = "rootRequired"
        if self.modules["controller"] or self.modules["cpu"]:
            await self._upgrade_ogui()
        await self._refresh_target()
        if self.has_root and any(Path("/run").joinpath(name).is_file() for name in
                                 ("legion-go-2-gyro-relay.json", "legion-go-2-gyro-profile.json")):
            try:
                await self._return_native()
            except Exception as error:
                decky.logger.warning("Nettoyage du précédent routage gyro : %s", error)
        await self._refresh_gyro()
        await self._sync_dsu()
        await self._sync_vibration({})
        await self._sync_cpu()
        self.watch = asyncio.create_task(self._supervise())
        self.rgb_watch = asyncio.create_task(self.rgb.watch()) if self.modules["rgb"] else None
        self.fan_watch = asyncio.create_task(self._watch_fan())
        self.power_button_watch = None
        session_home = getattr(decky, "DECKY_USER_HOME", "")
        if session_home and hasattr(time, "CLOCK_BOOTTIME"):
            self.power_button_watch = asyncio.create_task(power_button.watch(
                ogui_bridge.run_in_session, getattr(decky, "DECKY_USER", ""), session_home,
                joystick_rgb.suspend_offset, joystick_rgb.SUSPEND_THRESHOLD_SECONDS, decky.logger,
            ))

    async def _watch_fan(self):
        while not self.closing:
            self.fan_changed.clear()
            interval = await asyncio.to_thread(self.fan.tick)
            try:
                await asyncio.wait_for(self.fan_changed.wait(), interval)
            except asyncio.TimeoutError:
                pass

    async def get_vibration_status(self):
        status = await asyncio.to_thread(self.vibration.status)
        return {**status, "failed": self.vibration_profile_failed}

    async def set_vibration_setting(self, setting, value):
        async with self.lock:
            if (self.closing or not self.modules["vibration"] or self.profile_active or self.game_ambiguous or not isinstance(setting, str)
                    or game_profiles.vibration_settings({setting: value}) is None):
                return {**await self.get_vibration_status(), "failed": True}
            previous = self.global_vibration
            self.global_vibration = {**previous, setting: value}
            try:
                self._save()
            except OSError as error:
                self.global_vibration = previous
                decky.logger.warning("Enregistrement des vibrations globales : %s", error)
                return {**await self.get_vibration_status(), "failed": True}
            await self._sync_vibration({}, force=True)
            return await self.get_vibration_status()

    async def test_vibration(self):
        async with self.lock:
            return self.modules["vibration"] and await asyncio.to_thread(self.vibration.test)

    async def get_fps_dpi(self):
        return await asyncio.to_thread(self.fps_dpi.update)

    async def set_fps_dpi(self, dpi):
        async with self.lock:
            if not self.modules["fps"]:
                return {"dpi": None, "options": [], "failed": True}
            return await asyncio.to_thread(self.fps_dpi.update, dpi)

    @staticmethod
    def _battery_protection(enabled=None):
        def read_mode():
            modes = _BATTERY_CHARGE_TYPES.read_text().split()
            if not {"Standard", "Long_Life"}.issubset(mode.strip("[]") for mode in modes):
                return None
            selected = [mode for mode in modes if mode.startswith("[") and mode.endswith("]")]
            if len(selected) != 1 or selected[0] not in {"[Fast]", "[Standard]", "[Long_Life]"}:
                raise ValueError(f"Unexpected charge modes: {modes}")
            return selected[0][1:-1]

        try:
            model = _BATTERY_PRODUCT_VERSION.read_text().upper().split()
            mode = read_mode() if {"8ASP2", "8AHP2"}.intersection(model) else None
        except FileNotFoundError:
            mode = None
        except (OSError, ValueError) as error:
            decky.logger.warning("Could not read Lenovo battery charge mode: %s", error)
            return {"enabled": None, "failed": True}

        if mode is None:
            return {"enabled": None, "failed": enabled is not None}
        active = mode == "Long_Life"
        if enabled is None or active == enabled:
            return {"enabled": active, "failed": False}

        target = "Long_Life" if enabled else "Standard"
        try:
            _BATTERY_CHARGE_TYPES.write_text(target + "\n")
        except OSError as error:
            decky.logger.warning("Could not set Lenovo battery charge mode to %s: %s", target, error)
        try:
            mode = read_mode()
        except (OSError, ValueError) as error:
            decky.logger.warning("Could not confirm Lenovo battery charge mode: %s", error)
            return {"enabled": None, "failed": True}
        if mode != target:
            decky.logger.warning("Battery charge mode did not confirm %s: %s", target, mode)
        return {"enabled": None if mode is None else mode == "Long_Life", "failed": mode != target}

    async def get_battery_protection(self):
        async with self.lock:
            return await asyncio.to_thread(self._battery_protection)

    async def set_battery_protection(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Battery protection requires a boolean")
        async with self.lock:
            if self.closing:
                return {"enabled": None, "failed": True}
            return await asyncio.to_thread(self._battery_protection, enabled)

    async def get_fan_status(self):
        return await asyncio.to_thread(self.fan.status)

    async def set_fan_settings(self, changes):
        async with self.lock:
            if not self.modules["fan"]:
                return await self.get_fan_status()
            result = await asyncio.to_thread(self.fan.update, changes)
            self.fan_changed.set()
            return result

    async def reset_fan_settings(self):
        async with self.lock:
            if not self.modules["fan"]:
                return await self.get_fan_status()
            result = await asyncio.to_thread(self.fan.reset)
            self.fan_changed.set()
            return result

    def _save(self):
        tmp = self.pref.with_suffix(".tmp")
        with open(tmp,"w") as f:
            json.dump({"mode": self.global_mode, "buttons": self.global_buttons, "vibration": self.global_vibration,
                       "dsu": self.global_dsu, "profiles": self.profiles, "modules": self.modules,
                       "disableCpuBoost": self.global_boost_disabled}, f)
        os.replace(tmp,self.pref)

    def _result(self):
        return {"modules": self.modules.copy(), "moduleAvailable": {
                    "dsu": self.dsu_supported, "fan": self.fan.model_supported, "filter": self.steam_filter is not None,
                    "cpu": self.has_root},
                "mode": self.mode, "state": self.status, "message": self.message,
                "target": self.target, "targetName": self.target_name,
                "buttons": self.buttons, "buttonsActive": self.buttons_active,
                "buttonMessage": self.button_message, "ogui": self.ogui,
                "oguiMessage": self.ogui_message, "gameId": self.game_id, "gameName": self.game_name,
                "gameAmbiguous": self.game_ambiguous,
                "gameProfile": self.profiles.get(self.game_id), "profileEnabled": self.profile_active,
                "profileMessage": self.profile_message,
                "cpuProfile": {**self.ogui.get("cpu", {}), "disabled": self._desired_cpu_boost() is False,
                               "scope": self._cpu_scope(), "available": self.has_root,
                               "error": self.cpu_publish_failed or (
                                   self.ogui.get("cpu", {}).get("error", False)
                                   and not self.ogui.get("cpu", {}).get("pending", False))},
                "vibrationRevision": self.vibration_revision,
                "fanHandoffPending": self.fan.handoff_pending,
                "gyroDsu": {**self.dsu.status(), "enabled": self.dsu_enabled,
                            "blocked": self._dsu_blocked()} if self.dsu_supported and self.modules["dsu"] else None,
                "steamFilterState": self._filter_status(),
                "steamFilterScheduleFailed": self.filter_schedule_failed}

    def _filter_status(self):
        if self.steam_filter is None:
            return None
        return self.steam_filter.status() if self.modules["filter"] else (
            "pending" if self.steam_filter.record.is_file() else None)

    async def _schedule_filter(self):
        try:
            await asyncio.to_thread(ogui_bridge.schedule_steam_filter, getattr(decky, "DECKY_USER", ""),
                                    decky.DECKY_USER_HOME, preferences=self.pref)
        except Exception as error:
            decky.logger.warning("Filtre des manettes Steam : %s", error)
            self.filter_schedule_failed = True
            return False
        self.filter_schedule_failed = False
        return True

    async def set_module(self, name, enabled):
        async with self.lock:
            if (self.closing or not isinstance(name, str) or name not in MODULES
                    or type(enabled) is not bool or self.modules[name] == enabled):
                return self._result()
            self.modules[name] = enabled
            try:
                self._save()
            except OSError:
                self.modules[name] = not enabled
                raise
            if name == "fan":
                await asyncio.to_thread(self.fan.set_module_enabled, enabled)
                self.fan_changed.set()
            elif name == "rgb":
                if enabled:
                    self.rgb.reset_tracking()
                    self.rgb_watch = asyncio.create_task(self.rgb.watch())
                elif self.rgb_watch:
                    self.rgb_watch.cancel()
                    await asyncio.gather(self.rgb_watch, return_exceptions=True)
                    self.rgb_watch = None
            elif name == "filter":
                if self.steam_filter is not None:
                    await self._schedule_filter()
            elif name == "cpu":
                if enabled and not self.modules["controller"]:
                    async with self.ogui_lock:
                        self._check_ogui_after_session_change()
                        await self._upgrade_ogui()
                await self._sync_cpu()
            else:
                if name == "profiles" and not enabled:
                    self.game_id, self.game_name, self.game_ambiguous = None, "", False
                if name == "controller" and enabled:
                    async with self.ogui_lock:
                        await self._upgrade_ogui()
                if name == "gyro" and not enabled:
                    async with self.gyro_test_lock:
                        self.gyro_reader = None
                await self._sync_game_profile(force=True)
                if name == "profiles":
                    await self._sync_cpu()
                self.reconnect.set()
        return self._result()

    def _active_profile(self):
        selected = self.profiles.get(self.game_id) if self.modules["profiles"] else None
        return selected if selected is not None and selected.get("enabled", True) else None

    def _dsu_blocked(self):
        return self.modules["gyro"] and self.mode == "left" and self.target != "xbox-elite"

    async def _sync_dsu(self, *, force=False):
        if self.closing or not self.has_root or not self.dsu_supported:
            return
        selected = self._active_profile()
        desired = selected.get("dsu", self.global_dsu) if selected is not None else self.global_dsu
        was_enabled = self.dsu_enabled
        self.dsu_enabled = self.modules["dsu"] and desired and self.dsu.installed and not self._dsu_blocked()
        if self.dsu_enabled or was_enabled or force or self.dsu.process is not None or self.dsu.error is not None:
            await asyncio.to_thread(self.dsu.sync, self.dsu_enabled, force=force)

    async def set_gyro_dsu(self, scope, enabled, install=False):
        async with self.lock:
            selected = self._active_profile()
            current_scope = self.game_id if selected is not None else None
            if (self.closing or self.game_ambiguous or not self.has_root or not self.dsu_supported
                    or not self.modules["dsu"] or self._dsu_blocked()
                    or scope != current_scope or type(enabled) is not bool or type(install) is not bool):
                return self._result()
            if enabled and not self.dsu.installed:
                if not install or not await asyncio.to_thread(self.dsu.install):
                    return self._result()
            if self.closing:
                return self._result()
            if selected is not None:
                self._store_game_profile(current_scope, {**selected, "dsu": enabled})
            else:
                previous = self.global_dsu
                self.global_dsu = enabled
                try:
                    self._save()
                except OSError:
                    self.global_dsu = previous
                    raise
            await self._sync_dsu(force=True)
        return self._result()

    async def set_active_game(self, app_id, name, ambiguous=False):
        game = game_profiles.app_id(app_id)
        if app_id is not None and game is None:
            return self._result()
        async with self.lock:
            if self.closing or not self.modules["profiles"]:
                return self._result()
            self.game_ambiguous = ambiguous is True
            if self.game_ambiguous:
                game = None
            changed = game != self.game_id
            self.game_id = game
            self.game_name = name[:160] if game and isinstance(name, str) else ""
            if changed:
                await self._sync_game_profile(force=True)
            await self._sync_cpu()
            self.reconnect.set()
        return self._result()

    async def update_game_profile(self, app_id, field, value):
        game = game_profiles.app_id(app_id)
        async with self.lock:
            if self.closing or not self.modules["profiles"] or not game or game != self.game_id or not isinstance(field, str):
                return self._result()
            settings = self.profiles.get(game)
            if settings is None or not settings.get("enabled", True):
                return self._result()
            candidate = {**settings}
            if field in ("controller", "mode"):
                if not self.modules["controller" if field == "controller" else "gyro"]:
                    return self._result()
                candidate[field] = value
            elif field in game_profiles.VIBRATION_FIELDS:
                if not self.modules["vibration"]:
                    return self._result()
                attribute = game_profiles.VIBRATION_FIELDS[field]
                candidate["vibration"] = settings.get("vibration", {}).copy()
                if value == "global":
                    candidate["vibration"].pop(attribute, None)
                else:
                    candidate["vibration"][attribute] = value
            elif field in button_keys.BUTTON_SOURCES:
                if not self.modules["buttons"]:
                    return self._result()
                candidate["buttons"] = settings["buttons"].copy()
                if value == "default":
                    candidate["buttons"].pop(field, None)
                else:
                    candidate["buttons"][field] = value
            else:
                return self._result()
            updated = game_profiles.profile(candidate, button_keys, cpu_profile.validate)
            if updated is not None:
                if updated != settings:
                    self._store_game_profile(game, updated)
                    await self._sync_game_profile(force=field == "controller")
                elif field == "mode":
                    await self._refresh_gyro()
        return self._result()

    def _store_game_profile(self, game, settings):
        previous = self.profiles.get(game)
        self.profiles[game] = settings
        try:
            self._save()
        except OSError:
            if previous is None:
                self.profiles.pop(game, None)
            else:
                self.profiles[game] = previous
            raise

    def _desired_cpu_boost(self):
        if not self.modules["cpu"]:
            return None
        selected = self._active_profile()
        cpu = selected.get("cpu") if selected is not None else None
        if cpu is not None:
            return cpu["boost"]
        return False if self.global_boost_disabled else None

    def _cpu_scope(self):
        return self.game_id if self.modules["cpu"] and self._active_profile() is not None else None

    async def set_cpu_boost_disabled(self, scope, disabled):
        async with self.lock:
            selected = self._active_profile()
            current_scope = self._cpu_scope()
            if (self.closing or not self.has_root or not self.modules["cpu"] or self.game_ambiguous
                    or scope != current_scope or type(disabled) is not bool):
                return self._result()
            if selected is not None:
                updated = {**selected, "cpu": {**selected.get("cpu", {}), "boost": not disabled}}
                if updated != selected:
                    self._store_game_profile(current_scope, updated)
            elif disabled != self.global_boost_disabled:
                previous = self.global_boost_disabled
                self.global_boost_disabled = disabled
                try:
                    self._save()
                except OSError:
                    self.global_boost_disabled = previous
                    raise
            await self._sync_cpu()
        return self._result()

    async def _sync_cpu(self):
        if self.closing or not self.has_root:
            return
        games = {}
        if self.modules["cpu"] and self.modules["profiles"] and not self.game_ambiguous:
            games = {app: profile["cpu"]["boost"] for app, profile in self.profiles.items()
                     if profile.get("enabled", True) and "cpu" in profile}
        global_override = self.modules["cpu"] and self.global_boost_disabled
        policy = {"owner": os.getpid(), "owner_start": self.cpu_owner_start, "instance": self.cpu_owner,
                  "global": False if global_override else None, "games": games}
        if policy == self.cpu_policy:
            return
        try:
            pending, recovery = await asyncio.to_thread(
                cpu_profile.take_legacy_recovery, self.dir / "cpu-profile-recovery.json")
            if self.cpu_policy is not None or games or global_override or recovery is not None:
                async with self.ogui_lock:
                    self._cache_ogui(await self._ogui_call("cpu_policy", json.dumps({**policy, "recover": recovery})))
            pending.unlink(missing_ok=True)
            self.cpu_policy = policy
            self.cpu_publish_failed = False
        except Exception as error:
            self.cpu_publish_failed = True
            self.cpu_retry_after = time.monotonic() + 15
            decky.logger.warning("Transmission du réglage Boost à OGUI : %s", error)

    async def set_game_profile_enabled(self, app_id, enabled):
        game = game_profiles.app_id(app_id)
        async with self.lock:
            if self.closing or not self.modules["profiles"] or not game or game != self.game_id or type(enabled) is not bool:
                return self._result()
            settings = self.profiles.get(game)
            if enabled == (settings is not None and settings.get("enabled", True)):
                return self._result()
            if settings is None:
                controller = self.target if (self.modules["controller"] and self.ogui["state"] == "ready"
                                             and self.target in game_profiles.CONTROLLERS) else ""
                settings = {"controller": controller, "mode": self.global_mode, "buttons": self.global_buttons.copy(),
                            "dsu": self.global_dsu}
            else:
                settings = settings.copy()
                if enabled:
                    settings.pop("enabled", None)
                else:
                    settings["enabled"] = False
            self._store_game_profile(game, settings)
            await self._sync_cpu()
            await self._sync_game_profile(force=True)
        return self._result()

    async def _sync_game_profile(self, force=False):
        """Switch effective inputs without writing the global settings."""
        selected = self._active_profile()
        active = selected is not None
        await self._sync_vibration(selected.get("vibration", {}) if active else {})
        mode = (selected["mode"] if active else self.global_mode) if self.modules["gyro"] else "native"
        buttons = (selected["buttons"] if active else self.global_buttons) if self.modules["buttons"] else {}
        controller = selected["controller"] if active and self.modules["controller"] else ""
        if force:
            self.controller_blocked = None
            self.profile_message = ""
            self.controller_retry_at = 0
        scope_changed = active != self.profile_active
        inputs_changed = scope_changed or mode != self.mode or buttons != self.buttons
        controller_needed = ((controller and controller != self.scoped_controller)
                             or (not controller and (self.scoped_controller or self.ogui.get("temporary"))))
        if controller and controller == self.scoped_controller:
            if self.target == controller and self.profile_message == "controllerSavedUnverified":
                self.profile_message = ""
            elif self.target and self.target != controller and time.monotonic() >= self.controller_retry_at:
                # OGUI owns reloads for this scope. Don't bounce the virtual device if another setting wins.
                self.profile_message = "controllerSavedUnverified"
        switch_controller = (controller_needed and controller != self.controller_blocked
                             and time.monotonic() >= self.controller_retry_at)
        if not inputs_changed and not switch_controller:
            await self._sync_dsu()
            return
        try:
            if switch_controller:
                self.controller_retry_at = time.monotonic() + 8
                async with self.ogui_lock:
                    await self._refresh_ogui()
                    if self.ogui["state"] != "ready":
                        self.profile_message = "profileControllerUnavailable"
                        switch_controller = False
                    elif not controller and not self.ogui.get("temporary"):
                        self.scoped_controller = self.profile_message = ""
                        switch_controller = False
                    else:
                        target = controller or self.ogui.get("preferred")
                        if self.proc is not None and target != self.target:
                            await self._stop()
                        try:
                            reply = await self._ogui_call("temporary", controller, str(os.getpid()), self.target)
                            if reply["result"] == "saved":
                                self.scoped_controller = controller
                                self.ogui = {**self.ogui, "temporary": controller}
                                self.profile_message = ""
                                for _ in range(8):
                                    if await self._refresh_target() and (not controller or self.target == controller):
                                        break
                                    await asyncio.sleep(.35)
                                else:
                                    self.profile_message = "controllerSavedUnverified"
                            elif reply["result"] == "game_override":
                                self.controller_blocked = controller
                                self.profile_message = "controllerGameOverride"
                            else:
                                self.profile_message = "profileControllerUnavailable"
                        except Exception as error:
                            decky.logger.warning("Manette du profil de jeu : %s", error)
                            self.profile_message = "profileControllerUnavailable"
            if buttons != self.buttons and self.proc is not None:
                await self._stop()
            if inputs_changed or switch_controller:
                self.mode, self.buttons = mode, buttons.copy()
                self.profile_active = active
                await self._refresh_gyro()
                await self._start()
        except Exception as error:
            decky.logger.warning("Application du profil de jeu : %s", error)
            self.profile_message = "profileApplyFailed"
        finally:
            await self._sync_dsu()

    async def _sync_vibration(self, desired=None, *, force=False):
        if self.closing or not self.has_root:
            return
        if not self.modules["vibration"]:
            self.applied_vibration = None
            if self.vibration.journal.is_file():
                await asyncio.to_thread(self.vibration.apply_profile, {})
            return
        if desired is None:
            profile = self.profiles.get(self.game_id, {})
            desired = profile.get("vibration", {}) if profile.get("enabled", True) else {}
        device = self.vibration.device()
        replaced = device != self.vibration_device
        self.vibration_device = device
        offset = joystick_rgb.suspend_offset()
        resumed = (offset is not None and self.vibration_suspend_offset is not None
                   and offset - self.vibration_suspend_offset >= joystick_rgb.SUSPEND_THRESHOLD_SECONDS)
        if offset is not None:
            self.vibration_suspend_offset = offset
        if not force and not replaced and not resumed and self.applied_vibration == desired:
            return
        if replaced or resumed:
            self.vibration_revision += 1
        failed = self.vibration_profile_failed
        self.vibration_in_flight = bool(desired)
        try:
            confirmed = await asyncio.to_thread(self.vibration.apply_profile, desired,
                                                global_settings=self.global_vibration)
            self.applied_vibration = desired.copy() if confirmed else None
            self.vibration_profile_failed = not confirmed and device is not None
            if failed != self.vibration_profile_failed:
                self.vibration_revision += 1
        finally:
            self.vibration_in_flight = False

    async def get_panel_status(self):
        async with self.lock:
            return self._result()

    async def get_status(self, refresh_ogui=False):
        offset = joystick_rgb.suspend_offset()
        resumed = (offset is not None and self.ogui_suspend_offset is not None
                   and offset - self.ogui_suspend_offset >= joystick_rgb.SUSPEND_THRESHOLD_SECONDS)
        self.ogui_suspend_offset = offset
        cpu = self.ogui.get("cpu", {})
        needs_ogui = self.modules["controller"] or self.modules["cpu"] or cpu.get("pending") or cpu.get("error")
        if needs_ogui and (refresh_ogui is True or resumed):
            self._check_ogui_after_session_change()
        if needs_ogui and time.monotonic() >= self.ogui_check_after:
            async with self.ogui_lock:
                if time.monotonic() >= self.ogui_check_after:
                    await self._refresh_ogui()
        return self._result()

    def _collect_diagnostic(self):
        manifest = Path(__file__).with_name("package.json")
        if not manifest.is_file():
            manifest = manifest.parent.parent / manifest.name
        version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
        try:
            target, _ = self._read_target()
            controller = targets.TARGET_NAMES.get(target, "other")
            controller = f"{controller} ({target})" if target in targets.TARGET_NAMES else controller
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, IndexError):
            controller = "unavailable"
        try:
            switches = handle_gyro.handle_switches(handle_gyro.DRIVER)
        except (OSError, RuntimeError):
            switches = {}
        sensors = {side: diagnostics.imu_state(handle_gyro.read_switch, switches[side])
                   if side in switches else "unavailable" for side in handle_gyro.SIDES}
        dsu = self.dsu.status()
        profile = self._active_profile()
        dsu_requested = profile.get("dsu", self.global_dsu) if profile is not None else self.global_dsu
        if dsu["running"]:
            dsu_state = "running, right gyro " + ("available" if dsu["rightAvailable"] else "unavailable")
        elif not self.dsu_supported or not self.modules["dsu"]:
            dsu_state = "unsupported" if not self.dsu_supported else "module disabled"
        elif not dsu["installed"]:
            dsu_state = "not installed"
        elif dsu_requested and self._dsu_blocked():
            dsu_state = "paused while native left gyro is selected"
        else:
            dsu_state = dsu["error"] or ("waiting to start" if self.dsu_enabled else "off")
        filter_state = "unsupported"
        if self.steam_filter is not None:
            try:
                _, ids = steam_controller_filter.read_entry(self.steam_filter.config.read_bytes())
                identifiers = {value.lower() for value in ids}
                filter_state = ", ".join(f"{value} {'present' if value in identifiers else 'absent'}"
                                         for value in steam_controller_filter.CONTROLLERS)
            except (OSError, ValueError):
                filter_state = "unverified"
            filter_state = ("enabled" if self.modules["filter"] else "disabled") + f" · {filter_state}"
        def read_optional(read):
            try:
                return read()
            except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError):
                return None

        model = Path("/sys/class/dmi/id")
        status = {
            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "os": next((line.split("=", 1)[1].strip('"') for line in
                        (diagnostics.read_hardware("/etc/os-release") or "").splitlines()
                        if line.startswith("PRETTY_NAME=")), None),
            "hardware": {name: diagnostics.read_hardware(model / name)
                         for name in ("product_name", "product_version", "bios_version")},
            "controller_firmware": {side: diagnostics.read_hardware(Path(switches[side]).with_name("firmware_version"))
                                    for side in switches},
            "packages": diagnostics.component_versions(),
            "modules": self.modules.copy(),
            "profiles": {"current_app_id": self.game_id, "active": self.profile_active,
                         "multiple_games": self.game_ambiguous, "status": self.profile_message,
                         "saved_count": len(self.profiles)},
            "cpu_profile": {**self.ogui.get("cpu", {}), "relay_failed": self.cpu_publish_failed,
                            "requested_boost": self._desired_cpu_boost(),
                            "global_boost_disabled": self.global_boost_disabled,
                            "live": read_optional(cpu_profile.read_cpu)},
            "ogui": {key: self.ogui.get(key) for key in ("state", "preferred", "temporary", "version")},
            "gyro": {"active_mode": self.mode, "global_mode": self.global_mode, "status": self.status,
                     "message": self.message, "needs_restore": (self.dir / handle_gyro.RECOVERY_NAME).exists()},
            "controller_batteries": read_optional(
                lambda: self._relay_api().read_controller_batteries(targets.composite_name())),
            "dsu": {**dsu, "requested": dsu_requested, "enabled": self.dsu_enabled, "port": self.dsu.address[1]},
            "buttons": {"mappings": self.buttons.copy(), "active": self.buttons_active, "message": self.button_message},
            "steam_filter": {"schedule_failed": self.filter_schedule_failed, "state": self._filter_status()},
            "fan": self.fan.status(),
            "vibration": {"hardware": read_optional(self.vibration.status), "global": self.global_vibration,
                          "profile_error": self.vibration_profile_failed},
            "fps_mouse": read_optional(self.fps_dpi.update),
            "rgb_driver": read_optional(self.rgb.status),
        }
        messages = self.diagnostic_messages.snapshot(
            getattr(decky, "DECKY_USER_HOME", ""), getattr(decky, "DECKY_USER", ""))
        return "\n".join((
            f"Legion Go 2 Controller {version} · Linux {platform.release()}",
            f"Virtual controller (InputPlumber): {controller}",
            f"Gyro switches: left {sensors['left']}, right {sensors['right']}",
            f"DSU: {dsu_state}",
            f"Steam filter (on disk): {filter_state}",
            f"Fan control: {self.fan.diagnostic_control()}",
            "",
            "Detailed state",
            json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Recent plugin messages (current session, up to 150)",
            *messages,
            "",
        ))

    async def save_diagnostic(self):
        report = await asyncio.to_thread(self._collect_diagnostic)
        code, output, _ = await ogui_bridge.run_in_session(
            getattr(decky, "DECKY_USER", ""), decky.DECKY_USER_HOME,
            "/usr/bin/python3", "-I", str(Path(diagnostics.__file__)), input_data=report.encode("utf-8"),
        )
        if code:
            raise RuntimeError("Could not save diagnostic report")
        return output.decode("utf-8").strip()

    async def get_controller_batteries(self):
        if self.closing or not self.has_root:
            return {}
        return await asyncio.to_thread(self._relay_api().read_controller_batteries, targets.composite_name())

    async def get_gyro_test(self):
        if self.closing:
            return None
        async with self.gyro_test_lock:
            if not self.modules["gyro"]:
                return None
            if self.gyro_reader is None:
                self.gyro_reader = self._relay_api().GyroReader(None, composite_name=targets.composite_name())
            return await asyncio.to_thread(self.gyro_reader.sample)

    async def get_rgb_status(self):
        return self.rgb.status()

    async def track_rgb_settings(self):
        return self.rgb.track() if self.modules["rgb"] else None

    async def track_steam_rgb_brightness(self, enabled, brightness):
        if self.modules["rgb"] and not self.closing and type(enabled) is bool and type(brightness) is int and 0 <= brightness <= 100:
            self.rgb.track_steam_brightness(enabled, brightness)

    async def set_rgb_settings(self, changes):
        if self.closing or not self.modules["rgb"] or not isinstance(changes, dict):
            return self.rgb.status(failed=True)
        limits = {"hue": 300, "brightness": 100, "speed": 100}
        for key, value in changes.items():
            if key == "enabled" and type(value) is bool:
                continue
            if key == "effect" and value in joystick_rgb.RGB_EFFECTS:
                continue
            if key in limits and type(value) is int and 0 <= value <= limits[key]:
                continue
            return self.rgb.status(failed=True)
        return self.rgb.change(changes)

    async def _ogui_call(self, action, *args):
        return await ogui_bridge.call(getattr(decky, "DECKY_USER", ""),
                                      decky.DECKY_USER_HOME, action, *args)

    async def _upgrade_ogui(self):
        try:
            self._cache_ogui(await self._ogui_call("upgrade"))
        except Exception as error:
            decky.logger.warning("Mise à jour de l’extension OGUI : %s", error)

    def _check_ogui_after_session_change(self):
        self.ogui_load_until = time.monotonic() + 15
        self.ogui_check_after = 0

    def _cache_ogui(self, status):
        self.ogui = status
        now = time.monotonic()
        if self.ogui_message == "restartRequested" and (status["state"] == "ready" or now >= self.ogui_load_until):
            self.ogui_message = ""
        # A newly started session may need a few checks before the extension responds.
        cpu = status.get("cpu", {})
        if status["state"] == "waiting" and now < self.ogui_load_until:
            self.ogui_check_after = min(now + 2, self.ogui_load_until)
        elif cpu.get("pending"):
            self.ogui_check_after = now + 1
        elif cpu.get("error"):
            self.ogui_check_after = now + 5
        else:
            self.ogui_check_after = float("inf")

    async def _refresh_ogui(self):
        try:
            status = await self._ogui_call("status")
        except Exception as error:
            decky.logger.warning("État de l’extension OGUI indisponible : %s", error)
            status = {"state": "unavailable", "preferred": ""}
        self._cache_ogui(status)

    async def install_ogui_extension(self):
        async with self.ogui_lock:
            if not (self.modules["controller"] or self.modules["cpu"]):
                return self._result()
            self.ogui_message = ""
            try:
                self._cache_ogui(await self._ogui_call("install"))
            except Exception as error:
                decky.logger.warning("Installation de l’extension OGUI : %s", error)
                self.ogui_message = "installFailed"
        return self._result()

    async def restart_steam(self):
        async with self.ogui_lock:
            try:
                if self._filter_status() == "pending":
                    if not await self._schedule_filter():
                        return self._result()
                    await self._ogui_call("restart_steam", "controller_filter")
                else:
                    await self._ogui_call("restart_steam")
                self._check_ogui_after_session_change()
                self.ogui_message = "restartRequested"
            except Exception as error:
                decky.logger.warning("Relance de Steam : %s", error)
                self.ogui_message = "restartFailed"
        return self._result()

    async def set_controller(self, target):
        async with self.lock, self.ogui_lock:
            if not self.modules["controller"] or self.profile_active or self.game_ambiguous:
                return self._result()
            self.ogui_message = ""
            try:
                if not isinstance(target, str) or target not in ogui_bridge.TARGETS:
                    return self._result()
                reply = await self._ogui_call("select", target)
                match reply["result"]:
                    case "saved":
                        for _ in range(8):
                            if await self._refresh_target() and self.target == target:
                                break
                            await asyncio.sleep(0.35)
                        else:
                            self.ogui_message = "controllerSavedUnverified"
                    case "device_missing":
                        self.ogui_message = "controllerDeviceMissing"
                    case "game_override":
                        self.ogui_message = "controllerGameOverride"
                    case _:
                        self.ogui_message = "controllerSaveFailed"
            except Exception as error:
                decky.logger.warning("Changement de manette OGUI : %s", error)
                self.ogui_message = "controllerUnconfirmed"
            await self._refresh_ogui()
        return self._result()

    def _relay_api(self):
        if self.relay_module is None:
            self.relay_module = _load_sibling("relay")
        return self.relay_module

    def _read_target(self):
        try:
            with closing(self._relay_api().SD()) as bus:
                return targets.current(bus)
        except (ImportError, AttributeError, OSError, RuntimeError, ValueError):
            return targets.current()

    async def _refresh_target(self):
        try:
            self.target, self.target_name = await asyncio.to_thread(self._read_target)
            return True
        except Exception:
            self.target_name = ""
            return False

    def _suspend_xbox(self):
        self.status = "suspended"
        self.message = "xboxUnavailable"

    def _apply_gyro_filter(self, mode):
        with self.gyro_filter_lock:
            if self.closing:
                mode = "native"
            # Recover a D-Bus filter left by the previous test build before using sysfs.
            if native_gyro.JOURNAL.is_file():
                native_gyro.NativeGyro(self._relay_api()).restore()
            if self.gyro_filter is None:
                recovery = self.dir / handle_gyro.RECOVERY_NAME
                if mode == "native" and not (recovery.is_file() or handle_gyro.JOURNAL.is_file()):
                    return
                self.gyro_filter = handle_gyro.HandleGyro(
                    self._relay_api().atomic_json, suspend_offset=joystick_rgb.suspend_offset,
                    suspend_threshold=joystick_rgb.SUSPEND_THRESHOLD_SECONDS, recovery=recovery)
            self.gyro_filter.apply(mode, cancel_deferred=not self.closing)

    async def _refresh_gyro(self):
        if not self.has_root:
            return
        applied = self.mode if self.modules["gyro"] and self.target != "xbox-elite" else "native"
        try:
            await asyncio.to_thread(self._apply_gyro_filter, applied)
        except handle_gyro.HandlesUnavailable:
            self.status, self.message = "waiting", "waitingForGyroControllers"
            return
        except Exception as error:
            if self.message != "filterFailed":
                decky.logger.warning("Sélection des capteurs Legion Go 2 : %s", error)
            self.status, self.message = "error", "filterFailed"
            return
        if applied == "native":
            self._idle_status()
        else:
            self.status, self.message = "active", f"{applied}Active"

    def _idle_status(self):
        if self.mode == "native":
            self.status = "native"
            self.message = "nativeRestored"
        else:
            self._suspend_xbox()

    async def _start(self):
        if self.closing or not self.modules["buttons"] or not self.buttons or (self.proc is not None and self.proc.returncode is None):
            return
        if not self.has_root:
            raise RuntimeError("Decky doit exécuter ce plugin avec les droits root.")
        # Native mode only maintains button mappings. It has no HID or motion-event loop.
        args = ["/usr/bin/python3", "-u", str(self.relay), "native", "--seconds", "0",
                "--routing", "profile", "--decky-parent", str(os.getpid())]
        for button, key in self.buttons.items():
            args.extend((f"--{button}-key", key))
        self.button_message = ""
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.STDOUT)
        self.proc = proc
        self.stopping_proc = None
        self.reader = asyncio.create_task(self._read(proc))

    async def _open_steam_keyboard(self):
        try:
            await self._ogui_call("open_steam_keyboard")
        except Exception as error:
            decky.logger.warning("Clavier Steam : %s", error)

    async def _read(self, proc):
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            msg = line.decode(errors="replace").strip()
            if msg != "OPEN STEAM KEYBOARD":
                decky.logger.info(msg)
            if self.proc is not proc:
                continue
            if msg == "BUTTONS ACTIVE":
                self.buttons_active = True
                self.button_message = ""
            elif msg == "OPEN STEAM KEYBOARD" and not self.closing and self.stopping_proc is not proc:
                if self.keyboard_request is None or self.keyboard_request.done():
                    self.keyboard_request = asyncio.create_task(self._open_steam_keyboard())
            elif msg.startswith(("Erreur", "ATTENTION")):
                self.button_message = "restoreFailed" if msg.startswith("ATTENTION") else "buttonsFailed"
        await proc.wait()
        if self.proc is proc:
            self.buttons_active = False

    async def _return_native(self):
        if os.geteuid() != 0:
            raise RuntimeError("Droits root manquants dans Decky. Réinstaller le plugin puis redémarrer Decky.")
        proc = await asyncio.create_subprocess_exec("/usr/bin/python3","-u",str(self.relay),"native",
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
        try:
            out,_ = await asyncio.wait_for(proc.communicate(),timeout=15)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("Délai de restauration dépassé.")
        if proc.returncode:
            raise RuntimeError(out.decode(errors="replace").strip() or "Restauration impossible")
        if out:
            decky.logger.info(out.decode(errors="replace").strip())

    async def _stop(self):
        proc = self.proc
        self._terminate_relay()
        if proc is not None and proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(),timeout=12)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        if self.reader:
            try:
                await asyncio.wait_for(self.reader,timeout=2)
            except (asyncio.TimeoutError,asyncio.CancelledError):
                pass
        self.proc = self.reader = None
        self.stopping_proc = None
        self.buttons_active = False
        if self.keyboard_request is not None:
            await asyncio.gather(self.keyboard_request, return_exceptions=True)
            self.keyboard_request = None
        await self._return_native()

    def _terminate_relay(self):
        self.stopping_proc = self.proc
        if self.keyboard_request is not None:
            self.keyboard_request.cancel()
        if self.proc is not None and self.proc.returncode is None:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass

    async def set_mode(self, mode):
        if not isinstance(mode, str) or mode not in MODES:
            return self._result()
        async with self.lock:
            if not self.modules["gyro"] or self.profile_active or self.game_ambiguous:
                return self._result()
            try:
                self.mode = mode
                self.global_mode = mode
                self._save()
                await self._refresh_gyro()
                await self._sync_dsu()
            except Exception as e:
                decky.logger.warning("Changement de source gyro : %s", e)
                self.status = "error"
                self.message = "filterFailed"
        return self._result()

    async def set_button(self, button, key):
        if not isinstance(button, str) or not isinstance(key, str):
            return self._result()
        if button not in button_keys.BUTTON_SOURCES or (key != "default" and key not in button_keys.ACTIONS):
            return self._result()
        async with self.lock:
            if not self.modules["buttons"] or self.profile_active or self.game_ambiguous:
                return self._result()
            if self.buttons.get(button, "default") == key:
                return self._result()
            try:
                await self._stop()
                previous = self.global_buttons
                updated = self.buttons.copy()
                if key == "default":
                    updated.pop(button, None)
                else:
                    updated[button] = key
                self.global_buttons = updated
                try:
                    self._save()
                except OSError:
                    self.global_buttons = previous
                    await self._start()
                    raise
                self.buttons = updated.copy()
                self.button_message = ""
                await self._start()
            except Exception as e:
                decky.logger.warning("Affectation des boutons : %s", e)
                self.button_message = "buttonsFailed"
        return self._result()

    async def _supervise(self):
        while not self.closing:
            try:
                await asyncio.wait_for(self.reconnect.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass
            self.reconnect.clear()
            async with self.lock:
                if self.closing:
                    continue
                if self.cpu_publish_failed and time.monotonic() >= self.cpu_retry_after:
                    await self._sync_cpu()
                settling = (self.proc is not None or self.scoped_controller or self.ogui.get("temporary")
                            or (self.dir / handle_gyro.RECOVERY_NAME).is_file()
                            or handle_gyro.JOURNAL.is_file())
                if not settling and not any(self.modules[name] for name in ("controller", "gyro", "dsu", "buttons", "profiles")):
                    await self._sync_vibration()
                    continue
                if not await self._refresh_target():
                    await self._sync_dsu()
                    await self._sync_vibration()
                    continue
                await self._sync_game_profile()
                await self._refresh_gyro()
                running = self.proc is not None and self.proc.returncode is None
                try:
                    if not running and self.buttons:
                        await self._start()
                except Exception as e:
                    decky.logger.warning("Affectation des boutons : %s", e)
                    self.button_message = "buttonsFailed"

    async def _unload(self):
        self.closing = True
        if hasattr(self, "diagnostic_messages"):
            self.diagnostic_logger.removeHandler(self.diagnostic_messages)
        if hasattr(self, "dsu"):
            self.dsu.retiring = True
        if hasattr(self, "vibration"):
            self.vibration.retiring = True
        # Submit the handoffs before yielding. Decky can stall this event loop on socket EOF.
        user = getattr(decky, "DECKY_USER", "")
        home = decky.DECKY_USER_HOME
        submit = asyncio.get_running_loop().run_in_executor
        handoffs = {"Vérification de la désinstallation OGUI":
                    submit(None, ogui_bridge.schedule_removal, user, home)}
        cpu_handoff = (asyncio.create_task(self._ogui_call("clear_cpu_policy", str(os.getpid()), self.cpu_owner))
                       if getattr(self, "cpu_policy", None) is not None else None)
        if hasattr(self, "dsu"):
            handoffs["Arrêt du serveur DSU"] = submit(None, self.dsu.close)
            if self.dsu.installed:
                handoffs["Nettoyage de l’installation DSU"] = submit(None, self.dsu.schedule_uninstall_cleanup)
        if getattr(getattr(self, "rgb", None), "steam_supported", False):
            handoffs["Retrait du filtre des manettes Steam"] = submit(
                None, partial(ogui_bridge.schedule_steam_filter, user, home, remove=True))
        if getattr(self, "has_root", False):
            handoffs["Restauration différée des capteurs"] = submit(
                None, handle_gyro.HandleGyro(None, recovery=self.dir / handle_gyro.RECOVERY_NAME).schedule_restore)
            if self.vibration_in_flight or self.vibration.journal.is_file():
                handoffs["Restauration des vibrations globales"] = submit(None, self.vibration.schedule_restore)
        power_button_watch = getattr(self, "power_button_watch", None)
        if power_button_watch is not None:
            power_button_watch.cancel()
        # Stop accepting presses from the old worker even if Decky stalls during unload.
        self._terminate_relay()
        results = await asyncio.gather(*handoffs.values(), return_exceptions=True)
        for label, result in zip(handoffs, results):
            if isinstance(result, Exception):
                decky.logger.warning("%s : %s", label, result)
        if cpu_handoff is not None:
            result, = await asyncio.gather(cpu_handoff, return_exceptions=True)
            if isinstance(result, Exception):
                decky.logger.warning("Restitution du Boost CPU à OGUI : %s", result)
        if power_button_watch is not None:
            await asyncio.gather(power_button_watch, return_exceptions=True)
        fan_watch = getattr(self, "fan_watch", None)
        if fan_watch is not None:
            fan_watch.cancel()
        try:
            if hasattr(self, "fan"):
                await asyncio.to_thread(self.fan.close)
            if fan_watch is not None:
                await fan_watch
        except asyncio.CancelledError:
            pass
        except Exception as error:
            decky.logger.warning("Fan monitor stopped unexpectedly: %s", error)
        rgb_watch = getattr(self, "rgb_watch", None)
        if rgb_watch:
            rgb_watch.cancel()
            try:
                await rgb_watch
            except asyncio.CancelledError:
                pass
        try:
            self.rgb.restore()
        except OSError as error:
            decky.logger.warning("Restauration des anneaux RGB : %s", error)
        if self.watch:
            self.watch.cancel()
            try:
                await self.watch
            except asyncio.CancelledError:
                pass
        async with self.lock:
            try:
                await self._stop()
            except Exception as e:
                decky.logger.error("Restauration gyro : " + str(e))
