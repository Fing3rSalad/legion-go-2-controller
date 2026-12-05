# SPDX-License-Identifier: BSD-3-Clause
# Resume detection adapted from LegionGo2Companion, Copyright (c) 2026 Rayekkk.
"""Control only the Legion Go 2 joystick rings through hid-lenovo-go."""

import asyncio
import colorsys
import errno
from pathlib import Path
import time
from typing import NamedTuple


RINGS = Path("/sys/class/leds/go:rgb:joystick_rings")
PRODUCT_NAME = Path("/sys/class/dmi/id/product_name")
STEAM_RGB_MODELS = {"83N0", "83N1"}
RGB_EFFECTS = ("monocolor", "breathe", "chroma", "rainbow")
WAKE_SETTLE_SECONDS = 3
WAKE_WINDOW_SECONDS = 25
WAKE_ATTEMPTS = 3
DARK_SETTLE_SECONDS = 10


def suspend_offset():
    clock = getattr(time, "CLOCK_BOOTTIME", None)
    if clock is None:
        return None
    try:
        return time.clock_gettime(clock) - time.monotonic()
    except (OSError, ValueError):
        return None


class Reading(NamedTuple):
    settings: dict
    maximum: int
    channels: tuple
    profile: str


class JoystickRgb:
    def __init__(self, path=RINGS, logger=None):
        self.path = path
        self.logger = logger
        self.snapshot_issue = None
        try:
            self.steam_supported = PRODUCT_NAME.read_text(encoding="ascii").strip() in STEAM_RGB_MODELS
        except (OSError, ValueError):
            self.steam_supported = False
        self.previous = self._snapshot()
        self.dark_since = None
        self.wake_started = None
        self.ready_since = None
        self.attempts = 0
        self.offset = suspend_offset()
        self.baseline = None
        self.last_applied = None

    def _read(self, name):
        return (self.path / name).read_text(encoding="ascii").strip()

    def _write(self, name, value):
        (self.path / name).write_text(value + "\n", encoding="ascii")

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
            self.wake_started = None
            self.dark_since = None
            self.previous = current
        return self.status(current)

    def change(self, changes):
        current = self._snapshot()
        if current is None:
            return self.status(failed=True)
        desired = current.settings.copy()
        self.wake_started = None
        self.dark_since = None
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
            if changes["enabled"] and "brightness" not in changes and desired["brightness"] == "0":
                desired["brightness"] = str(current.maximum)
        if desired == current.settings:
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
        except OSError:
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
        self.previous = confirmed
        return self.status(confirmed)

    @staticmethod
    def _active_brightness(reading):
        if reading and reading.settings["enabled"] == "true":
            return int(reading.settings["brightness"])
        return 0

    def _track_awake(self, reading, now):
        if self._active_brightness(reading):
            self.dark_since = None
            self.previous = reading
            return
        # Steam can blank both rings before the kernel actually suspends.
        if self.dark_since is None:
            self.dark_since = now
        if now - self.dark_since >= DARK_SETTLE_SECONDS or not self._active_brightness(self.previous):
            self.previous = reading

    def check_resume(self, now, offset):
        if offset is not None:
            if self.offset is not None and offset - self.offset >= 1:
                self.wake_started = now
                self.ready_since = None
                self.dark_since = None
                self.attempts = 0
                if self.logger:
                    self.logger.info("Reprise RGB : luminosité avant veille %s.",
                                     self._active_brightness(self.previous))
            self.offset = offset
        current = self._snapshot()
        if self.wake_started is not None and now - self.wake_started > WAKE_WINDOW_SECONDS:
            self.wake_started = None
        if not current:
            self.ready_since = None
            return
        if self.wake_started is None:
            self._track_awake(current, now)
            return
        if self.ready_since is None:
            self.ready_since = now
        target = self._active_brightness(self.previous)
        if (now - self.ready_since < WAKE_SETTLE_SECONDS or self.attempts >= WAKE_ATTEMPTS
                or not target or current.settings["enabled"] != "true"
                or self._active_brightness(current)):
            return
        self.attempts += 1
        brightness = str(max(1, round(target * current.maximum / self.previous.maximum)))
        try:
            self._write("brightness", brightness)
            confirmed = self._read("brightness") == brightness
            if self.logger:
                self.logger.info("Reprise RGB : luminosité %s, confirmée %s.", brightness, confirmed)
        except OSError as error:
            if self.logger:
                self.logger.warning("Reprise RGB : %s", error)

    async def watch(self):
        while True:
            await asyncio.sleep(1)
            self.check_resume(time.monotonic(), suspend_offset())

    def restore(self):
        if self.baseline is None:
            return
        current = self._snapshot()
        if current and current == self.last_applied:
            self._apply(current.settings, self.baseline.settings)
