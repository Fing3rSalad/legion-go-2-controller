"""Decky backend for native gyro filtering and Legion Go 2 settings."""
import asyncio
from contextlib import closing
from datetime import datetime
import json
import os
import platform
import subprocess
import sys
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


plugin_unload = _load_sibling("plugin_unload")
event_supervisor = _load_sibling("event_supervisor")
system_events = _load_sibling("system_events")
targets = _load_sibling("targets")
button_keys = _load_sibling("button_keys")
ogui_bridge = _load_sibling("ogui_bridge")
joystick_rgb = _load_sibling("joystick_rgb")
fan_logic = _load_sibling("fan_logic")
fan_control = _load_sibling("fan_control")
vibration = _load_sibling("vibration")
overlay_supervisor = _load_sibling("overlay_supervisor")
game_profiles = _load_sibling("game_profiles")
cpu_profile = _load_sibling("cpu_profile")
gyro_dsu = _load_sibling("gyro_dsu")
detached_gyro = _load_sibling("detached_gyro")
native_gyro = _load_sibling("native_gyro")
handle_gyro = _load_sibling("handle_gyro")
steam_controller_filter = _load_sibling("steam_controller_filter")
power_button = _load_sibling("power_button")
diagnostics = _load_sibling("diagnostics")

_BATTERY_CHARGE_TYPES = Path("/sys/class/power_supply/BAT0/charge_types")
_BATTERY_PRODUCT_VERSION = Path("/sys/class/dmi/id/product_version")

MODES = game_profiles.MODES
MODULES = ("controller", "gyro", "dsu", "buttons", "vibration", "fps", "rgb", "fan", "filter", "overlayGuard", "profiles", "cpu")


