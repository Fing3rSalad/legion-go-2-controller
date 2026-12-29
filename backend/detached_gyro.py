"""Supply missing center motion when neither Legion Go 2 handle is docked."""
from contextlib import closing
import math
import os
import re
import subprocess
import threading
import time


def needs_bridge(version):
    match = re.match(r"^(\d+)\.(\d+)\.", version)
    return bool(match and tuple(map(int, match.groups())) >= (0, 85))


def center(packet, mode):
    # InputPlumber 0.85+ averages only docked handles. Never compete with
    # that stream. After a USB reset one wireless handle can return first.
    if "portable" in packet["attachment"].values():
        return None
    samples = []
    for side in ("left", "right"):
        if mode not in ("native", side) or packet["attachment"][side] != "detached":
            continue
        # relay.decode returns the wire axes in X,Z,Y order on both sides.
        (x, z, y), (ax, az, ay) = packet[side]
        if not any((x, z, y, ax, az, ay)):
            continue
        samples.append((-x, -z, -y, -ax, az if side == "left" else -az, -ay))
    if not samples:
        return None
    values = [sum(axis) / len(samples) for axis in zip(*samples)]
    return (tuple(math.radians(v * .07) for v in values[:3]),
            tuple(v * 9.80665 / 4096 for v in values[3:]))


class DetachedGyro:
    def __init__(self, api, logger):
        self.api = api
        self.logger = logger
        self.mode = None
        self.stop = threading.Event()
        self.thread = None

    def configure(self, mode):
        self.mode = mode
        if mode and not self.stop.is_set() and not (self.thread and self.thread.is_alive()):
            self.thread = threading.Thread(target=self._run, name="detached-gyro", daemon=True)
            self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(.35)

    def _run(self):
        missing_since = None
        warned = False
        while not self.stop.is_set():
            if not self.mode:
                self.stop.wait(.2)
                continue
            try:
                with closing(self.api.SD()) as bus:
                    version = bus.string_property("/org/shadowblip/InputPlumber/Manager",
                                                  "org.shadowblip.InputManager", "Version")
                    if not needs_bridge(version):
                        return
                    path, _, device = self.api.discover()
                    fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                    try:
                        started = time.monotonic()
                        self._stream(bus, path, fd)
                    finally:
                        os.close(fd)
                        if time.monotonic() - started > .5:
                            missing_since = None
                            warned = False
                missing_since = None
                warned = False
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                # The USB interface can disappear briefly during a rail transition.
                # Both rails can cause successive 61EB/61ED re-enumerations.
                # Allow time for InputPlumber to claim each new interface.
                now = time.monotonic()
                if missing_since is None:
                    missing_since = now
                if now - missing_since > 6 and not warned and not self.stop.is_set() and self.mode:
                    self.logger.warning("Detached gyro: %s", error)
                    warned = True
                self.stop.wait(2 if warned else .12)

    def _stream(self, bus, path, fd):
        active = False
        last = time.monotonic()
        try:
            while self.mode and not self.stop.is_set():
                packet = self.api.read_latest(fd)
                if packet is None:
                    # A response to a Lenovo settings query is not a motion report.
                    if time.monotonic() - last < .35:
                        continue
                    raise RuntimeError("HID motion stream interrupted")
                last = time.monotonic()
                output = center(packet, self.mode)
                if output is None:
                    if active:
                        active = False
                        bus.send(path, "Gyroscope:Center", (0, 0, 0))
                    if "portable" in packet["attachment"].values():
                        self.stop.wait(.05)
                    continue
                if self.stop.is_set() or not self.mode:
                    break
                active = True
                bus.send(path, "Gyroscope:Center", output[0])
                bus.send(path, "Accelerometer:Center", output[1])
        finally:
            if active:
                bus.send(path, "Gyroscope:Center", (0, 0, 0))
