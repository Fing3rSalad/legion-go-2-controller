# SPDX-License-Identifier: BSD-3-Clause
# Resume detection adapted from LegionGo2Companion, Copyright (c) 2026 Rayekkk.
"""Control only the Legion Go 2 joystick rings through hid-lenovo-go."""

import asyncio
import colorsys
import errno
import json
import tempfile
from pathlib import Path
import time
from typing import NamedTuple


RINGS = Path("/sys/class/leds/go:rgb:joystick_rings")
PRODUCT_NAME = Path("/sys/class/dmi/id/product_name")
STEAM_RGB_MODELS = {"83N0", "83N1"}
RGB_EFFECTS = ("monocolor", "breathe", "chroma", "rainbow")
SUSPEND_THRESHOLD_SECONDS = 0.05
MAX_CLOCK_SAMPLE_SECONDS = 0.01
CAPTURE_DELAY = .3
WAKE_SETTLE_SECONDS = 3
WAKE_DELAYS = (WAKE_SETTLE_SECONDS, .5, 1, 2)


def suspend_offset():
    clock = getattr(time, "CLOCK_BOOTTIME", None)
    if clock is None:
        return None
    try:
        before = time.monotonic()
        boot = time.clock_gettime(clock)
        after = time.monotonic()
        if after - before <= MAX_CLOCK_SAMPLE_SECONDS:
            return boot - (before + after) / 2
    except (OSError, ValueError):
        return None


class Reading(NamedTuple):
    settings: dict
    maximum: int
    channels: tuple
    profile: str


