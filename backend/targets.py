"""Discover the Legion gamepad and switch it when Bazzite disables OGUI."""

from functools import lru_cache
import json
from pathlib import Path
import re
import shlex
import subprocess
import threading
import time


SERVICE = "org.shadowblip.InputPlumber"
ROOT = "/org/shadowblip/InputPlumber"
COMPOSITE_IFACE = "org.shadowblip.Input.CompositeDevice"
TARGET_IFACE = "org.shadowblip.Input.Target"
PRODUCT_NAME = Path("/sys/class/dmi/id/product_name")
TARGET_NAMES = {
    "xbox-elite": "Xbox One Elite",
    "ds5-edge": "DualSense Edge",
    "deck-uhid": "Steam Deck",
    "hori-steam": "Horipad Steam Controller",
}


@lru_cache(maxsize=1)
def composite_name():
    try:
        if PRODUCT_NAME.read_text(encoding="ascii").strip() == "83E1":
            return "Lenovo Legion Go"
    except (OSError, ValueError):
        pass
    return "Lenovo Legion Go 2"


def busctl(*args):
    return subprocess.check_output(["busctl", "--no-pager", "--timeout=3s", *args], text=True).strip()


def prop(path, interface, name):
    return shlex.split(busctl("get-property", SERVICE, path, interface, name))


def _read_string(path, interface, name, bus):
    if bus is not None:
        return bus.string_property(path, interface, name)
    _, value = prop(path, interface, name)
    return value


def composite_paths(bus=None, *, call=busctl):
    # A recursive tree can fail on unrelated devices removed mid-switch.
    if bus is None:
        xml, = json.loads(call("--json=short", "call", SERVICE, ROOT,
                               "org.freedesktop.DBus.Introspectable", "Introspect"))["data"]
    else:
        xml = bus.string_reply(SERVICE, ROOT, "org.freedesktop.DBus.Introspectable", "Introspect")
    # Decky's bundled Python omits the XML parser.
    if not xml.rstrip().endswith("</node>"):
        raise RuntimeError("Réponse D-Bus incomplète.")
    names = re.findall(r"""<node\s+name=["'](CompositeDevice[0-9]+)["']\s*/?>""", xml)
    return [ROOT + "/" + name for name in names]


def composite(bus=None):
    name = composite_name()
    candidates = composite_paths(bus)
    paths = []
    for line in candidates:
        path = line.strip()
        if re.fullmatch(ROOT + r"/CompositeDevice\d+", path):
            if _read_string(path, COMPOSITE_IFACE, "Name", bus) == name:
                paths.append(path)
    if len(paths) != 1:
        raise RuntimeError(f"Manette {name} introuvable ou ambiguë.")
    return paths[0]


def current(bus=None):
    return _current(composite(bus), bus)


def _current(path, bus=None):
    devices = (prop(path, COMPOSITE_IFACE, "TargetDevices")[2:] if bus is None
               else bus.string_array_property(path, COMPOSITE_IFACE, "TargetDevices"))
    gamepads = [path for path in devices if re.fullmatch(ROOT + r"/devices/target/gamepad\d+", path)]
    if len(gamepads) != 1:
        raise RuntimeError("Manette virtuelle active introuvable ou ambiguë.")
    gamepad = gamepads[0]
    device_type = _read_string(gamepad, TARGET_IFACE, "DeviceType", bus)
    name = TARGET_NAMES.get(device_type)
    if name is None:
        name = _read_string(gamepad, TARGET_IFACE, "Name", bus)
    return device_type, name


DIRECT_TARGETS = ("xbox-elite", "ds5-edge", "deck-uhid")


OGUI_OVERRIDE = ".config/gamescope-session-plus/sessions.d/ogui-steam"
PORTAL_SCRIPT = """#!/usr/bin/bash

STEAM_SESSION_FILE=/usr/share/gamescope-session-plus/sessions.d/steam
[[ -f "${STEAM_SESSION_FILE}" ]] && . "${STEAM_SESSION_FILE}"
"""


def os_id():
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("ID="):
                return line[3:].strip().strip("\"'")
    except OSError:
        pass
    return ""


