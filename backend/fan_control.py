# SPDX-License-Identifier: GPL-3.0-only
# EC protocol and curve defaults adapted from LeGo2 Fan Control by Luke Cama
# and codingadventures, revision fe4c2023287856720f0c6c57dd73e866c7292a32.
"""Opt-in fan override for the Legion Go 2 embedded controller."""

import json
import logging
import os
from pathlib import Path
import re
import subprocess
import threading
import time


_DMI = Path("/sys/class/dmi/id")
_HWMON = Path("/sys/class/hwmon")
_PORT = "/dev/port"
_RPM_REGISTER = 0xC6C0
_OVERRIDE_REGISTER = 0xC6C8
_POWER_REGISTER = 0xC683
_POWER_MODES = {176: "performance", 177: "balanced", 178: "quiet", 179: "custom"}
_PROFILES = ("shared", *_POWER_MODES.values())
_DEFAULT_CURVE = {0: 1500, 50: 1800, 65: 2000, 75: 2200, 85: 2800, 100: 3800}
_HOT_TEMP = 95
_INTERVAL = 3
_OWNERSHIP = Path("/run/legion-go-2-fan-control.json")


def _defaults():
    curves = {profile: [list(point) for point in _DEFAULT_CURVE.items()] for profile in _PROFILES}
    curves["custom"][4][0] = 80
    return {
        "enabled": False, "mode": "curve", "fixedRpm": 3000,
        "linked": True, "stepped": True, "smoothing": True, "curves": curves,
    }