class Plugin(event_supervisor.EventSupervisor):
    # Reuse the same module instances for callbacks and Decky methods.
    _system_events = system_events
    _power_button = power_button
    _ogui_bridge = ogui_bridge
    _joystick_rgb = joystick_rgb
    _vibration = vibration
    _handle_gyro = handle_gyro

    async def _main(self):
        plugin_unload.guard_decky_eof()
        self.dir = Path(decky.DECKY_PLUGIN_SETTINGS_DIR)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pref = self.dir / "gyro-selector.json"
        self.direct = targets.DirectController(getattr(decky, "DECKY_USER_HOME", ""))
        self.direct_preferred = ""
        self.direct_boost = cpu_profile.DirectBoost(self.dir)
        self.portal_session = self.dir / "ogui-session.json"
        self.portal = targets.portal_enabled(self.direct.home)
        if self.portal is not None:
            # The portal changes the next boot. Keep routing this session as
            # before, even when Decky reloads while a reboot is pending.
            self.direct.session_disabled = not self.portal
            try:
                saved = json.loads(self.portal_session.read_text())
                if (saved["boot"] == cpu_profile.BOOT_ID.read_text().strip()
                        and type(saved["disabled"]) is bool):
                    self.direct.session_disabled = saved["disabled"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        self.diagnostic_logger = getattr(decky.logger, "logger", decky.logger)
        if hasattr(self, "diagnostic_messages"):
            self.diagnostic_logger.removeHandler(self.diagnostic_messages)
        self.diagnostic_messages = diagnostics.RecentMessages()
        self.trace = diagnostics.SessionTrace()
        self.diagnostic_logger.addHandler(self.diagnostic_messages)
        self.relay_module = None
        self.gyro_reader = None
        self.gyro_test_lock = asyncio.Lock()
        self.gyro_filter = None
        self.detached = None
        self.gyro_retry = None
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
        self.cpu_resume_pending = False
        self.global_boost_disabled = False
        self.modules = dict.fromkeys(MODULES, True)
        self.overlay = overlay_supervisor.OverlaySupervisor(
            self._notify_panel, lambda: self._input_changed("overlay_resume_expiry"))
        self.overlay_supported = targets.composite_name() == "Lenovo Legion Go 2"
        self.rgb = await asyncio.to_thread(joystick_rgb.JoystickRgb, logger=decky.logger,
                                           cache_path=self.dir / "rgb-brightness.json")
        self.dsu = gyro_dsu.GyroDsu(self.dir / "gyro-dsu-installed", decky.logger)
        self.dsu_supported = self.rgb.steam_supported or targets.composite_name() == "Lenovo Legion Go"
        self.global_dsu = False
        self.dsu_enabled = False
        self.vibration = vibration.Vibration(decky.logger, journal=self.dir / "vibration-profile.json")
        self.fps_dpi = vibration.FpsDpi(decky.logger, self.vibration.lock)
        self.applied_vibration = None
        self.vibration_device = None
        self.vibration_revision = 0
        self.vibration_events = None
        self.vibration_retry = None
        self.vibration_changed = asyncio.Event()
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
            if s.get("directController") in targets.DIRECT_TARGETS:
                self.direct_preferred = s["directController"]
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
        self.controller_fallback = ""
        self.pending_restore_target = ""
        self.controller_events = None
        self.controller_recovery = None
        self.controller_blocked = None
        self.controller_retry_at = 0
        self.ogui_lock = asyncio.Lock()
        self.ogui = {"state": "checking", "preferred": ""}
        self.ogui_check_after = 0
        self.ogui_load_until = time.monotonic() + 15
        self.ogui_suspend_offset = joystick_rgb.suspend_offset()
        self.ogui_message = ""
        self.reconnect = asyncio.Event()
        self.resumed = asyncio.Event()
        self.bus_watch = None
        self.dsu_reader = None
        self.recovery_timer = None
        self.input_retries = 0
        self.panel_dirty = False
        self.panel_notification = None
        self.fan_notification = None
        self.status = "native" if self.mode == "native" else "waiting"
        self.message = "nativeActive" if self.mode == "native" else "inputConnecting"
        self.closing = False
        self.system_stopping = False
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
        if self.has_root and vibration.supports_events():
            self.vibration_events = asyncio.create_task(self._watch_vibration())
        await self._sync_vibration({})
        await self._sync_cpu()
        self._start_event_watchers()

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
                       "directController": self.direct_preferred,
                       "disableCpuBoost": self.global_boost_disabled}, f)
        os.replace(tmp,self.pref)

    def _result(self):
        return {"oguiEnabled": self.portal,
                "oguiReboot": self.portal is not None and self.portal == self.direct.session_disabled,
                "modules": self.modules.copy(), "moduleAvailable": {
                    "dsu": self.dsu_supported, "fan": self.fan.model_supported, "filter": self.steam_filter is not None,
                    "overlayGuard": self.overlay_supported, "cpu": self.has_root},
                "overlayAvailable": self._overlay_available(),
                "overlayState": self.overlay.state,
                "mode": self.mode, "state": self.status, "message": self.message,
                "target": self.target, "targetName": self.target_name,
                "buttons": self.buttons, "buttonsActive": self.buttons_active,
                "buttonMessage": self.button_message, "ogui": self.ogui,
                "oguiMessage": self.ogui_message, "gameId": self.game_id, "gameName": self.game_name,
                "gameAmbiguous": self.game_ambiguous,
                "gameProfile": self.profiles.get(self.game_id), "profileEnabled": self.profile_active,
                "profileMessage": self.profile_message,
                "cpuProfile": {**self.ogui.get("cpu", {}), "disabled": self._desired_cpu_boost() is False,
                               "scope": self._cpu_scope(), "available": self.has_root and (self.ogui["state"] != "direct" or cpu_profile.BOOST.is_file()),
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
            if name == "overlayGuard":
                await self._sync_overlay()
            elif name == "fan":
                await asyncio.to_thread(self.fan.set_module_enabled, enabled)
                self.fan_changed.set()
            elif name == "rgb":
                if enabled:
                    await self.rgb.restart_tracking()
                    self.rgb_watch = asyncio.create_task(self.rgb.watch(self._emit_rgb))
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
                    self._cancel_game_exit()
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
                self._input_changed()
        return self._result()

    def _active_profile(self):
        selected = self.profiles.get(self.game_id) if self.modules["profiles"] else None
        return selected if selected is not None and selected.get("enabled", True) else None

    def _overlay_scope(self):
        profile = self._active_profile()
        if (self.overlay_supported and self.modules["overlayGuard"] and self.modules["controller"]
                and not self.closing and not self.game_ambiguous and profile
                and profile["controller"] in overlay_supervisor.TARGETS):
            return profile
        return None

    def _overlay_available(self):
        profile = self._overlay_scope()
        # A failed target read clears the name but can retain the previous ID.
        return bool(profile and self.profile_active and self.target_name and self.ogui["state"] in ("ready", "direct")
                    and self.target == profile["controller"])

    async def _sync_overlay(self, *, restart=False):
        profile = self._overlay_scope()
        # The worker also verifies the live composite and target on every route change.
        opted = profile and profile.get("overlayGuard") is True
        self.overlay.check_scope(self.game_id if opted else None, profile["controller"] if opted else None)
        game = self.game_id if opted and self._overlay_available() else None
        # OGUI's wall-clock heartbeat expires during sleep. Keep only the
        # existing worker for a confirmed matching device and opted-in game.
        if (not game and opted and not restart and self.profile_active and self.target_name
                and self.target == profile["controller"] and self.ogui["state"] in ("waiting", "unavailable")
                and self.overlay.retain(self.game_id, self.target)):
            return
        if self.overlay.game and not game:
            decky.logger.info("Overlay guard scope ended opted=%s active=%s target=%s expected=%s ogui=%s",
                              bool(opted), self.profile_active, self.target if self.target_name else "unknown",
                              profile["controller"] if profile else None, self.ogui["state"])
        await self.overlay.sync(game, restart=restart)

    async def restart_overlay(self, app_id):
        async with self.lock:
            if (self._overlay_available() and game_profiles.app_id(app_id) == self.game_id
                    and self.overlay.state in ("error", "offline")):
                await self._sync_overlay(restart=True)
        return self._result()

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
            self._detach_dsu()
            await asyncio.to_thread(self.dsu.sync, self.dsu_enabled, force=force)
            if not self.closing and self.dsu.status_fd is not None:
                self.dsu_reader = self.dsu.status_fd
                asyncio.get_running_loop().add_reader(self.dsu_reader, self._dsu_changed)
            self.trace.record("dsu", changes_only=True, requested=desired, enabled=self.dsu_enabled,
                              running=self.dsu.running, blocked=self._dsu_blocked())
            if self.dsu_enabled and not self.dsu.running:
                self._retry_after(5)

    def _detach_dsu(self):
        if self.dsu_reader is not None:
            asyncio.get_running_loop().remove_reader(self.dsu_reader)
            self.dsu_reader = None

    def _dsu_changed(self):
        if self.dsu_reader is None:
            return
        if not self.dsu.read_event():
            self._detach_dsu()
            self._retry_after(.25)
        self._notify_panel()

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

    def _cancel_game_exit(self):
        if getattr(self, "game_exit", None):
            self.game_exit.cancel()
            self.game_exit = None

    async def _watch_game_exit(self, game, token):
        try:
            home = Path(decky.DECKY_USER_HOME)
            await game_profiles.wait_for_exit(home / ".local/share/Steam/logs/gameprocess_log.txt",
                                              int(game), home.stat().st_uid)
            if not self.closing and self.game_id == game:
                decky.logger.info("Steam removed %s", game)
                await decky.emit("game_removed", int(game), token)
        except Exception as error:
            decky.logger.debug("Steam exit watch unavailable: %s", error)

    async def set_active_game(self, app_id, name, ambiguous=False, token=None, reason="legacy"):
        received = time.monotonic()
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
            self._cancel_game_exit()
            if game and type(token) is int and hasattr(decky, "emit"):
                self.game_exit = asyncio.create_task(self._watch_game_exit(game, token))
            if changed:
                source = reason if reason in ("lifetime", "store", "removed") else "legacy"
                self.trace.record("steam", source=source, game=game, ambiguous=self.game_ambiguous)
                decky.logger.info("Game %s via %s | lock %.0f ms", game, source,
                                  (time.monotonic() - received) * 1000)
                await self._sync_game_profile(force=True)
                decky.logger.info("Game %s | target %s | inputs %.0f ms", game, self.target,
                                  (time.monotonic() - received) * 1000)
            await self._sync_cpu()
            self._input_changed("steam")
            self._notify_panel()
        return self._result()

    async def update_game_profile(self, app_id, field, value):
        game = game_profiles.app_id(app_id)
        async with self.lock:
            if self.closing or not self.modules["profiles"] or not game or game != self.game_id or not isinstance(field, str):
                return self._result()
            settings = self.profiles.get(game)
            if settings is None or not settings.get("enabled", True):
                return self._result()
            if field == "overlayGuard":
                if type(value) is bool and self._overlay_available():
                    self._store_game_profile(game, {**settings, field: value})
                    await self._sync_overlay()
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
                    if field in ("controller", "mode"):
                        self._input_changed()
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
                    or (self.ogui["state"] == "direct" and not cpu_profile.BOOST.is_file())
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
        if self.ogui["state"] == "direct":
            requested = None
            try:
                requested = self._desired_cpu_boost()
                if requested is not None and not cpu_profile.BOOST.is_file() and not self.direct_boost.journal.exists():
                    self.cpu_publish_failed = False
                    self.trace.record("boost.direct", changes_only=True, requested=requested, result="unavailable")
                    return
                await asyncio.to_thread(self.direct_boost.sync, requested)
                self.trace.record("boost.direct", changes_only=True, requested=requested, result="ok")
                self.cpu_publish_failed = False
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                self.cpu_publish_failed = True
                self.cpu_retry_after = time.monotonic() + 15
                self._retry_after(15)
                self.trace.record("boost.direct", requested=requested, result=type(error).__name__)
                decky.logger.warning("Boost CPU direct : %s", error)
            return
        games = {}
        # OGUI can still report the previous game for several seconds after
        # Steam removes it. Only authorize the override while both agree.
        profile = self._active_profile()
        if self.modules["cpu"] and not self.game_ambiguous and profile and "cpu" in profile:
            games[self.game_id] = profile["cpu"]["boost"]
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
            self._retry_after(15)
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
                controller = self.target if (self.modules["controller"] and self.ogui["state"] in ("ready", "direct")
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
            self._input_changed()
        return self._result()

    async def _sync_direct_target(self, controller):
        """A game never changes the saved global choice or OGUI's preferences."""
        expected = None
        try:
            if self.modules["controller"]:
                fallback = self.controller_fallback or self.direct_preferred
                expected = controller or fallback
                self.trace.record("target.expected", target=expected, backend="direct")
                before = await asyncio.to_thread(self.direct.select, expected)
                self.controller_fallback = (fallback or before) if controller else ""
            else:
                await asyncio.to_thread(self.direct.restore)
                self.controller_fallback = ""
            self.scoped_controller = controller
            self.ogui["temporary"] = controller
            self.profile_message = ""
            self.controller_retry_at = 0
        except Exception as error:
            self.trace.record("target.unconfirmed", backend="direct", error=type(error).__name__)
            decky.logger.warning("InputPlumber profile: %s", error)
            self.profile_message = "directControllerFailed"
            self.controller_retry_at = time.monotonic() + 8
        refreshed = await self._refresh_target()
        if expected and not self.profile_message:
            confirmed = refreshed and self.target == expected
            self.trace.record("target.confirmed" if confirmed else "target.unconfirmed",
                              backend="direct", target=self.target if refreshed else None)

    async def _sync_game_profile(self, force=False, recover=False, *, sync_vibration=True):
        """Switch effective inputs without writing the global settings."""
        selected = self._active_profile()
        active = selected is not None
        # Drop a stale scope before applying another game's settings. During a
        # target switch leave the live route to the worker until OGUI returns.
        if self.overlay.game and (self.overlay.game != self.game_id or not active
                                  or not self.modules["controller"] or not selected.get("overlayGuard")):
            decky.logger.info("Overlay guard profile changed game=%s active=%s", self.game_id, active)
            self.overlay.check_scope(None, None)
            await self.overlay.sync(None)
        if sync_vibration:
            await self._sync_vibration(selected.get("vibration", {}) if active else {})
        mode = (selected["mode"] if active else self.global_mode) if self.modules["gyro"] else "native"
        buttons = (selected["buttons"] if active else self.global_buttons) if self.modules["buttons"] else {}
        controller = selected["controller"] if active and self.modules["controller"] else ""
        if force:
            self.controller_blocked = None
            self.pending_restore_target = ""
            self.profile_message = ""
            self.controller_retry_at = 0
        # Reuse the target already read by the supervisor. Never reissue a
        # controller request just because InputPlumber confirmed it late.
        if (not controller and self.pending_restore_target and self.target == self.pending_restore_target
                and self.profile_message == "controllerSavedUnverified"):
            self.trace.record("target.confirmed_late")
            self.profile_message = ""
            self.pending_restore_target = ""
        scope_changed = active != self.profile_active
        inputs_changed = scope_changed or mode != self.mode or buttons != self.buttons
        controller_needed = ((controller and controller != self.scoped_controller)
                             or (not controller and (self.scoped_controller or self.ogui.get("temporary"))))
        direct = self.ogui["state"] == "direct"
        if not direct and controller and controller == self.scoped_controller:
            if self.target == controller and self.profile_message == "controllerSavedUnverified":
                self.profile_message = ""
            elif self.target and self.target != controller and time.monotonic() >= self.controller_retry_at:
                # OGUI owns reloads for this scope. Don't bounce the virtual device if another setting wins.
                self.profile_message = "controllerSavedUnverified"
        if direct:
            expected = controller or self.direct_preferred or self.controller_fallback
            # InputPlumber can recreate the composite with its default Xbox target.
            controller_needed = (controller != self.scoped_controller or
                                 # Retry a failed layout even if the gamepad alone appeared late.
                                 (self.modules["controller"] and expected and
                                  (self.target != expected or self.profile_message == "directControllerFailed")) or
                                 (not self.modules["controller"] and self.direct.original is not None))
            if force:
                self.controller_retry_at = 0
        switch_controller = (controller != self.controller_blocked and
                             (recover or (controller_needed and time.monotonic() >= self.controller_retry_at)))
        if not inputs_changed and not switch_controller:
            await self._sync_overlay()
            await self._sync_dsu()
            return
        self.trace.record("profile", scope="game" if active else "global",
                          gyro=mode, buttons=len(buttons), controller=controller or "global")
        try:
            if switch_controller and direct:
                if self.proc is not None and buttons != self.buttons:
                    await self._stop()
                async with self.ogui_lock:
                    await self._sync_direct_target(controller)
            elif switch_controller:
                self.controller_retry_at = time.monotonic() + 8
                async with self.ogui_lock:
                    if not recover:
                        await self._refresh_ogui()
                    if self.ogui["state"] != "ready":
                        self.profile_message = "profileControllerUnavailable"
                        switch_controller = False
                    else:
                        target = controller or self.ogui.get("preferred") or self.controller_fallback
                        # The button relay follows the composite, not its virtual
                        # gamepad. Keep listening while OGUI replaces the overlay.
                        if self.proc is not None and target != self.target and buttons != self.buttons:
                            await self._stop()
                        try:
                            fallback = self.controller_fallback or self.target
                            reply = await self._ogui_call("temporary", controller, str(os.getpid()), fallback)
                            result = reply["result"]
                            self.trace.record("ogui.temporary", result=result if result in
                                              ("saved", "game_override") else "failed")
                            if reply["result"] == "saved":
                                self.controller_fallback = fallback if controller else ""
                                self.scoped_controller = controller
                                self.ogui = {**self.ogui, "temporary": controller}
                                self.profile_message = ""
                                self.pending_restore_target = ""
                                expected = controller or reply.get("expected") or target
                                self.trace.record("target.expected",
                                                  target=expected if expected in targets.TARGET_NAMES else "other")
                                for _ in range(8):
                                    if await self._refresh_target() and self.target == expected:
                                        self.trace.record("target.confirmed")
                                        break
                                    await asyncio.sleep(.35)
                                else:
                                    self.trace.record("target.unconfirmed")
                                    self.profile_message = "controllerSavedUnverified"
                                    if not controller:
                                        self.pending_restore_target = expected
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
            await self._sync_overlay()
            await self._sync_dsu()

    async def _retry_global_vibration(self):
        # One bounded sequence per failed restore. Never replay a previous game's settings.
        try:
            for delay in (2, 5, 10):
                await asyncio.sleep(delay)
                async with self.lock:
                    if (self.closing or not self.modules["vibration"]
                            or (self._active_profile() or {}).get("vibration")):
                        return
                    confirmed = await self._sync_vibration({}, force=True, retry=True)
                    if confirmed is not False:
                        return
        finally:
            if self.vibration_retry is asyncio.current_task():
                self.vibration_retry = None

    async def _sync_vibration(self, desired=None, *, force=False, retry=False):
        if not retry and self.vibration_retry is not None:
            self.vibration_retry.cancel()
            self.vibration_retry = None
        if self.closing or not self.has_root:
            return
        if not self.modules["vibration"]:
            self.applied_vibration = None
            if self.vibration.journal.is_file():
                await asyncio.to_thread(self.vibration.apply_profile, {})
            return
        if desired is None:
            profile = self._active_profile() or {}
            desired = profile.get("vibration", {})
        device = self.vibration.device()
        replaced = device != self.vibration_device
        self.vibration_device = device
        if not force and not replaced and self.applied_vibration == desired:
            return
        if replaced or force:
            self.vibration_revision += 1
        failed = self.vibration_profile_failed
        self.vibration_in_flight = bool(desired)
        try:
            confirmed = await asyncio.to_thread(self.vibration.apply_profile, desired,
                                                global_settings=self.global_vibration)
            self.applied_vibration = desired.copy() if confirmed else None
            if confirmed is False and not desired and not retry and not self.closing:
                self.vibration_retry = asyncio.create_task(self._retry_global_vibration())
            self.vibration_profile_failed = confirmed is False and device is not None
            if failed != self.vibration_profile_failed:
                self.vibration_revision += 1
            return confirmed
        finally:
            self.vibration_in_flight = False

    async def plugin_release(self, confirmed=""):
        # Keep network and Downloads access under the session account.
        session = ogui_bridge._session_user(getattr(decky, "DECKY_USER", ""), decky.DECKY_USER_HOME)
        script = Path(__file__).with_name("plugin_update.py").read_text(encoding="utf-8")
        output = await asyncio.to_thread(
            subprocess.check_output,
            ["/usr/bin/python3", "-I", "-c", script, decky.DECKY_PLUGIN_VERSION, confirmed],
            timeout=145, **session)
        return json.loads(output)

    async def get_panel_status(self):
        async with self.lock:
            return self._result()

    async def get_status(self, refresh_ogui=False):
        if refresh_ogui is True:
            self.portal = targets.portal_enabled(self.direct.home)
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
        result = self._result()
        if needs_ogui and self.ogui_check_after != float("inf"):
            result["retryOguiMs"] = max(100, round((self.ogui_check_after - time.monotonic()) * 1000))
        return result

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
        sensors = {side: diagnostics.imu_state(handle_gyro.read_switch, switches[side],
                                               handle_gyro.HandlesInitializing)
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
            "backend_python": platform.python_version(),
            "backend_root": self.has_root,
            "overlay_guard": {"requested": bool(profile and profile.get("overlayGuard")),
                              "available": self._overlay_available(), "state": self.overlay.state,
                              "target": self.overlay.live_target},
            "controller": {"mode": self.ogui["state"], "selected": self.ogui.get("preferred"),
                           "profile": profile.get("controller") if profile else None,
                           "effective": controller, "error": self.ogui_message},

            "modules": self.modules.copy(),
            "profiles": {"current_app_id": self.game_id, "active": self.profile_active,
                         "multiple_games": self.game_ambiguous, "status": self.profile_message,
                         "saved_count": len(self.profiles)},
            "cpu_profile": {"direct_boost": read_optional(self.direct_boost.read) if self.ogui["state"] == "direct" else None,
                            **self.ogui.get("cpu", {}), "relay_failed": self.cpu_publish_failed,
                            "requested_boost": self._desired_cpu_boost(),
                            "global_boost_disabled": self.global_boost_disabled,
                            "live": read_optional(cpu_profile.read_cpu) if self.ogui["state"] != "direct" else None},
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
            "Session counters and recent transitions (monotonic ms since plugin startup)",
            json.dumps(self.trace.snapshot(), ensure_ascii=False, indent=2),
            "",
            "Detailed state",
            json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Recent plugin messages (current session, up to 150)",
            *messages,
            "",
        ))

    async def save_diagnostic(self):
        report = await self.rgb.run_io(self._collect_diagnostic)
        code, output, _ = await ogui_bridge.run_in_session(
            getattr(decky, "DECKY_USER", ""), decky.DECKY_USER_HOME,
            "/usr/bin/python3", "-I", str(Path(diagnostics.__file__)), "--export", input_data=report.encode("utf-8"),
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
        return await self.rgb.run_io(self.rgb.status)

    async def track_rgb_settings(self):
        return await self.rgb.run_io(self.rgb.track) if self.modules["rgb"] else None

    async def rgb_resume(self):
        if self.modules["rgb"] and not self.closing:
            self.rgb.request_resume()

    async def track_steam_rgb_brightness(self, enabled, brightness, explicit=False):
        if self.modules["rgb"] and not self.closing and type(enabled) is bool and type(brightness) is int and 0 <= brightness <= 100:
            self.rgb.track_steam_brightness(enabled, brightness, explicit is True)

    async def set_rgb_settings(self, changes):
        if self.closing or not self.modules["rgb"] or not isinstance(changes, dict):
            return await self.rgb.run_io(self.rgb.status, failed=True)
        limits = {"hue": 300, "brightness": 100, "speed": 100}
        for key, value in changes.items():
            if key == "enabled" and type(value) is bool:
                continue
            if key == "effect" and value in joystick_rgb.RGB_EFFECTS:
                continue
            if key in limits and type(value) is int and 0 <= value <= limits[key]:
                continue
            return await self.rgb.run_io(self.rgb.status, failed=True)
        return await self.rgb.run_io(self.rgb.change, changes)

    async def _ogui_call(self, action, *args):
        return await ogui_bridge.call(getattr(decky, "DECKY_USER", ""),
                                      decky.DECKY_USER_HOME, action, *args)

    async def _upgrade_ogui(self):
        if await self._detect_direct():
            return
        try:
            self._cache_ogui(await self._ogui_call("upgrade"))
        except Exception as error:
            decky.logger.warning("Mise à jour de l’extension OGUI : %s", error)

    async def set_ogui_enabled(self, enabled):
        async with self.lock:
            home = self.direct.home
            if (self.closing or not self.has_root or type(enabled) is not bool
                    or self.portal is None or targets.portal_enabled(home) is None):
                raise RuntimeError("Bazzite portal unavailable")
            self.portal_session.write_text(json.dumps({
                "boot": cpu_profile.BOOT_ID.read_text().strip(), "disabled": self.direct.session_disabled}))
            try:
                code, _, error = await ogui_bridge.run_in_session(
                    getattr(decky, "DECKY_USER", ""), home, "/usr/bin/ujust",
                    "configure-opengamepadui", "enable" if enabled else "disable")
                if code:
                    raise RuntimeError(f"Bazzite portal: {error!r}")
            finally:
                self.portal = targets.portal_enabled(home)
            return self._result()

    async def _detect_direct(self):
        if not await asyncio.to_thread(targets.direct_enabled, self.direct.home, self.direct.session_disabled):
            return False
        self._cache_ogui({"state": "direct", "preferred": self.direct_preferred,
                          "temporary": self.scoped_controller})
        return True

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
        if await self._detect_direct():
            return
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
            if self.closing or not self.modules["controller"] or self.profile_active or self.game_ambiguous:
                return self._result()
            self.ogui_message = ""
            if self.ogui["state"] == "direct":
                if target not in targets.DIRECT_TARGETS:
                    return self._result()
                try:
                    before = await asyncio.to_thread(self.direct.select, target)
                    previous, self.direct_preferred = self.direct_preferred, target
                    try:
                        self._save()
                    except OSError:
                        self.direct_preferred = previous
                        await asyncio.to_thread(self.direct.select, before)
                        raise
                    self.ogui["preferred"] = target
                    self.controller_fallback = ""
                    self.scoped_controller = ""
                    self.ogui["temporary"] = ""
                    self.controller_retry_at = 0
                    self.profile_message = ""
                except Exception as error:
                    decky.logger.warning("InputPlumber controller selection: %s", error)
                    self.ogui_message = "directControllerFailed"
                await self._refresh_target()
                self._input_changed()
                return self._result()
            try:
                if not isinstance(target, str) or target not in ogui_bridge.TARGETS:
                    return self._result()
                self.trace.record("target.select", target=target)
                reply = await self._ogui_call("select", target)
                match reply["result"]:
                    case "saved":
                        # Reconcile the gyro and DSU even if the driver emits no
                        # change signal when reusing an existing target.
                        self._input_changed()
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
            self.trace.record("target.select.result", result=self.ogui_message or "confirmed")
            await self._refresh_ogui()
        return self._result()

    def _relay_api(self):
        if self.relay_module is None:
            self.relay_module = _load_sibling("relay")
        return self.relay_module

    def _read_target(self):
        try:
            connection = self._relay_api().SD()
        except (ImportError, AttributeError, OSError) as error:
            self.trace.count("target.busctl_fallback." + type(error).__name__)
            return targets.current()
        # A missing or ambiguous target is not a reason to run busctl again.
        with closing(connection) as bus:
            return targets.current(bus)

    async def _refresh_target(self):
        try:
            previous = self.target
            self.target, self.target_name = await asyncio.to_thread(self._read_target)
            self.trace.record("inputplumber", changes_only=True,
                              target=self.target if self.target in targets.TARGET_NAMES else "other")
            if self.target != previous:
                decky.logger.info("InputPlumber target changed: %s -> %s", previous, self.target)
            return True
        except Exception as error:
            self.trace.record("inputplumber", changes_only=True, error=type(error).__name__)
            self.target_name = ""
            return False

    def _suspend_xbox(self):
        self.status = "suspended"
        self.message = "xboxUnavailable"

    def _apply_gyro_filter(self, mode):
        with self.gyro_filter_lock:
            enabled = (not self.closing and self.modules["gyro"]
                       and self.target in ("deck-uhid", "ds5-edge")
                       and targets.composite_name() == "Lenovo Legion Go 2")
            # Keep forwarding the last confirmed mode while the Lenovo driver
            # enables the next sensor, including across a delayed HID retry.
            if self.detached and not enabled:
                self.detached.configure(None)
            if self.closing:
                mode = "native"
            # Recover a D-Bus filter left by the previous test build before using sysfs.
            if native_gyro.JOURNAL.is_file():
                native_gyro.NativeGyro(self._relay_api()).restore()
            if self.gyro_filter is None:
                recovery = self.dir / handle_gyro.RECOVERY_NAME
                if mode == "native" and not self.modules["gyro"] and not (recovery.is_file() or handle_gyro.JOURNAL.is_file()):
                    return
                self.gyro_filter = handle_gyro.HandleGyro(
                    self._relay_api().atomic_json, suspend_offset=joystick_rgb.suspend_offset,
                    suspend_threshold=joystick_rgb.SUSPEND_THRESHOLD_SECONDS, recovery=recovery)
            self.gyro_filter.apply(mode, cancel_deferred=not self.closing,
                                   verify_native=self.modules["gyro"] and not self.closing)
            if enabled and not self.closing:
                if self.detached is None:
                    self.detached = detached_gyro.DetachedGyro(self._relay_api(), decky.logger)
                self.detached.configure(mode)

    async def _retry_gyro(self):
        # hid-lenovo-go has no readiness notification after bind. Only retry
        # these two switches, under the settings lock, using the current mode.
        try:
            for delay in (2.5, .5, .4, .3, .3, .5, 1, 2, 4, 8):
                await asyncio.sleep(delay)
                async with self.lock:
                    if self.closing or self.message != "gyroInitializing":
                        return
                    self.trace.count("retry.gyroInitializing")
                    await self._refresh_gyro()
                    if self.message != "gyroInitializing":
                        if self.message in ("filterFailed", "waitingForGyroControllers"):
                            self._retry_input()
                        self._notify_panel()
                        return
            offline = await asyncio.to_thread(handle_gyro.handles_offline)
            if self.closing or self.message != "gyroInitializing":
                return
            if offline:
                self.trace.record("gyro.handles_offline")
                decky.logger.info("Gyro | both handles offline, awaiting controller event")
                return
            self.trace.record("gyro.retry_exhausted")
            decky.logger.warning("Gyro | HID settings still unknown, awaiting controller event")
        finally:
            self.gyro_retry = None

    async def _refresh_gyro(self):
        if not self.has_root:
            return
        applied = self.mode if self.modules["gyro"] and self.target != "xbox-elite" else "native"
        await self._apply_gyro_status(applied)
        self.trace.record("gyro", changes_only=True, requested=self.mode, effective=applied,
                          result=self.message, enabled=self.modules["gyro"])

    async def _apply_gyro_status(self, applied):
        try:
            await asyncio.to_thread(self._apply_gyro_filter, applied)
        except handle_gyro.HandlesInitializing:
            if self.message != "gyroInitializing":
                decky.logger.info("Gyro | waiting for HID settings | %s", applied)
            self.status, self.message = "waiting", "gyroInitializing"
            if self.gyro_retry is None and not self.closing:
                self.gyro_retry = asyncio.create_task(self._retry_gyro())
            return
        except handle_gyro.HandlesUnavailable:
            self.status, self.message = "waiting", "waitingForGyroControllers"
            return
        except Exception as error:
            if self.message != "filterFailed":
                decky.logger.warning("Sélection des capteurs Legion Go 2 : %s", error)
            self.status, self.message = "error", "filterFailed"
            return
        if self.message == "gyroInitializing":
            decky.logger.info("Gyro | HID settings confirmed | %s", applied)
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
                self.trace.record("buttons.active")
                self.buttons_active = True
                self.button_message = ""
                self._notify_panel()
            elif msg == "OPEN STEAM KEYBOARD" and not self.closing and self.stopping_proc is not proc:
                if self.keyboard_request is None or self.keyboard_request.done():
                    self.keyboard_request = asyncio.create_task(self._open_steam_keyboard())
            elif msg.startswith(("Erreur", "ATTENTION")):
                self.button_message = "restoreFailed" if msg.startswith("ATTENTION") else "buttonsFailed"
                self._notify_panel()
        await proc.wait()
        if self.proc is proc:
            self.buttons_active = False
            self.trace.record("buttons.exit", planned=self.stopping_proc is proc or self.closing)
            if self.stopping_proc is not proc and not self.closing:
                self._retry_after(2)
                self._notify_panel()

    async def _return_native(self):
        if os.geteuid() != 0:
            raise RuntimeError("Droits root manquants dans Decky. Réinstaller le plugin puis redémarrer Decky.")
        proc = await asyncio.create_subprocess_exec("/usr/bin/python3","-u",str(self.relay),"native",
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
        try:
            out,_ = await asyncio.wait_for(proc.communicate(),timeout=15)
        except (asyncio.TimeoutError, asyncio.CancelledError) as error:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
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
                await asyncio.wait_for(proc.wait(),timeout=2 if self.closing else 12)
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
        # A normal relay exit already restores the profile. Avoid launching a
        # second worker during unload unless there is still a recovery journal.
        if self.closing and self.system_stopping:
            return
        if not self.closing or any((Path("/run") / name).is_file() for name in
                                   ("legion-go-2-gyro-relay.json", "legion-go-2-gyro-profile.json")):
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
            if self.message in ("filterFailed", "waitingForGyroControllers"):
                self._input_changed()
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

    async def _unload(self):
        await plugin_unload.unload(self, ogui_bridge=ogui_bridge, handle_gyro=handle_gyro)
