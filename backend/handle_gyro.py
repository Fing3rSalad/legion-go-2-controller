"""Select the Legion Go 2 motion sensors through the Lenovo HID driver."""

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid


JOURNAL = Path("/run/legion-go-2-handle-gyro.json")
RECOVERY_NAME = "gyro-baseline.json"
DRIVER = Path("/sys/bus/hid/drivers/hid-lenovo-go")
SIDES = ("left", "right")
PRODUCT_IDS = {"61EB", "61EC", "61ED", "61EE"}


class HandlesUnavailable(RuntimeError):
    """The controllers have yet to expose a usable IMU state."""


def handle_switches(driver):
    if not driver.is_dir():
        raise RuntimeError("The Lenovo HID driver is unavailable")
    candidates = []
    for device in driver.glob("*:17EF:*.*"):
        product = device.name.rsplit(":", 1)[1].split(".", 1)[0].upper()
        if product not in PRODUCT_IDS:
            continue
        switches = {side: device / f"{side}_handle" / "imu_enabled" for side in SIDES}
        if all(path.is_file() for path in switches.values()):
            candidates.append(switches)
    if not candidates:
        raise HandlesUnavailable("Waiting for the Lenovo controller IMU switches")
    if len(candidates) != 1:
        raise RuntimeError("Found multiple Legion Go 2 IMU devices")
    return candidates[0]


def read_switch(path):
    for attempt in range(3):
        try:
            value = path.read_text().strip()
            break
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO):
                raise HandlesUnavailable(f"IMU disconnected: {path}") from error
            if error.errno != errno.ETIMEDOUT or attempt == 2:
                raise
            time.sleep(.06)
    if value == "unknown":
        raise HandlesUnavailable(f"IMU not ready: {path}")
    if value not in ("true", "false"):
        raise RuntimeError(f"Unexpected IMU state in {path}: {value!r}")
    return value == "true"


def write_switch(path, enabled):
    try:
        path.write_text("true\n" if enabled else "false\n")
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO):
            raise HandlesUnavailable(f"IMU disconnected: {path}") from error
        raise
    if read_switch(path) != enabled:
        raise RuntimeError(f"Lenovo HID driver did not confirm the IMU state in {path}")


class HandleGyro:
    def __init__(self, atomic_json, journal=JOURNAL, driver=DRIVER,
                 suspend_offset=lambda: None, suspend_threshold=.5, recovery=None):
        self.atomic_json = atomic_json
        self.journal = journal
        self.recovery = recovery if recovery is not None else journal
        self.pending = journal.with_suffix(".pending")
        self.driver = driver
        self.suspend_offset = suspend_offset
        self.suspend_threshold = suspend_threshold
        self.confirmed = None
        self.confirmed_offset = None
        self.owns_settings = False

    @contextmanager
    def _exclusive(self):
        if os.name == "posix":
            import fcntl
            with self.journal.with_suffix(".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield
        else:
            yield

    def apply(self, mode, *, cancel_deferred=True):
        with self._exclusive():
            # A newly loaded plugin takes back ownership from deferred restoration.
            if cancel_deferred and not self.owns_settings:
                self.pending.unlink(missing_ok=True)
                self.owns_settings = True
            self._apply(mode)

    def schedule_restore(self):
        # Decky gives unload five seconds. Only the worker may wait for the HID lock.
        if not (self.recovery.is_file() or self.journal.is_file()):
            return
        token = uuid.uuid4().hex
        marker = self.pending.with_suffix(f".{token}.tmp")
        try:
            marker.write_text(token, encoding="ascii")
            marker.replace(self.pending)
            # PID 1 keeps the worker alive after Decky removes the plugin's files.
            source = Path(__file__).read_text(encoding="utf-8")
            subprocess.run(
                ["/usr/bin/systemd-run", "--quiet", "--collect", "--property=Type=exec",
                 "--description=Restore Legion Go 2 motion sensors", "/usr/bin/python3", "-I",
                 "-c", source, token, str(self.recovery)],
                check=True, timeout=3,
            )
        except (OSError, subprocess.SubprocessError):
            self.pending.unlink(missing_ok=True)
            raise
        finally:
            marker.unlink(missing_ok=True)

    def restore_when_ready(self, token):
        while True:
            with self._exclusive():
                try:
                    if self.pending.read_text(encoding="ascii") != token:
                        return
                except FileNotFoundError:
                    return
                try:
                    self._apply("native")
                except (OSError, RuntimeError):
                    pass
                else:
                    self.pending.unlink(missing_ok=True)
                    return
            time.sleep(5)

    def _apply(self, mode):
        baseline = None
        if self.recovery.is_file():
            baseline = json.loads(self.recovery.read_text(encoding="utf-8"))
        elif self.journal.is_file():
            baseline = json.loads(self.journal.read_text(encoding="utf-8"))
            if self.recovery != self.journal and mode != "native":
                self.atomic_json(self.recovery, baseline)
        elif mode == "native":
            self.confirmed = None
            return

        try:
            switches = handle_switches(self.driver)
            device = tuple((path, path.stat().st_ino) for path in switches.values())
        except FileNotFoundError as error:
            self.confirmed = None
            raise HandlesUnavailable("IMU disconnected during discovery") from error
        except (OSError, RuntimeError):
            self.confirmed = None
            raise
        offset = self.suspend_offset()
        resumed = (offset is not None and self.confirmed_offset is not None
                   and offset - self.confirmed_offset >= self.suspend_threshold)
        if self.confirmed == (mode, device) and not resumed:
            return
        self.confirmed = None
        current = {side: read_switch(path) for side, path in switches.items()}
        desired = baseline if mode == "native" else {
            side: mode in (side, "both") for side in SIDES
        }
        if desired != current:
            if baseline is None:
                # Save before writing. The settings directory survives a system reboot.
                self.atomic_json(self.recovery, current)
            attempted = []
            try:
                # Enable the newly selected sensor before disabling the other one.
                for side in sorted(SIDES, key=desired.get, reverse=True):
                    if desired[side] != current[side]:
                        attempted.append(side)
                        write_switch(switches[side], desired[side])
            except (OSError, RuntimeError) as error:
                for side in reversed(attempted):
                    try:
                        if read_switch(switches[side]) != current[side]:
                            write_switch(switches[side], current[side])
                    except (OSError, RuntimeError) as rollback_error:
                        error.add_note(f"Cannot restore the {side} IMU: {rollback_error}")
                raise
        if mode == "native":
            self.journal.unlink(missing_ok=True)
            if self.recovery != self.journal:
                self.recovery.unlink(missing_ok=True)
        else:
            self.confirmed = (mode, device)
            self.confirmed_offset = offset


if __name__ == "__main__":
    HandleGyro(None, recovery=Path(sys.argv[2])).restore_when_ready(sys.argv[1])