class FanControl:
    def __init__(self, path, logger, logic, suspend_offset, suspend_threshold,
                 ownership=_OWNERSHIP):
        self.path = path
        self.logger = logger
        self.logic = logic
        self.suspend_offset = suspend_offset
        self.suspend_threshold = suspend_threshold
        self.ownership = ownership
        self.lease = None
        self.guard_armed = False
        self.expected = set()
        self.lock = threading.RLock()
        self.settings = _defaults()
        self.model_supported = False
        self.available = False
        self.closed = False
        self.module_enabled = True
        self.sensor = None
        self.telemetry = None
        self.fault = False
        self.conflict = False
        self.override = False
        self.target = None
        self.last_temp = 0
        self.hold_ticks = 0
        self.profile = None
        self.recheck = 0
        self.offset = None

    def start(self):
        for field in ("product_version", "product_name", "board_name"):
            try:
                model = (_DMI / field).read_text().upper()
            except OSError:
                continue
            if re.search(r"\b(?:8ASP2|8AHP2)\b", model):
                self.model_supported = True
                self.available = os.path.exists(_PORT) and os.geteuid() == 0
                break
        if self.available:
            try:
                self.settings = self._validated(_defaults(), json.loads(self.path.read_text()))
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError) as error:
                self.logger.warning("Fan settings could not be loaded: %s", error)

    def _rpm_valid(self, rpm):
        return type(rpm) is int and self.logic.MIN_ACTIVE_RPM <= rpm <= self.logic.MAX_RPM

    def _curve_valid(self, points):
        if not isinstance(points, list) or len(points) != len(_DEFAULT_CURVE):
            return False
        previous = -1
        for point in points:
            if not isinstance(point, list) or len(point) != 2:
                return False
            temperature, rpm = point
            if type(temperature) is not int or not previous < temperature <= 100 or not self._rpm_valid(rpm):
                return False
            previous = temperature
        return points[0][0] == 0 and points[-1][0] == 100

    def _validated(self, base, changes):
        if not isinstance(changes, dict):
            raise ValueError("Invalid fan settings")
        result = {**base, "curves": base["curves"].copy()}
        for key, value in changes.items():
            if key in ("enabled", "linked", "stepped", "smoothing") and type(value) is bool:
                result[key] = value
            elif key == "mode" and value in ("curve", "fixed"):
                result[key] = value
            elif key == "fixedRpm" and self._rpm_valid(value):
                result[key] = value
            elif key == "curves" and isinstance(value, dict):
                for profile, curve in value.items():
                    if profile not in _PROFILES or not self._curve_valid(curve):
                        raise ValueError("Invalid fan curve")
                    result["curves"][profile] = curve
            else:
                raise ValueError("Invalid fan setting: " + key)
        return result

    def _snapshot(self, failed=False):
        return {**self.settings, "modelSupported": self.model_supported,
                "available": self.available, "fault": self.fault, "conflict": self.conflict,
                "releasing": self.override and self.fault, "stats": self.telemetry, "failed": failed}

    def status(self):
        with self.lock:
            return self._snapshot()

    def diagnostic_control(self):
        with self.lock:
            if not self.model_supported:
                return "unsupported"
            if not self.available:
                return "unavailable"
            if self.handoff_pending:
                return "firmware handoff pending"
            if self.conflict:
                return "another fan controller"
            if self.override:
                return f"plugin ({self.target} RPM target)" if self.target is not None else "plugin (target unverified)"
            if self.fault or self.ownership.is_file():
                return "unverified after a fan control error"
            return "plugin override inactive (firmware expected)"

    @property
    def handoff_pending(self):
        return (self.closed or not self.module_enabled) and (self.override or self.ownership.is_file())

    def set_module_enabled(self, enabled):
        with self.lock:
            if self.closed:
                return
            self.module_enabled = enabled
            if self.available and (self.settings["enabled"] or self.override or self.ownership.is_file()):
                self._apply()

    def update(self, changes):
        with self.lock:
            if self.closed or not self.module_enabled or not self.available:
                return self._snapshot(failed=True)
            try:
                updated = self._validated(self.settings, changes)
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(json.dumps(updated), encoding="utf-8")
                os.replace(temporary, self.path)
            except (OSError, ValueError, TypeError) as error:
                self.logger.warning("Fan settings could not be saved: %s", error)
                return self._snapshot(failed=True)
            self.settings = updated
            self.target = None
            self._apply()
            return self._snapshot()

    def reset(self):
        with self.lock:
            return self.update({**_defaults(), "enabled": self.settings["enabled"]})

    @staticmethod
    def _ec(fd, address, value=None):
        # ITE indirect protocol. Keep each EC transaction on this controller's worker.
        for register, data in ((0x11, address >> 8), (0x10, address & 0xFF), (0x12, value)):
            for byte, port in ((0x2E, 0x4E), (register, 0x4F), (0x2F, 0x4E)):
                if os.pwrite(fd, bytes((byte,)), port) != 1:
                    raise OSError("Short EC index write")
            if data is not None and os.pwrite(fd, bytes((data,)), 0x4F) != 1:
                raise OSError("Short EC data write")
        if value is None:
            data = os.pread(fd, 1, 0x4F)
            if not data:
                raise OSError("Short EC data read")
            return data[0]

    def _word(self, fd, address):
        return self._ec(fd, address) | (self._ec(fd, address + 1) << 8)

    def _unlock(self):
        if self.lease is not None:
            os.close(self.lease)
            self.lease = None
        self.guard_armed = False

    def _claim(self, fd, *, wait=False):
        if self.lease is not None:
            return True
        import fcntl
        lease = os.open(self.ownership.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(lease, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(lease)
            self.conflict = True
            return False
        except OSError:
            os.close(lease)
            raise
        self.lease = lease
        try:
            entries = json.loads(self.ownership.read_text())
            expected = {value for value in entries if type(value) is int and 0 < value <= 0xffff}
        except (FileNotFoundError, ValueError, TypeError):
            expected = set()
        current = self._word(fd, _OVERRIDE_REGISTER)
        if current and current not in expected:
            self.ownership.unlink(missing_ok=True)
            self._unlock()
            self.conflict = True
            return False
        if not current:
            self.ownership.unlink(missing_ok=True)
        self.expected = expected
        self.override = bool(current)
        self.conflict = False
        return True

    def _arm_restore_guard(self):
        if self.guard_armed:
            return
        try:
            # Keep the guard outside Decky and stop it after Decky at shutdown.
            subprocess.run(
                ["/usr/bin/systemd-run", "--quiet", "--collect", "--property=Type=exec",
                 "--property=Before=plugin_loader.service", "--property=TimeoutStopSec=5s",
                 "--description=Restore Legion Go 2 firmware fan control", "/usr/bin/python3", "-I",
                 "-c", Path(__file__).read_text(encoding="utf-8")],
                check=True, timeout=3,
            )
        except subprocess.SubprocessError as error:
            raise OSError("Could not start the firmware fan restoration guard") from error
        self.guard_armed = True

    def _restore_orphan(self):
        for attempt in range(3):
            try:
                self._restore_once()
            except OSError as error:
                if attempt == 2:
                    raise
                self.logger.warning("Retrying firmware fan restoration: %s", error)
                time.sleep(0.25 * (attempt + 1))
            else:
                return

    def _restore_once(self):
        fd = os.open(_PORT, os.O_RDWR)
        try:
            # Block until the active controller releases its lease or exits.
            if self._claim(fd, wait=True) and self.override and self._set_target(fd, 0):
                self.logger.info("Fan control returned to firmware")
        finally:
            self._unlock()
            os.close(fd)

    def _record(self, values):
        if values:
            temporary = self.ownership.with_suffix(".tmp")
            temporary.write_text(json.dumps(sorted(values)), encoding="utf-8")
            os.replace(temporary, self.ownership)
        else:
            self.ownership.unlink(missing_ok=True)
        self.expected = values

    def _set_target(self, fd, rpm):
        current = self._word(fd, _OVERRIDE_REGISTER)
        if current and current not in self.expected:
            self.override = False
            self._record(set())
            self._unlock()
            self.conflict = True
            return False
        if current == rpm:
            if rpm and self.expected != {rpm}:
                self._record({rpm})
            return True
        # Record the value after each byte so the next process can recover a partial write.
        intermediate = (current & 0xFF00) | (rpm & 0xFF)
        self._record({value for value in (current, intermediate, rpm) if value})
        self.override = True
        self._ec(fd, _OVERRIDE_REGISTER, rpm & 0xFF)
        self._ec(fd, _OVERRIDE_REGISTER + 1, rpm >> 8)
        if self._word(fd, _OVERRIDE_REGISTER) != rpm:
            raise OSError("EC fan override readback did not match")
        self._record({rpm} if rpm else set())
        self.override = bool(rpm)
        return True

    def _release(self):
        if self.available and (self.override or self.ownership.is_file()):
            fd = os.open(_PORT, os.O_RDWR)
            try:
                if self._claim(fd):
                    had_override = self.override
                    if self._set_target(fd, 0):
                        self.override = False
                        self._record(set())
                        if had_override:
                            self.logger.info("Fan control returned to firmware")
            finally:
                os.close(fd)
        self._unlock()

    def _temperature(self):
        if self.sensor is not None:
            try:
                value = int(self.sensor.read_text())
                if 0 < value <= 125_000:
                    return value // 1000
            except (ValueError, OSError):
                pass
            self.sensor = None
            raise OSError("APU temperature reading lost")
        for hwmon in sorted(_HWMON.glob("hwmon*")):
            try:
                if (hwmon / "name").read_text().strip() not in ("k10temp", "zenpower"):
                    continue
                sensor = hwmon / "temp1_input"
                value = int(sensor.read_text())
                if 0 < value <= 125_000:
                    self.sensor = sensor
                    return value // 1000
            except (OSError, ValueError):
                continue
        raise OSError("No valid APU temperature sensor")

    def _desired_target(self, temperature, profile, resumed):
        settings = self.settings
        curve = dict(settings["curves"][profile])
        target = self.logic.curve_lookup(temperature, curve, sorted(curve), settings["stepped"])
        if settings["mode"] == "fixed":
            target = settings["fixedRpm"]
        if temperature >= self.logic.PANIC_TEMP_C:
            target = self.logic.MAX_RPM
        elif temperature >= _HOT_TEMP:
            target = max(target, self.logic.PANIC_MIN_RPM)
        elif settings["mode"] == "curve" and settings["smoothing"] and self.target is not None and not resumed and profile == self.profile:
            target, self.last_temp, self.hold_ticks, _ = self.logic.apply_smoothing(
                temperature, self.last_temp, self.hold_ticks, target, self.target,
            )
            return target
        self.last_temp, self.hold_ticks = temperature, 0
        return target

    def _apply(self):
        try:
            if self.closed or not self.module_enabled or not self.settings["enabled"] or self.fault and self.override:
                self._release()
                self.target, self.telemetry = None, None
                self.fault = self.handoff_pending
                if not self.fault:
                    self.conflict = False
                return
            offset = self.suspend_offset()
            resumed = offset is not None and self.offset is not None and offset - self.offset >= self.suspend_threshold
            self.offset = offset
            if resumed:
                self.sensor = None
            temperature = self._temperature()
            fd = os.open(_PORT, os.O_RDWR)
            try:
                if not self._claim(fd):
                    return
                self._arm_restore_guard()
                self.conflict = False
                rpm = self._word(fd, _RPM_REGISTER)
                power = _POWER_MODES.get(self._ec(fd, _POWER_REGISTER), "shared")
                profile = power if self.settings["linked"] else "shared"
                target = self._desired_target(temperature, profile, resumed)
                self.recheck = (self.recheck + 1) % 10
                if target != self.target or resumed or self.recheck == 0:
                    if not self._set_target(fd, target):
                        self.target, self.telemetry = None, None
                        return
                self.target, self.profile = target, profile
                self.telemetry = {"temp": temperature, "rpm": rpm, "target": target, "power": power}
                self.fault = False
            finally:
                os.close(fd)
        except OSError as error:
            if not self.fault:
                self.logger.warning("Fan override interrupted: %s", error)
            self.target, self.telemetry, self.fault = None, None, True
            try:
                self._release()
            except OSError as release_error:
                self.logger.error("Could not release fan override: %s", release_error)

    def tick(self):
        with self.lock:
            active = self.module_enabled and self.settings["enabled"]
            if self.available and not self.closed and (active or self.override or self.ownership.is_file()):
                self._apply()
                return _INTERVAL if active or self.override or self.ownership.is_file() else None
            return None

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            try:
                self._apply()
            finally:
                # The independent guard waits on this lease. Even persistent
                # EC errors must let it take over while Decky is still alive.
                if self.lease is not None:
                    armed = self.guard_armed
                    self._unlock()
                    self.logger.error("Fan handoff unconfirmed, lease released (guard armed=%s)", armed)


if __name__ == "__main__":
    import signal

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # On a normal shutdown, systemd stops Decky first. Give the worker its
    # bounded stop window to acquire the released lock and restore the EC.
    signal.signal(signal.SIGTERM, lambda *_: None)
    FanControl(None, logging.getLogger(__name__), None, None, None)._restore_orphan()