class JoystickRgb:
    def __init__(self, path=RINGS, logger=None, cache_path=None):
        self.path = path
        self.logger = logger
        self.cache_path = cache_path
        self.saved = self._load_measurement()
        self.io_lock = asyncio.Lock()
        self.timeouts = {}
        self.snapshot_issue = None
        try:
            self.steam_supported = PRODUCT_NAME.read_text(encoding="ascii").strip() in STEAM_RGB_MODELS
        except (OSError, ValueError):
            self.steam_supported = False
        self.baseline = None
        self.last_applied = None
        self.reset_tracking(self._snapshot())

    def _load_measurement(self):
        if self.cache_path is None:
            return None
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            values = data["percent"], data["raw"], data["maximum"]
            if (all(type(v) is int for v in values) and 0 < values[0] <= 100
                    and 0 < values[1] <= values[2]):
                return values
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, KeyError):
            pass
        if self.logger:
            self.logger.warning("RGB: invalid or unreadable brightness cache")
        return None

    def _save_measurement(self, percent, raw, maximum):
        with tempfile.NamedTemporaryFile(dir=self.cache_path.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            temp.write_text(json.dumps(dict(percent=percent, raw=raw, maximum=maximum)), encoding="utf-8")
            temp.replace(self.cache_path)
        finally:
            temp.unlink(missing_ok=True)

    async def _remember_measurement(self, percent, reading):
        self.physical = reading
        measurement = (percent, *reading)
        if self.cache_path is None or measurement == self.saved:
            return
        try:
            await self._worker(self._save_measurement, *measurement)
            self.saved = measurement
        except OSError as error:
            if self.logger:
                self.logger.warning("RGB: brightness cache write failed: %s", error)

    async def restart_tracking(self):
        self.reset_tracking()
        self.previous = await self.run_io(self._snapshot)

    def reset_tracking(self, previous=None):
        self.previous = previous
        self.steam_brightness = None
        self.steam_enabled = None
        self.reactivating = False
        self.physical = None
        self.replay_steam = False
        self.pending = asyncio.Event()
        self.recovering = False
        self.offset = suspend_offset()

    async def run_io(self, operation, *args, **kwargs):
        async with self.io_lock:
            return await self._worker(operation, *args, **kwargs)

    @staticmethod
    async def _worker(operation, *args, **kwargs):
        # Cancellation cannot stop a sysfs call. Drain it before releasing
        # the lock so teardown cannot race a late write.
        task = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            await asyncio.gather(task, return_exceptions=True)
            raise

    def _recovered(self, path, operation):
        count = self.timeouts.pop((path, operation), 0)
        if count and self.logger:
            self.logger.info("RGB : %s de %s réussie après %d timeout(s) HID.", operation, path, count)

    def _read(self, name):
        path = self.path / name
        for attempt in range(3):
            try:
                value = path.read_text(encoding="ascii").strip()
                self._recovered(path, "lecture")
                return value
            except OSError as error:
                if error.errno == errno.ETIMEDOUT:
                    key = (path, "lecture")
                    self.timeouts[key] = self.timeouts.get(key, 0) + 1
                if error.errno != errno.ETIMEDOUT or attempt == 2:
                    error.filename = str(path)
                    raise

    def _write(self, name, value):
        path = self.path / name
        for attempt in range(2):
            try:
                path.write_text(value + "\n", encoding="ascii")
                break
            except OSError as error:
                error.filename = str(path)
                if error.errno != errno.ETIMEDOUT:
                    raise
                key = (path, "écriture")
                self.timeouts[key] = self.timeouts.get(key, 0) + 1
                # HID can time out after the controller accepted the command.
                if self._read(name) == value:
                    break
                if attempt:
                    raise

        self._recovered(path, "écriture")

    def _snapshot(self):
        try:
            if (self.path / "device/driver").readlink().name != "hid-lenovo-go":
                raise ValueError("pilote des anneaux différent de hid-lenovo-go")
            if self._read("multi_index").split() != ["red", "green", "blue"]:
                raise ValueError("canaux de couleur non reconnus")
            settings = {key: self._read(key) for key in
                        ("enabled", "mode", "multi_intensity", "brightness")}
            try:
                settings["effect"] = self._read("effect")
            except OSError as error:
                if error.errno != errno.EINVAL:
                    raise
                # The driver can have no readable effect while Steam still controls the ring.
                settings["effect"] = None
            settings["speed"] = None
            try:
                speed = int(self._read("speed"))
                if 0 <= speed <= 100:
                    settings["speed"] = str(speed)
            except (OSError, ValueError):
                # Older drivers and inactive effects may not report speed.
                pass
            maximum = int(self._read("max_brightness"))
            channels = tuple(map(int, self._read("multi_max_intensity").split()))
            rgb = tuple(map(int, settings["multi_intensity"].split()))
            if (maximum <= 0 or len(channels) != 3 or len(rgb) != 3
                    or not all(0 <= value <= limit and limit > 0 for value, limit in zip(rgb, channels))
                    or not 0 <= int(settings["brightness"]) <= maximum
                    or settings["enabled"] not in ("true", "false")):
                raise ValueError("valeurs RGB ou limites incohérentes")
            reading = Reading(settings, maximum, channels, self._read("profile"))
        except (OSError, ValueError) as error:
            issue = str(error)
            if self.logger and self.steam_supported and issue != self.snapshot_issue:
                self.logger.warning("Lecture du pilote RGB indisponible : %s", issue)
            self.snapshot_issue = issue
            return None
        self.snapshot_issue = None
        return reading

    def status(self, reading=None, *, failed=False):
        current = reading if reading is not None else self._snapshot()
        status = {"available": current is not None, "failed": failed,
                  "steamSupported": self.steam_supported}
        if current:
            rgb = tuple(int(value) / limit for value, limit in
                        zip(current.settings["multi_intensity"].split(), current.channels))
            hue, _, _ = colorsys.rgb_to_hsv(*rgb)
            status.update(enabled=current.settings["enabled"] == "true",
                          hue=round(hue * 360) % 360,
                          brightness=round(int(current.settings["brightness"]) * 100 / current.maximum))
            if current.settings["effect"] in RGB_EFFECTS:
                status["effect"] = current.settings["effect"]
            if current.settings["speed"] is not None:
                status["speed"] = int(current.settings["speed"])
        return status

    def _apply(self, current, desired):
        # Preserve the selected hardware profile and mute before other changes when turning off.
        order = ["multi_intensity", "brightness", "effect", "speed", "mode", "enabled"]
        if desired["enabled"] == "false":
            order.remove("enabled")
            order.insert(0, "enabled")
        for key in order:
            if desired[key] is not None and current[key] != desired[key]:
                self._write(key, desired[key])

    def track(self):
        current = self._snapshot()
        if current:
            self.previous = current
        return self.status(current)

    def request_resume(self):
        self.offset = suspend_offset()
        self.reactivating = False
        self.recovering = True
        self.pending.set()

    def track_steam_brightness(self, enabled, brightness, explicit=False):
        # A Steam notification may arrive before the first HID or resume event.
        offset = suspend_offset()
        if offset is not None:
            if self.offset is not None and offset - self.offset >= SUSPEND_THRESHOLD_SECONDS:
                self.request_resume()
            self.offset = offset
        # Off is independent of the slider. Keep the last raw measurement
        # through sleep, even if Steam reports zero while the rings are off.
        if not enabled:
            self.steam_enabled = False
            self.reactivating = False
            return
        was_off = self.steam_enabled is False
        if not brightness and self.recovering and not explicit and not was_off:
            if self.logger:
                self.logger.info("Reprise RGB : Steam 0%%, cible %s%%.", self.target_percent())
            return
        # Only trust a persisted sample after Steam confirms the slider.
        # _resume_locked also checks enabled, raw zero and the driver scale.
        restored = self.steam_brightness is None and self.saved is not None and brightness == self.saved[0]
        self.steam_enabled = True
        if brightness != self.steam_brightness:
            self.physical = self.saved[1:] if restored else None
            self.steam_brightness = brightness
            self.reactivating = False
        if brightness and not self.recovering:
            if was_off or restored:
                self.reactivating = True
                self.pending.set()
            elif not self.reactivating and (self.physical is None or explicit):
                self.pending.set()

    def _brightness(self):
        if (self.path / "device/driver").readlink().name != "hid-lenovo-go":
            raise ValueError("unexpected RGB driver")
        enabled = self._read("enabled")
        if enabled == "false":
            return None
        if enabled != "true":
            raise ValueError("invalid RGB state")
        maximum = int(self._read("max_brightness"))
        current = int(self._read("brightness"))
        if maximum <= 0 or not 0 <= current <= maximum:
            raise ValueError("invalid RGB brightness")
        return current, maximum

    async def _capture(self):
        # A queued edit may run after suspend, before the HID bind event.
        offset = suspend_offset()
        if offset is not None and self.offset is not None and offset - self.offset >= SUSPEND_THRESHOLD_SECONDS:
            self.request_resume()
            return
        if self.steam_enabled is False or not self.steam_brightness:
            return
        try:
            percent = self.steam_brightness
            reading = await self.run_io(self._brightness)
        except (OSError, ValueError) as error:
            if self.logger:
                self.logger.debug("RGB capture: %s", error)
            return
        if self.recovering or self.pending.is_set() or percent != self.target_percent():
            return
        if reading and reading[0]:
            await self._remember_measurement(percent, reading)
            if self.logger:
                self.logger.info("RGB : Steam %s%%, pilote %s/%s.", percent, *reading)

    def target_percent(self):
        if self.steam_enabled is False:
            return 0
        if self.steam_brightness is not None:
            return self.steam_brightness
        if self.previous and self.previous.settings["enabled"] == "true":
            return round(int(self.previous.settings["brightness"]) * 100 / self.previous.maximum)
        return 0

    def change(self, changes):
        current = self._snapshot()
        if current is None:
            return {"available": False, "failed": True, "steamSupported": self.steam_supported}
        desired = current.settings.copy()
        if "hue" in changes:
            color = colorsys.hsv_to_rgb(changes["hue"] / 360, 1, 1)
            desired["multi_intensity"] = " ".join(str(round(value * limit))
                                                   for value, limit in zip(color, current.channels))
            desired["mode"] = "custom"
        if "effect" in changes:
            desired.update(mode="custom", effect=changes["effect"])
        if "brightness" in changes:
            desired["brightness"] = str(round(changes["brightness"] * current.maximum / 100))
        if "speed" in changes:
            if current.settings["speed"] is None or desired["effect"] not in RGB_EFFECTS[1:]:
                return self.status(current, failed=True)
            desired["speed"] = str(changes["speed"])
        if "enabled" in changes:
            desired["enabled"] = "true" if changes["enabled"] else "false"
            if (changes["enabled"] and "brightness" not in changes and desired["brightness"] == "0"
                    and self.previous and self.previous.maximum == current.maximum
                    and self.previous.profile == current.profile and self.previous.settings["enabled"] == "false"):
                desired["brightness"] = self.previous.settings["brightness"]
        if desired == current.settings:
            self.steam_brightness = None
            self.steam_enabled = None
            self.reactivating = False
            self.physical = None
            self.previous = current
            return self.status(current)
        try:
            self._apply(current.settings, desired)
            confirmed = self._snapshot()
            expected = {key: value for key, value in desired.items() if value is not None}
            if "speed" not in changes:
                expected.pop("speed", None)
            if (not confirmed or confirmed._replace(settings=current.settings) != current
                    or any(confirmed.settings[key] != value for key, value in expected.items())):
                raise OSError("Joystick RGB did not confirm the requested settings")
        except OSError as error:
            if self.logger:
                self.logger.warning("RGB (%s): %s", ", ".join(changes), error)
            partial = self._snapshot()
            if partial and partial._replace(settings=current.settings) == current:
                try:
                    rollback = {key: current.settings[key] if partial.settings[key] == desired[key]
                                else partial.settings[key] for key in desired}
                    self._apply(partial.settings, rollback)
                except OSError:
                    pass
            return self.status(failed=True)
        if self.last_applied != current:
            self.baseline = current
        self.last_applied = confirmed
        self.steam_brightness = None
        self.steam_enabled = None
        self.reactivating = False
        self.physical = None
        self.previous = confirmed
        return self.status(confirmed)

    def _restore_brightness(self, target):
        self._write("brightness", target)
        if self._read("brightness") != target:
            raise OSError("brightness not confirmed")

    async def _resume_once(self):
        async with self.io_lock:
            return await self._resume_locked()

    async def _resume_locked(self):
        # Read only the attributes needed for recovery. Never change effect,
        # color, hardware profile, or the user's on/off switch.
        self.replay_steam = False
        reading = await self._worker(self._brightness)
        if self.pending.is_set():
            return 0
        if reading is None:
            if self.reactivating:
                raise OSError("RGB activation not confirmed")
            return 0
        current, maximum = reading
        percent = self.target_percent()
        if not current and percent:
            if self.steam_brightness is not None:
                # Steam's slider is not linear. Never write its percent to sysfs.
                if not self.physical or self.physical[1] != maximum:
                    self.replay_steam = True
                    return percent
                target = str(self.physical[0])
            elif self.previous and self.previous.maximum == maximum:
                target = self.previous.settings["brightness"]
            else:
                target = str(max(1, round(percent * maximum / 100)))
            await self._worker(self._restore_brightness, target)
            if percent != self.target_percent():
                return self.target_percent()
            if self.logger:
                self.logger.info("Reprise RGB : pilote 0 -> %s, luminosité confirmée.", target)
        else:
            if current and percent and self.reactivating:
                await self._remember_measurement(percent, reading)
            if self.logger:
                self.logger.info("Reprise RGB : pilote %s, aucune écriture.", current)
        # The frontend always receives the logical value, including on repeated wakes.
        return percent if self.steam_brightness is not None or not current else (
            round(current * 100 / maximum) if percent else 0)

    async def watch(self, notify):
        while True:
            await self.pending.wait()
            self.pending.clear()
            if not self.recovering and not self.reactivating:
                # One delayed read per burst of edits. No timer while idle.
                try:
                    await asyncio.wait_for(self.pending.wait(), CAPTURE_DELAY)
                except asyncio.TimeoutError:
                    if not self.pending.is_set():
                        await self._capture()
                continue
            # A user toggle only needs the normal edit debounce. A subsequent
            # hardware event supersedes it and uses the full wake delay.
            delays = (CAPTURE_DELAY, *WAKE_DELAYS[1:]) if self.reactivating else WAKE_DELAYS
            for attempt, delay in enumerate(delays):
                # A later interface bind supersedes the pending recovery.
                try:
                    await asyncio.wait_for(self.pending.wait(), delay)
                    break
                except asyncio.TimeoutError:
                    pass
                if self.pending.is_set() or not (self.recovering or self.reactivating):
                    break
                try:
                    brightness = await self._resume_once()
                except (OSError, ValueError) as error:
                    if attempt + 1 < len(delays):
                        continue
                    if self.logger and self.steam_supported:
                        self.logger.warning("Reprise RGB : %s", error)
                    brightness = 0
                if self.pending.is_set():
                    break
                self.offset = suspend_offset()
                self.recovering = False
                self.reactivating = False
                try:
                    await notify("rgb_resume", brightness, self.replay_steam)
                except Exception as error:
                    if self.logger:
                        self.logger.debug("RGB frontend unavailable: %s", error)
                break

    def restore(self):
        if self.baseline is None:
            return
        current = self._snapshot()
        if current and current == self.last_applied:
            self._apply(current.settings, self.baseline.settings)
