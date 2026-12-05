"""Read the virtual gamepad exposed by InputPlumber for the Legion Go 2."""

import re
import shlex
import subprocess


SERVICE = "org.shadowblip.InputPlumber"
ROOT = "/org/shadowblip/InputPlumber"
COMPOSITE_IFACE = "org.shadowblip.Input.CompositeDevice"
TARGET_IFACE = "org.shadowblip.Input.Target"
TARGET_NAMES = {
    "xbox-elite": "Xbox One Elite",
    "ds5-edge": "DualSense Edge",
    "deck-uhid": "Steam Deck",
    "hori-steam": "Horipad Steam Controller",
}


def busctl(*args):
    return subprocess.check_output(["busctl", "--no-pager", "--timeout=3s", *args], text=True).strip()


def prop(path, interface, name):
    return shlex.split(busctl("get-property", SERVICE, path, interface, name))


def composite():
    paths = []
    for line in busctl("tree", SERVICE, "--list").splitlines():
        path = line.strip()
        if re.fullmatch(ROOT + r"/CompositeDevice\d+", path):
            if prop(path, COMPOSITE_IFACE, "Name") == ["s", "Lenovo Legion Go 2"]:
                paths.append(path)
    if len(paths) != 1:
        raise RuntimeError("Manette Legion Go 2 introuvable ou ambiguë.")
    return paths[0]


def current():
    devices = prop(composite(), COMPOSITE_IFACE, "TargetDevices")[2:]
    gamepads = [path for path in devices if re.fullmatch(ROOT + r"/devices/target/gamepad\d+", path)]
    if len(gamepads) != 1:
        raise RuntimeError("Manette virtuelle active introuvable ou ambiguë.")
    gamepad = gamepads[0]
    _, device_type = prop(gamepad, TARGET_IFACE, "DeviceType")
    name = TARGET_NAMES.get(device_type)
    if name is None:
        _, name = prop(gamepad, TARGET_IFACE, "Name")
    return device_type, name
