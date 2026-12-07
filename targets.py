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


def _read_string(path, interface, name, bus):
    if bus is not None:
        return bus.string_property(path, interface, name)
    _, value = prop(path, interface, name)
    return value


def composite(bus=None):
    if bus is None:
        candidates = busctl("tree", SERVICE, "--list").splitlines()
    else:
        xml = bus.string_reply(SERVICE, ROOT, "org.freedesktop.DBus.Introspectable", "Introspect")
        # Decky's bundled Python omits the XML parser. Only accept InputPlumber's
        # fixed composite object names from the root introspection response.
        names = re.findall(r"""<node\s+name=["'](CompositeDevice[0-9]+)["']\s*/?>""", xml)
        candidates = [ROOT + "/" + name for name in names]
    paths = []
    for line in candidates:
        path = line.strip()
        if re.fullmatch(ROOT + r"/CompositeDevice\d+", path):
            if _read_string(path, COMPOSITE_IFACE, "Name", bus) == "Lenovo Legion Go 2":
                paths.append(path)
    if len(paths) != 1:
        raise RuntimeError("Manette Legion Go 2 introuvable ou ambiguë.")
    return paths[0]


def current(bus=None):
    path = composite(bus)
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
