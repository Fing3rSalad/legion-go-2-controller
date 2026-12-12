"""Read the Steam keyboard shortcut from InputPlumber's virtual keyboard."""

import os
from pathlib import Path
import select
import struct
import time


INPUT_EVENT = struct.Struct("@llHHi")
EV_KEY = 1
KEY_F24 = 194


def keyboard_presses(data):
    return sum((event_type, code, value) == (EV_KEY, KEY_F24, 1)
               for _, _, event_type, code, value in INPUT_EVENT.iter_unpack(data))


class KeyboardShortcut:
    def __init__(self):
        self.fd = None

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _open(self):
        candidates = []
        for event in Path("/sys/devices/virtual/input").glob("input*/event*"):
            try:
                if (event.parent / "name").read_text().strip() == "InputPlumber Keyboard":
                    candidates.append(event.name)
            except OSError:
                continue
        if len(candidates) == 1:
            try:
                self.fd = os.open(f"/dev/input/{candidates[0]}", os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                pass

    def wait(self, duration, on_press):
        if self.fd is None:
            self._open()
        if self.fd is None:
            time.sleep(duration)
            return

        deadline = time.monotonic() + duration
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                if not select.select([self.fd], [], [], remaining)[0]:
                    return
                data = os.read(self.fd, INPUT_EVENT.size * 32)
            except BlockingIOError:
                continue
            except OSError:
                self.close()
                return
            if not data:
                self.close()
                return
            for _ in range(keyboard_presses(data)):
                on_press()
