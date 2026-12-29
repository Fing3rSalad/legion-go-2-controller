# SPDX-License-Identifier: BSD-3-Clause AND MIT
# Force-feedback test adapted from LegionGo2Companion, Copyright (c) 2026 Rayek.
"""Read and adjust the Lenovo driver's vibration and FPS mouse controls."""

from contextlib import contextmanager
import asyncio
import errno
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid


DRIVER = Path("/sys/bus/hid/drivers/hid-lenovo-go")
INPUT = Path("/sys/class/input")
PRODUCT = re.compile(r"0003:17EF:(61E[B-E])\.[0-9A-Fa-f]+")
INTENSITY = "rumble_intensity"
TOUCHPAD = "touchpad/vibration_enabled"
LEVELS = ("off", "low", "medium", "high")
FF_RUMBLE = 0x50
EV_FF = 0x15
EVIOCGID = 0x80084502
EVIOCSFF = 0x40304580
EVIOCRMFF = 0x40044581
ATTRIBUTES = {"intensity": INTENSITY, "touchpad": TOUCHPAD}


def supports_events():
    return sys.platform == "linux" and hasattr(socket, "AF_NETLINK")


def event_socket():
    # NETLINK_KOBJECT_UEVENT, kernel multicast group 1.
    sock = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, 15)
    try:
        sock.bind((0, 1))
        return sock
    except OSError:
        sock.close()
        raise


def controller_event(sock):
    message, sender = sock.recvfrom(8192)
    if sender[0] != 0:
        return False
    header, *fields = message.split(b"\0")
    action, _, path = header.partition(b"@")
    return (action in (b"bind", b"unbind") and b"SUBSYSTEM=hid" in fields
            and PRODUCT.fullmatch(os.fsdecode(path.rsplit(b"/", 1)[-1])) is not None)


@contextmanager
def listen(notify):
    loop = asyncio.get_running_loop()
    with event_socket() as sock:
        sock.setblocking(False)

        def receive():
            try:
                if controller_event(sock):
                    notify()
            except BlockingIOError:
                pass
            except OSError as error:
                if error.errno != errno.ENOBUFS:
                    raise
                notify()  # A burst overflowed the queue. Reconcile once.

        loop.add_reader(sock, receive)
        try:
            yield
        finally:
            loop.remove_reader(sock)


def read_setting(path):
    for attempt in range(3):
        try:
            return path.read_text(encoding="ascii").strip()
        except OSError as error:
            if error.errno != errno.ETIMEDOUT or attempt == 2:
                error.filename = str(path)
                error.strerror = f"read: {error.strerror}"
                raise
            time.sleep(.06)


def find_device(driver, attribute):
    candidates = [device for device in driver.glob("*")
                  if PRODUCT.fullmatch(device.name) and (device / attribute).is_file()]
    return candidates[0] if len(candidates) == 1 else None


def write_setting(path, desired):
    if read_setting(path) == desired:
        return
    try:
        path.write_text(desired + "\n", encoding="ascii")
    except OSError as error:
        error.filename = str(path)
        error.strerror = f"write: {error.strerror}"
        raise
    if read_setting(path) != desired:
        time.sleep(.06)
        if read_setting(path) != desired:
            raise RuntimeError(f"{path}: the Lenovo driver did not confirm the value")


class FpsDpi:
    def __init__(self, logger, lock, driver=DRIVER):
        self.logger = logger
        self.lock = lock
        self.driver = driver

    def update(self, dpi=None):
        with self.lock:
            device = find_device(self.driver, "fps_mode_dpi")
            status = {"dpi": None, "options": [], "failed": dpi is not None}
            if device is None:
                return status
            try:
                options = list(dict.fromkeys(map(int, read_setting(device / "fps_mode_dpi_index").split())))
                if not options or min(options) <= 0:
                    raise ValueError("Invalid FPS mouse DPI options")
                path = device / "fps_mode_dpi"
                status["options"] = options
                current = int(read_setting(path))
                status["dpi"] = current if current in options else None
                if dpi is not None:
                    if status["dpi"] is None or type(dpi) is not int or dpi not in options:
                        return status
                    write_setting(path, str(dpi))
                    status["dpi"] = dpi
                status["failed"] = False
            except (OSError, RuntimeError, ValueError) as error:
                self.logger.warning("Legion FPS mouse DPI: %s", error)
                status["failed"] = True
            return status