def portal_enabled(home):
    # Avoid replacing a custom session script with the portal's override.
    if not home or os_id() != "bazzite" or not Path("/usr/bin/ujust").is_file():
        return None
    marker = Path(home) / OGUI_OVERRIDE
    try:
        if marker.is_symlink():
            return None
        if not marker.exists():
            return True
        if marker.is_file() and marker.stat().st_size == len(PORTAL_SCRIPT) and marker.read_bytes() == PORTAL_SCRIPT.encode():
            return False
    except OSError:
        pass
    return None


def direct_enabled(home, session_disabled=None):
    # This is the override created by Bazzite's configure-opengamepadui.
    # A missing extension, late heartbeat or slow startup is never sufficient.
    if session_disabled is None:
        session_disabled = os_id() == "steamos" or (home and (Path(home) / OGUI_OVERRIDE).is_file())
    if not session_disabled:
        return False
    try:
        for entry in Path("/proc").iterdir():
            if not entry.name.isdecimal():
                continue
            try:
                name = (entry / "comm").read_bytes().strip()
            except (FileNotFoundError, ProcessLookupError):
                continue
            if name.startswith((b"opengamepad-ui", b"opengamepadui")):
                return False
    except OSError:
        return False
    return True


def _send(path, devices):
    busctl("call", SERVICE, path, COMPOSITE_IFACE, "SetTargetDevices",
           "as", str(len(devices)), *devices)


def _layout(path):
    paths = prop(path, COMPOSITE_IFACE, "TargetDevices")[2:]
    devices = [_read_string(p, TARGET_IFACE, "DeviceType", None) for p in paths]
    pads = [d for d in devices if d in DIRECT_TARGETS]
    if len(pads) != 1 or any(d not in (*DIRECT_TARGETS, "keyboard", "mouse", "touchpad") for d in devices):
        raise RuntimeError("Unexpected InputPlumber layout")
    return [pads[0], *(d for d in devices if d != pads[0])]


def _requested_layout(target):
    devices = [target, "keyboard", "mouse"]
    if target == "xbox-elite":
        devices.append("touchpad")
    return devices


def _confirmed(path, devices):
    # SetTargetDevices returns before the replacement gamepad exists.
    for _ in range(20):
        time.sleep(.1)
        try:
            if sorted(_layout(path)) == sorted(devices):
                return True
        except (RuntimeError, ValueError, subprocess.SubprocessError):
            continue
    return False


class DirectController:
    """Keep the original layout for module disable/unload, including the touchpad."""

    def __init__(self, home):
        self.home = home
        self.session_disabled = None
        self.original = None
        self.applied = ""
        self.lock = threading.Lock()

    def _switch(self, path, before, after):
        if not direct_enabled(self.home, self.session_disabled):
            raise RuntimeError("Direct control unavailable")
        for switch in Path("/sys/bus/hid/drivers/hid-lenovo-go").glob("*:17EF:*/fps_switch_status"):
            if switch.read_text().strip() != "gamepad":
                raise RuntimeError("FPS mode")
        try:
            _send(path, after)
        except subprocess.SubprocessError:
            # A lost reply can still mean the replacement succeeded.
            pass
        if _confirmed(path, after):
            return
        if direct_enabled(self.home, self.session_disabled) and composite() == path:
            try:
                now = _current(path)[0]
            except (RuntimeError, ValueError, subprocess.SubprocessError):
                now = None
            if now is None or now == after[0]:
                _send(path, before)
                _confirmed(path, before)
        raise RuntimeError("InputPlumber did not confirm the requested controller")

    def select(self, target):
        if target not in DIRECT_TARGETS:
            raise ValueError("Unsupported controller")
        with self.lock:
            path = composite()
            before = _layout(path)
            devices = _requested_layout(target)
            if sorted(before) != sorted(devices):
                self._switch(path, before, devices)
                if self.original is None:
                    self.original = before
                self.applied = target
            return before[0]

    def restore(self):
        with self.lock:
            if self.original is None:
                return
            if direct_enabled(self.home, self.session_disabled):
                path = composite()
                before = _layout(path)
                if before[0] == self.applied and sorted(before) != sorted(self.original):
                    self._switch(path, before, self.original)
            self.original = None
            self.applied = ""
