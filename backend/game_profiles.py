"""Validation and storage format for Steam app-specific controller settings."""

import asyncio
import ctypes
import os
import stat


async def wait_for_exit(path, game, uid):
    """Observe only new Steam removals. UI notifications remain the fallback."""
    signed = game if game < 2**31 else game - 2**32
    markers = tuple(f"] Remove {n} from running list".encode() for n in (signed, game))
    # Pin a regular session-owned log before opening it from the Decky process.
    pin = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        info = os.fstat(pin)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != uid:
            raise OSError("Unexpected Steam log")
        source = f"/proc/self/fd/{pin}"
        log = open(source, "rb", buffering=0)
    finally:
        os.close(pin)
    with log:
        log.seek(0, os.SEEK_END)
        libc = ctypes.CDLL(None, use_errno=True)
        fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        loop = asyncio.get_running_loop()
        changed = asyncio.Event()
        try:
            if libc.inotify_add_watch(fd, f"/proc/self/fd/{log.fileno()}".encode(), 0x2) < 0:
                raise OSError(ctypes.get_errno(), "inotify_add_watch")
            def receive():
                try:
                    os.read(fd, 65536)
                except BlockingIOError:
                    return
                changed.set()

            loop.add_reader(fd, receive)
            tail = b""
            while True:
                # Read once after subscribing to cover the seek/watch race.
                chunk = log.read(65536)
                if chunk:
                    lines = (tail + chunk).split(b"\n")
                    tail = lines.pop()[-128:]
                    if any(line.rstrip(b"\r").endswith(markers) for line in lines):
                        return
                    await asyncio.sleep(0)
                    continue
                await changed.wait()
                changed.clear()
        finally:
            loop.remove_reader(fd)
            os.close(fd)


MODES = {"native", "left", "right"}
CONTROLLERS = {"", "xbox-elite", "ds5-edge", "deck-uhid"}
VIBRATION_FIELDS = {"vibrationIntensity": "intensity", "vibrationTouchpad": "touchpad"}

def gyro_mode(value):
    if value == "both":
        return "native"
    return value if isinstance(value, str) and value in MODES else None


def vibration_settings(value):
    if not isinstance(value, dict) or set(value) - set(VIBRATION_FIELDS.values()):
        return None
    if "intensity" in value and value["intensity"] not in ("off", "low", "medium", "high"):
        return None
    if "touchpad" in value and type(value["touchpad"]) is not bool:
        return None
    return value.copy()


def app_id(value):
    if type(value) is int and 0 < value <= 0xFFFFFFFF:
        return str(value)
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 10:
        return app_id(int(value))
    return None


def profile(value, button_keys, cpu_validator=None):
    if not isinstance(value, dict):
        return None
    mode = gyro_mode(value.get("mode"))
    controller, buttons = (value.get(key) for key in ("controller", "buttons"))
    enabled = value.get("enabled", True)
    if mode is None:
        return None
    if not isinstance(controller, str) or controller not in CONTROLLERS:
        return None
    if not isinstance(buttons, dict) or type(enabled) is not bool:
        return None
    # Reset the retired beta screenshot action without discarding the game profile.
    buttons = {button: action for button, action in buttons.items()
               if button not in button_keys.BUTTON_SOURCES or action != "SteamScreenshot"}
    mappings = button_keys.configured_keys(buttons)
    if mappings != buttons:
        return None
    settings = {"mode": mode, "controller": controller, "buttons": mappings}
    vibration = vibration_settings(value.get("vibration", {}))
    if vibration is None:
        return None
    if vibration:
        settings["vibration"] = vibration
    if type(value.get("overlayGuard")) is bool:
        settings["overlayGuard"] = value["overlayGuard"]
    if type(value.get("dsu")) is bool:
        settings["dsu"] = value["dsu"]
    cpu = cpu_validator(value.get("cpu")) if cpu_validator is not None else None
    if cpu is not None:
        settings["cpu"] = cpu
    if not enabled:
        settings["enabled"] = False
    return settings


def load(values, button_keys, cpu_validator=None):
    result = {}
    if isinstance(values, dict):
        for key, value in values.items():
            game, settings = app_id(key), profile(value, button_keys, cpu_validator)
            if game and settings:
                result[game] = settings
    return result