def _play_rumble(node, product):
    import fcntl

    # Lenovo's physical input endpoint on Bazzite x86-64.
    fd = os.open(node, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        identity = bytearray(8)
        fcntl.ioctl(fd, EVIOCGID, identity)
        _, vendor, actual_product, _ = struct.unpack("HHHH", identity)
        if (vendor, actual_product) != (0x17EF, product):
            raise RuntimeError("The Legion force feedback endpoint changed")
        duration, magnitude = 350, 0x6000
        effect = bytearray(struct.pack("<HhHHHHHxxHH28x", FF_RUMBLE, -1, 0, 0, 0,
                                       duration, 0, magnitude, magnitude))
        fcntl.ioctl(fd, EVIOCSFF, effect)
        effect_id = struct.unpack_from("<h", effect, 2)[0]
        if effect_id < 0:
            raise RuntimeError("The Lenovo driver rejected the vibration effect")
        try:
            os.write(fd, struct.pack("<qqHHi", 0, 0, EV_FF, effect_id, 1))
            time.sleep(duration / 1000)
        finally:
            try:
                os.write(fd, struct.pack("<qqHHi", 0, 0, EV_FF, effect_id, 0))
            finally:
                fcntl.ioctl(fd, EVIOCRMFF, effect_id)
    finally:
        os.close(fd)


class Vibration:
    def __init__(self, logger, driver=DRIVER, inputs=INPUT, journal=None):
        self.logger = logger
        self.driver = driver
        self.inputs = inputs
        self.lock = threading.Lock()
        self.journal = journal
        self.owner = uuid.uuid4().hex
        self.retiring = False

    def device(self):
        return find_device(self.driver, INTENSITY)

    def endpoint(self, device):
        product = PRODUCT.fullmatch(device.name)[1].lower()
        candidates = []
        for event in self.inputs.glob("event*"):
            desc = event / "device"
            try:
                if Path("/sys/devices/virtual") in desc.resolve().parents:
                    continue
                if (read_setting(desc / "id/vendor"), read_setting(desc / "id/product")) != ("17ef", product):
                    continue
                words = read_setting(desc / "capabilities/ff").split()
                mask = int("".join(word.zfill(16) for word in words), 16) if words else 0
                if mask & (1 << FF_RUMBLE):
                    candidates.append(Path("/dev/input") / event.name)
            except (OSError, ValueError):
                continue
        return candidates[0] if len(candidates) == 1 else None

    def _value(self, device, attribute):
        if device is not None:
            try:
                return read_setting(device / attribute)
            except OSError:
                pass
        return None

    def _offline(self, device):
        # The receiver still reports a valid intensity with both handles off.
        # 61ED alone is also a valid DInput device. Require explicit unknown
        # replies, never infer disconnection from a read error.
        return (device is not None and PRODUCT.fullmatch(device.name)[1] == "61ED"
                and all(self._value(device, attr) == "unknown" for attr in
                        (TOUCHPAD, "left_handle/rumble_mode", "right_handle/rumble_mode")))

    def _status(self, failed=False):
        device = self.device()
        if self._offline(device):
            device = None
        intensity = self._value(device, INTENSITY)
        touchpad = self._value(device, TOUCHPAD)
        return {"intensity": intensity if intensity in LEVELS else None,
                "touchpad": {"true": True, "false": False}.get(touchpad),
                "canTest": device is not None and intensity in LEVELS[1:] and self.endpoint(device) is not None,
                "failed": failed}

    def status(self):
        with self.lock:
            return self._status()

    @contextmanager
    def _profile_lock(self):
        with self.lock:
            if os.name == "posix":
                import fcntl

                with self.journal.with_suffix(".lock").open("a") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    yield
            else:
                yield

    def _record_global(self, settings, owner):
        if not settings:
            self.journal.unlink(missing_ok=True)
            return
        scratch = self.journal.with_suffix(".tmp")
        with scratch.open("w", encoding="ascii") as output:
            json.dump({"owner": owner, "global": settings}, output)
            output.flush()
            os.fsync(output.fileno())
        scratch.replace(self.journal)

    def apply_profile(self, desired, expected_owner=None, *, global_settings=None):
        """Return True on success, False on failure, None while waiting for HID reconnect."""
        # Retry the whole transaction so a replaced device is resolved again.
        delays = (0, .2, .5, 1)
        for attempt, delay in enumerate(delays, 1):
            if delay:
                time.sleep(delay)
            try:
                return self._apply_profile(desired, expected_owner, global_settings)
            except (OSError, RuntimeError, ValueError, KeyError) as error:
                if expected_owner is not None and not self.journal.is_file():
                    return True
                if isinstance(error, OSError) and error.errno in (
                        errno.EIO, errno.ENODEV, errno.ETIMEDOUT, errno.EBUSY, errno.EAGAIN) and attempt < len(delays):
                    self.logger.debug("Legion vibration retry: %s", error)
                    continue
                self.logger.warning("Legion vibration profile: %s", error)
                return False

    def _apply_profile(self, desired, expected_owner, global_settings):
        global_settings = {setting: str(value).lower() for setting, value in (global_settings or {}).items()}
        if expected_owner is None and not desired and not global_settings and not self.journal.is_file():
            return True
        with self._profile_lock():
            if self.retiring and expected_owner is None:
                return False
            try:
                saved = json.loads(self.journal.read_text(encoding="ascii"))
            except FileNotFoundError:
                saved = {"owner": None, "global": {}}
            if expected_owner is not None and saved["owner"] != expected_owner:
                return True
            baseline = saved["global"]
            if not desired and not baseline and not global_settings:
                return True
            device = self.device()
            if device is None:
                return False
            if self._offline(device):
                return None
            owner = self.owner if desired else saved["owner"]
            if baseline and saved["owner"] != owner:
                self._record_global(baseline, owner)
            for setting, attribute in ATTRIBUTES.items():
                path = device / attribute
                if setting in desired:
                    if setting not in baseline:
                        original = global_settings[setting] if setting in global_settings else read_setting(path)
                        allowed = LEVELS if setting == "intensity" else ("false", "true")
                        if original not in allowed:
                            return False
                        baseline[setting] = original
                        self._record_global(baseline, owner)
                    write_setting(path, str(desired[setting]).lower())
                elif setting in global_settings or setting in baseline:
                    write_setting(path, global_settings[setting] if setting in global_settings else baseline[setting])
                    if setting in baseline:
                        del baseline[setting]
                        self._record_global(baseline, owner)
            return True

    def restore_when_available(self, owner):
        # Subscribe before the first attempt so a reconnect cannot be missed.
        with event_socket() as sock:
            while not self.apply_profile({}, expected_owner=owner):
                while not controller_event(sock):
                    pass

    def schedule_restore(self):
        source = Path(__file__).read_text(encoding="utf-8")
        subprocess.run(["/usr/bin/systemd-run", "--quiet", "--collect", "--property=Type=exec",
                        "--description=Restore Legion vibration settings", "/usr/bin/python3", "-I", "-c",
                        source, str(self.journal), self.owner], check=True, timeout=3)

    def test(self):
        with self.lock:
            device = self.device()
            if device is None or self._offline(device) or self._value(device, INTENSITY) not in LEVELS[1:]:
                return self._status(failed=True)
            endpoint = self.endpoint(device)
            if endpoint is None:
                return self._status(failed=True)
            try:
                _play_rumble(endpoint, int(PRODUCT.fullmatch(device.name)[1], 16))
            except (OSError, RuntimeError) as error:
                self.logger.warning("Legion vibration test: %s", error)
                return self._status(failed=True)
            return self._status()


if __name__ == "__main__":
    import logging

    vibration = Vibration(logging.getLogger(), journal=Path(sys.argv[1]))
    vibration.restore_when_available(sys.argv[2])
