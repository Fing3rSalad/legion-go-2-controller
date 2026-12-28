#!/usr/bin/env python3
"""Relais expérimental orientation Legion Go 2 / Bazzite / InputPlumber.
Lecture HID seule, injection DBus ad, restauration des filtres à la sortie.
Les offsets HID sont documentés dans le projet BSD-3-Clause LegionGo2Companion;
implémentation autonome. Aucune installation ni modification de sysfs.
"""
import argparse
from contextlib import contextmanager
import ctypes as C
import errno
import fcntl
import importlib.util
import json
import tempfile
import math
import os
import re
import select
import shlex
import signal
import statistics
import struct
import subprocess
import sys
import time
import threading
from pathlib import Path

if __package__:
    from . import targets
elif __name__ == "__main__":
    import targets
else:
    # Decky loads relay.py by filename without adding its directory to sys.path.
    _spec = importlib.util.spec_from_file_location("gyro_selector_targets", Path(__file__).with_name("targets.py"))
    targets = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(targets)

class RelayError(RuntimeError):
    def __init__(self, ui_status, detail):
        super().__init__(detail)
        self.ui_status = ui_status


SERVICE = "org.shadowblip.InputPlumber"
IFACE = "org.shadowblip.Input.CompositeDevice"
DBUS_SERVICE = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"
IMU = {f"{k}:{s}" for k in ("Gyroscope", "Accelerometer")
       for s in ("Left", "Right", "Center")}
SIDES = ("left", "right")
OFFSETS = {"left": ((41, 43, 45), (35, 37, 39)),
           "right": ((56, 54, 58), (50, 48, 52))}
STOP = False
JOURNAL = Path("/run/legion-go-2-gyro-relay.json")
LOCK = Path("/run/lock/legion-go-2-gyro-relay.lock")

def stop(*_):
    global STOP
    STOP = True

def follow_decky_parent(expected_pid):
    # Ask Linux to deliver SIGTERM even if Decky has to kill the plugin backend.
    prctl = C.CDLL(None, use_errno=True).prctl
    prctl.argtypes = [C.c_int, C.c_ulong, C.c_ulong, C.c_ulong, C.c_ulong]
    prctl.restype = C.c_int
    set_parent_death_signal = 1
    if prctl(set_parent_death_signal, signal.SIGTERM, 0, 0, 0) != 0:
        error = C.get_errno()
        raise OSError(error, os.strerror(error))
    # The backend may already have exited before prctl was set.
    return os.getppid() == expected_pid and not STOP


def busctl(*args):
    return subprocess.check_output(["busctl", "--no-pager", "--timeout=3s", *args],
                                   text=True).strip()

def prop(path, name):
    return busctl("get-property", SERVICE, path, IFACE, name)

def parse_map(text):
    t = shlex.split(text)
    if not t or t[0] != "a{sas}":
        raise RuntimeError("Format des filtres inattendu")
    n, i, out = int(t[1]), 2, {}
    for _ in range(n):
        key, count = t[i], int(t[i+1])
        i += 2
        if key in out or count < 0 or i+count > len(t):
            raise RuntimeError("Carte des filtres invalide")
        out[key] = sorted(t[i:i+count])
        i += count
    if i != len(t):
        raise RuntimeError("Carte des filtres incomplète")
    return out

def write_map(path, mapping):
    args = [str(len(mapping))]
    for key, values in sorted(mapping.items()):
        args += [key, str(len(values)), *values]
    busctl("set-property", SERVICE, path, IFACE, "FilteredEvents", "a{sas}", *args)

def owner():
    return busctl("call", DBUS_SERVICE, DBUS_PATH, DBUS_SERVICE, "GetNameOwner", "s", SERVICE)

def _composite_paths():
    return targets.composite_paths(call=busctl)

def discover(require_motion_target=True, *, composite_name="Lenovo Legion Go 2"):
    paths = _composite_paths()
    candidates = []
    for path in paths:
        path = path.strip()
        if shlex.split(prop(path, "Name"))[-1] != composite_name:
            continue
        if require_motion_target:
            caps = set(shlex.split(prop(path, "TargetCapabilities"))[2:])
            if not {"Gyroscope:Center", "Accelerometer:Center"} <= caps:
                raise RuntimeError("Cible incompatible. Sélectionne deck-uhid dans OGUI.")
        for source, events in parse_map(prop(path, "FilterableEvents")).items():
            if IMU <= set(events) and re.fullmatch(r"hidraw://hidraw\d+", source):
                name = source.split("//")[1]
                info = (Path("/sys/class/hidraw") / name / "device/uevent").read_text()
                if re.search(r"HID_ID=0003:000017EF:000061E[B-E]", info, re.I):
                    candidates.append((path, source, "/dev/" + name))
    if len(candidates) != 1:
        raise RuntimeError("Un unique contrôleur HID Legion Go 2 n'a pas été identifié.")
    return candidates[0]

def attachment(packet, side):
    # Confirmé sur le matériel : état propre à chaque poignée.
    # Les deux champs doivent être cohérents; sinon retourner "unknown".
    i, j = (6,12) if side == "left" else (8,13)
    # Masquer uniquement les bits confirmés, indépendamment des autres flags.
    a,b = packet[i]&0x05, packet[j]&0x01
    if (a,b) == (0x04,0):
        return "portable"
    if (a,b) == (0x01,1):
        return "detached"
    return "unknown"

class AttachmentTracker:
    """Confirme un état pendant 200 ms, sans bloquer la boucle HID."""
    def __init__(self):
        self.stable = {s:"unknown" for s in SIDES}
        self.pending = {s:("unknown",0.0) for s in SIDES}

    def update(self, states, now):
        for side in SIDES:
            state = states[side]
            if self.pending[side][0] != state:
                self.pending[side] = (state,now)
            if state != self.stable[side] and now-self.pending[side][1] >= .2:
                self.stable[side] = state
                label = {"portable":"attaché","detached":"détaché","unknown":"indéterminé"}
                print(f"ATTACHEMENT {side} : {label[state]}",flush=True)

def orient(gyro, profile, roll_mix=1.0):
    # Repère D-Bus v3 : X tangage, Y lacet, Z roulis
    # (hypothèse à valider en mode attaché). Accéléromètre inchangé.
    x,y,z = gyro
    if profile == "portable":
        return x, y-roll_mix*z, 0.0
    if profile == "detached":
        return x, y, 0.0
    return gyro

def is_motion_report(packet):
    return len(packet) in (60, 64) and packet[:3] == b"\x04\x3c\x74"


def decode(packet):
    if not is_motion_report(packet):
        return None
    result = {side: tuple(tuple(struct.unpack_from(">h", packet, off)[0]
                                for off in group) for group in offsets)
              for side, offsets in OFFSETS.items()}
    result["attachment"] = {side: attachment(packet, side) for side in SIDES}
    return result

def read_latest(fd, wait=0.1, *, decoder=decode):
    if not select.select([fd], [], [], wait)[0]:
        return None
    last = None
    for _ in range(64):
        try:
            p = os.read(fd, 64)
        except BlockingIOError:
            break
        if not p:
            raise OSError(errno.ENODEV, "Contrôleur HID déconnecté")
        decoded = decoder(p)
        if decoded is not None:
            last = decoded
    return last


def decode_controller_batteries(packet):
    if not is_motion_report(packet):
        return None
    # HID battery fields documented by Handheld Daemon and verified on Go 2.
    # A zero level can accompany a powered-off handle.
    return {side: packet[offset] for side, offset in (("left", 5), ("right", 7))
            if attachment(packet, side) == "detached" and 0 < packet[offset] <= 100}


def read_controller_batteries(composite_name):
    try:
        _, _, device = discover(require_motion_target=False, composite_name=composite_name)
        fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            deadline = time.monotonic() + 0.18
            while (remaining := deadline - time.monotonic()) > 0:
                batteries = read_latest(fd, remaining, decoder=decode_controller_batteries)
                if batteries is not None:
                    return batteries
        finally:
            os.close(fd)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return {}

class SD:
    """Appels sd-bus natifs, pas de processus busctl à chaque échantillon."""
    def __init__(self, user=False):
        self.lib = C.CDLL("libsystemd.so.0")
        ptr, string, integer = C.c_void_p, C.c_char_p, C.c_int
        def bind(name, args, rest=integer):
            fn = getattr(self.lib, name)
            fn.argtypes, fn.restype = args, rest
            return fn
        self.open = bind("sd_bus_open_user" if user else "sd_bus_open_system", [C.POINTER(ptr)])
        self.unref = bind("sd_bus_unref", [ptr], ptr)
        self.msg_new = bind("sd_bus_message_new_method_call", [ptr,C.POINTER(ptr),string,string,string,string])
        self.msg_append = bind("sd_bus_message_append", [ptr,string])
        self.container = bind("sd_bus_message_open_container", [ptr,C.c_char,string])
        self.append_array = bind("sd_bus_message_append_array", [ptr,C.c_char,ptr,C.c_size_t])
        self.close_container = bind("sd_bus_message_close_container", [ptr])
        self.enter_container = bind("sd_bus_message_enter_container", [ptr,C.c_char,string])
        self.read_basic = bind("sd_bus_message_read_basic", [ptr,C.c_char,ptr])
        self.msg_unref = bind("sd_bus_message_unref", [ptr], ptr)
        self.call = bind("sd_bus_call", [ptr,ptr,C.c_uint64,ptr,C.POINTER(ptr)])
        self.bus = ptr()
        self.check(self.open(C.byref(self.bus)))

    @staticmethod
    def check(code):
        if code < 0:
            raise OSError(-code, os.strerror(-code))

    def message(self, path, event, values):
        msg = C.c_void_p()
        self.check(self.msg_new(self.bus, C.byref(msg), SERVICE.encode(), path.encode(),
                                IFACE.encode(), b"SendEvent"))
        try:
            self.check(self.msg_append(msg, b"s", C.c_char_p(event.encode())))
            self.check(self.container(msg, b"v", b"ad"))
            array = (C.c_double * 3)(*values)
            self.check(self.append_array(msg, b"d", C.cast(array, C.c_void_p), C.sizeof(array)))
            self.check(self.close_container(msg))
            return msg
        except BaseException:
            self.msg_unref(msg)
            raise

    def send(self, path, event, values):
        msg = self.message(path, event, values)
        reply = C.c_void_p()
        try:
            self.check(self.call(self.bus, msg, 250000, None, C.byref(reply)))
        finally:
            if reply:
                self.msg_unref(reply)
            self.msg_unref(msg)

    @contextmanager
    def _reply(self, destination, path, interface, method, signature, *args):
        msg = C.c_void_p()
        reply = C.c_void_p()
        self.check(self.msg_new(self.bus, C.byref(msg), destination.encode(), path.encode(),
                                interface.encode(), method.encode()))
        try:
            if signature:
                self.check(self.msg_append(msg, signature, *(C.c_char_p(arg.encode()) for arg in args)))
            self.check(self.call(self.bus, msg, 3_000_000, None, C.byref(reply)))
            yield reply
        finally:
            if reply:
                self.msg_unref(reply)
            self.msg_unref(msg)

    def _enter(self, reply, kind, contents):
        if self.enter_container(reply, kind, contents) <= 0:
            raise RuntimeError("Réponse D-Bus mal formée.")

    def _read_string(self, reply, kind):
        value = C.c_char_p()
        result = self.read_basic(reply, kind, C.byref(value))
        self.check(result)
        return value.value.decode() if result else None

    def string_reply(self, destination, path, interface, method, signature=None, *args, variant=False):
        with self._reply(destination, path, interface, method, signature, *args) as reply:
            if variant:
                self._enter(reply, b"v", b"s")
            value = self._read_string(reply, b"s")
            if value is None:
                raise RuntimeError("Réponse D-Bus sans chaîne.")
            return value

    def inputplumber_owner(self):
        name = self.string_reply(DBUS_SERVICE, DBUS_PATH, DBUS_SERVICE, "GetNameOwner", b"s", SERVICE)
        # The recovery journal also needs to work with releases that used busctl.
        return f's "{name}"'

    def string_property(self, path, interface, name):
        return self.string_reply(SERVICE, path, "org.freedesktop.DBus.Properties",
                                 "Get", b"ss", interface, name, variant=True)

    def string_array_property(self, path, interface, name):
        with self._reply(SERVICE, path, "org.freedesktop.DBus.Properties",
                         "Get", b"ss", interface, name) as reply:
            self._enter(reply, b"v", b"as")
            self._enter(reply, b"a", b"s")
            return list(iter(lambda: self._read_string(reply, b"s"), None))

    def profile_name(self, path):
        return self.string_property(path, IFACE, "ProfileName")

    def close(self):
        if self.bus:
            self.unref(self.bus)
            self.bus = C.c_void_p()

def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".gyro-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(value, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def recover():
    """Only restore a filter map previously owned by this relay."""
    if not JOURNAL.exists():
        return
    j = json.loads(JOURNAL.read_text())
    path = j["path"]
    if not re.fullmatch(r"/org/shadowblip/InputPlumber/CompositeDevice\d+", path):
        raise RuntimeError("Journal invalide")
    if owner() != j["owner"]:
        JOURNAL.unlink()  # A restarted InputPlumber doesn't own our old map.
        return
    # Après un débranchement, l'ancien objet composite peut disparaître.
    # Ne pas écrire ses filtres sur un nouvel objet : oublier uniquement un
    # journal dont l'objet est absent d'un inventaire D-Bus réussi.
    paths = _composite_paths()
    if path not in paths:
        JOURNAL.unlink()
        return
    current = parse_map(prop(path, "FilteredEvents"))
    if current == j["active"]:
        write_map(path, j["baseline"])
        for _ in range(20):
            if parse_map(prop(path, "FilteredEvents")) == j["baseline"]:
                break
            time.sleep(.05)
        else:
            raise RuntimeError("Restauration non confirmée")
    elif current != j["baseline"]:
        source = j.get("source")
        if source and source not in current:
            filterable = parse_map(prop(path, "FilterableEvents"))
            if source not in filterable:
                expected = IMU - {"Gyroscope:Center", "Accelerometer:Center"}
                new_sources = [key for key, events in filterable.items()
                               if IMU <= set(events) and key.startswith("hidraw://")]
                if len(new_sources) == 1 and set(current.get(new_sources[0], [])) & IMU == expected:
                    JOURNAL.unlink()
                    return
        raise RuntimeError("Les filtres ont été changés par une autre application ou une reconnexion; restauration refusée.")
    JOURNAL.unlink()

def calibration_valid(data):
    return isinstance(data, dict) and set(data) == set(SIDES) and all(
        isinstance(data[s], (tuple,list)) and len(data[s]) == 3 and
        all(isinstance(v,(int,float)) and math.isfinite(v) and abs(v) <= 1500 for v in data[s])
        for s in SIDES)

def calibrate(fd, seconds=3):
    data = {s: [] for s in SIDES}
    print("CALIBRATION WAIT : pose les contrôleurs. Début dans 5 secondes.", flush=True)
    settle_end = time.monotonic() + 5
    while time.monotonic() < settle_end:
        if STOP:
            raise InterruptedError("Test interrompu")
        read_latest(fd, .05)
    print("CALIBRATION MEASURE : garde les contrôleurs immobiles pendant 3 secondes.", flush=True)
    end = time.monotonic() + seconds
    while time.monotonic() < end and not STOP:
        p = read_latest(fd)
        if p:
            for side in SIDES:
                data[side].append(p[side][0])
    if STOP:
        raise InterruptedError("Test interrompu")
    biases = {}
    for side in SIDES:
        gy = data[side]
        if len(gy) < 30:
            raise RuntimeError(f"Pas assez de rapports HID ({side}).")
        cols = [sorted(v) for v in zip(*gy)]
        # Rejeter une calibration pendant laquelle l'utilisateur a bougé.
        if any(v[int(.95*(len(v)-1))]-v[int(.05*(len(v)-1))]>200 for v in cols):
            raise RuntimeError(f"Contrôleur {side} en mouvement pendant la calibration; recommencer.")
        biases[side] = tuple(statistics.median(v) for v in cols)
    if not calibration_valid(biases):
        raise RuntimeError("Biais gyro hors plage; recommencer immobile.")
    print(f"Calibration OK : {biases}", flush=True)
    return biases

def motion(side, g, a, bias, gain=1.0):
    """Measured on Legion Go 2 83N0, IP 0.84, deck-uhid, 2026-12-04.
    Native target gyro = -0.5*(L+R); target accel L=(-2X,+2Y,-2Z),
    R=(-2X,-2Y,-2Z). D-Bus -> target: (X,-Z,Y).
    The selected single handle has full weight, both are averaged.
    """
    x,y,z = (v-b for v,b in zip(g,bias))
    gyro = (-x*gain/938.75, -z*gain/938.75, y*gain/938.75)
    x,y,z = a
    scale = 9.80665 / 4096
    accel = (-x*scale, -z*scale, (-y if side=="left" else y)*scale)
    return gyro, accel

def gyro_frame(packet, biases, now, output=None):
    sensors = {
        side: {"rate": motion(side, *packet[side], biases[side])[0],
               "attachment": packet["attachment"][side]}
        for side in SIDES
    }
    return {"time": now, "sensors": sensors, "output": output}


class GyroReader:
    """Read-only access when Decky is not running the motion relay."""

    def __init__(self, bias_file, *, composite_name="Lenovo Legion Go 2"):
        self.bias_file = bias_file
        self.composite_name = composite_name
        self.device = None
        self.next_discovery = 0
        self.last_packet = 0
        self.biases = dict.fromkeys(SIDES, (0, 0, 0))

    def sample(self):
        try:
            if self.device is None:
                now = time.monotonic()
                if now < self.next_discovery:
                    return None
                self.next_discovery = now + 1
                _, _, self.device = discover(require_motion_target=False, composite_name=self.composite_name)
                self.last_packet = now
                self.biases = dict.fromkeys(SIDES, (0, 0, 0))
                if self.bias_file is not None:
                    try:
                        biases = json.loads(self.bias_file.read_text())
                        if calibration_valid(biases):
                            self.biases = biases
                    except (OSError, ValueError):
                        pass
            fd = os.open(self.device, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                packet = read_latest(fd, wait=.04)
            finally:
                os.close(fd)
            if packet:
                self.last_packet = time.monotonic()
                return gyro_frame(packet, self.biases, self.last_packet)
            if time.monotonic() - self.last_packet > .5:
                self.device = None
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, IndexError):
            self.device = None
        return None


class LegacyFilterRouting:
    """Direct event filters for the standalone diagnostic mode."""
    def __init__(self, path, source, original_owner, baseline):
        self.path, self.source, self.owner = path, source, original_owner
        self.baseline = baseline
        self.active = {**baseline, source: sorted(set(baseline.get(source, [])) | IMU)}
        self.changed = False
        self.done = threading.Event()
        self.error = None
        self.thread = None

    def start(self):
        # A lost D-Bus reply can hide a successful write.
        atomic_json(JOURNAL, {"path": self.path, "owner": self.owner, "source": self.source,
                              "baseline": self.baseline, "active": self.active})
        self.changed = True
        write_map(self.path, self.active)
        for _ in range(20):
            if parse_map(prop(self.path, "FilteredEvents")) == self.active:
                break
            time.sleep(.05)
        else:
            raise RelayError("filterFailed", "InputPlumber n'a pas confirmé le filtrage")
        self.thread = threading.Thread(target=self._watch, name="gyro-watchdog", daemon=True)
        self.thread.start()

    def _watch(self):
        while not self.done.wait(1.0):
            try:
                if owner() != self.owner or parse_map(prop(self.path, "FilteredEvents")) != self.active:
                    raise RuntimeError("InputPlumber ou les filtres ont changé; arrêt par sécurité.")
            except Exception as exc:
                self.error = exc
                return

    def check(self):
        if self.error is not None:
            raise RuntimeError(f"Vérification InputPlumber : {self.error}")

    def close(self, sd):
        self.done.set()
        # Vérifications en lecture seule : pas de concurrence avec la restauration.
        if self.thread is not None:
            self.thread.join(timeout=0.1)
        if self.changed:
            try:
                if owner() == self.owner and parse_map(prop(self.path, "FilteredEvents")) == self.active:
                    try:
                        sd.send(self.path, "Gyroscope:Center", (0, 0, 0))
                    except OSError:
                        pass
                recover()
                print("Filtres d'origine restaurés.", flush=True)
            except Exception as error:
                print(f"ATTENTION : restauration non confirmée : {error}", file=sys.stderr)


class Timing:
    """Mesure le débit et les pauses du relais; pas de journal par échantillon."""
    def __init__(self, start):
        self.t0 = self.last = start
        self.n = self.long_gaps = 0
        self.gap_max = self.send_max = 0.0

    def record(self, read, sent):
        gap = (read - self.last) * 1000
        self.last = read
        self.n += 1
        self.long_gaps += gap > 40
        self.gap_max = max(self.gap_max, gap)
        self.send_max = max(self.send_max, (sent - read) * 1000)

    def report(self, now):
        elapsed = now-self.t0
        print(f"DIAG : {self.n/max(elapsed, .001):.1f} Hz | intervalle max {self.gap_max:.1f} ms | pauses >40 ms {self.long_gaps} | calcul+DBus max {self.send_max:.1f} ms", flush=True)
        last = self.last
        self.__init__(now)
        self.last = last


def run_buttons_only(profile_route, buttons, seconds):
    from steam_keyboard import KeyboardShortcut

    keyboard = KeyboardShortcut() if "SteamKeyboard" in buttons.values() else None
    sd = SD()
    try:
        from system_events import SystemEvents

        # A signal must interrupt even an indefinite wait (Python retries select).
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        previous = signal.set_wakeup_fd(write_fd)
        events = None
        retry_at = 0

        def subscribe():
            nonlocal events, retry_at
            try:
                events = SystemEvents()
                events.drain()
            except (OSError, AttributeError) as error:
                if events:
                    events.close()
                events = None
                if not retry_at:
                    print(f"DBus subscription unavailable: {error}", flush=True)
                retry_at = time.monotonic() + 2

        try:
            subscribe()
            # Recursive busctl tree can fail on disappearing virtual devices.
            # Only inspect the root and the matching composite via this bus.
            routing = profile_route.ProfileRouting(targets.composite(sd), sd.inputplumber_owner(), busctl, sd.inputplumber_owner, atomic_json,
                                                   mute_gyro=False, buttons=buttons, profile_name=sd.profile_name)
            deadline = time.monotonic() + seconds if seconds else None
            check_profile = True
            while not STOP:
                if check_profile and routing.ensure():
                    print("BUTTONS ACTIVE", flush=True)
                check_profile = False
                readers = [read_fd]
                timeout = None if events else max(0, retry_at - time.monotonic())
                if events:
                    readers.append(events.fd)
                if keyboard:
                    if keyboard.fd is None:
                        keyboard._open()
                    if keyboard.fd is not None:
                        readers.append(keyboard.fd)
                    elif events:
                        timeout = 2
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    timeout = min(timeout, remaining) if timeout is not None else remaining
                ready = select.select(readers, [], [], timeout)[0]
                if read_fd in ready:
                    os.read(read_fd, 4096)
                if STOP:
                    break
                if keyboard and keyboard.fd in ready:
                    keyboard.dispatch(lambda: print("OPEN STEAM KEYBOARD", flush=True))
                if events is None and time.monotonic() >= retry_at:
                    subscribe()
                    check_profile = True
                elif events and events.fd in ready:
                    check_profile = bool(events.drain())
        finally:
            signal.set_wakeup_fd(previous)
            os.close(read_fd)
            os.close(write_fd)
            if events:
                events.close()
    finally:
        if keyboard is not None:
            keyboard.close()
        sd.close()
        profile_route.BUTTON_COPY.unlink(missing_ok=True)
        # The temporary profile and /run journal disappear with the system.
        from system_events import system_stopping
        if STOP and system_stopping():
            print("System shutdown: leaving temporary profile to InputPlumber teardown.", flush=True)
        elif profile_route.recover(busctl, owner):
            print("Profil OpenGamepadUI restauré.", flush=True)


def main():
    from button_keys import ACTIONS, BUTTON_SOURCES

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=["native", "left", "right", "both"])
    parser.add_argument("--routing", choices=["filter", "profile"], default="filter")
    parser.add_argument("--decky-parent", type=int, help=argparse.SUPPRESS)
    for button in BUTTON_SOURCES:
        parser.add_argument(f"--{button}-key", dest=button, choices=ACTIONS)
    parser.add_argument("--seconds", type=int, default=180, help="Durée maximale du test (0 = continu, défaut 180)")
    parser.add_argument("--gyro-gain", type=float, default=1.0, help="Gain relatif")
    parser.add_argument("--bias-file", type=Path)
    parser.add_argument("--recalibrate", action="store_true")
    parser.add_argument("--diagnostic", action="store_true", help="Statistiques du flux toutes les 10 secondes")
    parser.add_argument("--gyro-monitor", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--cached-only", action="store_true")
    parser.add_argument("--orientation", choices=["original","auto","portable","detached"], default="original",
                        help="Orientation expérimentale; auto détecte l'attachement par poignée")
    parser.add_argument("--roll-mix", type=float, default=1.0, help="Poids signé du roulis en mode portable (défaut 1)")

    args = parser.parse_args()
    buttons = {button: getattr(args, button) for button in BUTTON_SOURCES if getattr(args, button)}
    if buttons and args.routing != "profile":
        parser.error("Les boutons configurés nécessitent le routage par profil.")
    if not (0 <= args.seconds <= 900 and math.isfinite(args.gyro_gain)
            and 0.05 <= args.gyro_gain <= 8 and math.isfinite(args.roll_mix) and -2 <= args.roll_mix <= 2):
        parser.error("Durée ou gain invalide")
    if os.geteuid() != 0:
        parser.error("Lancer avec sudo")
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    if args.decky_parent is not None and not follow_decky_parent(args.decky_parent):
        return
    # The lock also prevents two standalone or Decky relay instances.
    lockfd = os.open(LOCK, os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lockfd, fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError("Un autre relais gyro est déjà actif.")
    profile_routing = None
    if args.routing == "profile" or Path("/run/legion-go-2-gyro-profile.json").exists():
        try:
            import profile_route
        except ModuleNotFoundError as e:
            raise RuntimeError(f"Dépendance du routage gyro indisponible : {e.name}") from e

        if profile_route.recover(busctl, owner):
            print("Profil OpenGamepadUI restauré.", flush=True)
        profile_routing = profile_route if args.routing == "profile" else None
    recover()
    if args.source == "native":
        if buttons:
            if not STOP:
                run_buttons_only(profile_routing, buttons, args.seconds)
        else:
            print("Routage natif restauré.", flush=True)
        return
    if STOP:
        return
    path, source, device = discover()
    original_owner = owner()
    baseline = parse_map(prop(path, "FilteredEvents"))
    # N'intervenir que si l'état initial connu correspond aux deux capteurs combinés.
    expected = IMU - {"Gyroscope:Center", "Accelerometer:Center"}
    if set(baseline.get(source, [])) & IMU != expected:
        raise RuntimeError("Les filtres d'origine (gyro Center) ne sont pas actifs. Restaurer le réglage initial.")
    fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    sd = None
    legacy = None
    try:
        biases = None
        if args.bias_file and args.bias_file.is_file() and not args.recalibrate:
            try:
                cached = json.loads(args.bias_file.read_text())
                if calibration_valid(cached):
                    biases = cached
                    print("Calibration enregistrée utilisée.", flush=True)
            except (OSError,ValueError):
                pass
        if biases is None:
            if args.cached_only:
                raise RelayError("calibrationNeeded", "Calibre d'abord les gyroscopes manuellement.")
            biases = calibrate(fd)
            if STOP:
                return
            if args.bias_file:
                atomic_json(args.bias_file,biases)
        if STOP:
            return
        sd = SD()
        if owner() != original_owner or parse_map(prop(path, "FilteredEvents")) != baseline:
            raise RuntimeError("La configuration a changé pendant la calibration.")
        routing = None
        if profile_routing:
            routing = profile_routing.ProfileRouting(path, original_owner, busctl, sd.inputplumber_owner, atomic_json,
                                                      buttons=buttons, profile_name=sd.profile_name)
        else:
            legacy = LegacyFilterRouting(path, source, original_owner, baseline)
            legacy.start()
        selected = SIDES if args.source == "both" else (args.source,)
        start = time.monotonic()
        last = start
        timing = Timing(start)
        attachment_tracker = AttachmentTracker()
        next_check = start
        lost_at = None
        profile_retry_until = None
        started = routing is None
        monitor_until = next_monitor = start
        monitor = args.gyro_monitor
        if monitor:
            os.set_blocking(sys.stdin.fileno(), False)
        if started:
            print(f"ACTIVE {args.source} : {device} (Ctrl+C pour restaurer).", flush=True)
        while not STOP and (not args.seconds or time.monotonic() - start < args.seconds):
            now = time.monotonic()
            if legacy:
                legacy.check()
            if routing and now >= next_check:
                try:
                    if routing.ensure():
                        print("Isolation gyro réappliquée au profil OpenGamepadUI.", flush=True)
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    if profile_retry_until is None:
                        profile_retry_until = now + 5
                    if time.monotonic() >= profile_retry_until:
                        raise
                    time.sleep(.25)
                    continue
                profile_retry_until = None
                next_check = now + .5
            if fd is None:
                if now - lost_at >= 20:
                    raise RuntimeError("La source HID n’est pas revenue à temps.")
                try:
                    new_path, _, device = discover()
                    if new_path != path:
                        raise RuntimeError("Le périphérique composite a changé.")
                    fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    time.sleep(.25)
                    continue
                attachment_tracker = AttachmentTracker()
                last = now
            try:
                p = read_latest(fd)
            except OSError:
                if not routing:
                    raise
                p = None
                last = now - 2
            now = time.monotonic()
            if args.diagnostic and now - timing.t0 >= 10:
                timing.report(now)
            if p is None:
                if routing and now - last >= 1:
                    if lost_at is None:
                        lost_at = now
                        print("RECONNECTING Source gyro interrompue; attente de la manette.", flush=True)
                    os.close(fd)
                    fd = None
                elif not routing and now - last > 2:
                    raise RuntimeError("Plus de rapports HID; arrêt.")
                continue
            last = now
            if args.orientation == "auto":
                attachment_tracker.update(p["attachment"], now)
            gyro, accel = [], []
            for side in selected:
                g, a = p[side]
                mapped_g,mapped_a = motion(side,g,a,biases[side],args.gyro_gain)
                profile = attachment_tracker.stable[side] if args.orientation == "auto" else args.orientation
                gyro.append(orient(mapped_g, profile, args.roll_mix))
                accel.append(mapped_a)
            g = tuple(max(-34.8,min(34.8, sum(v)/len(v))) for v in zip(*gyro))
            a = tuple(max(-19.60,min(19.60, sum(v)/len(v))) for v in zip(*accel))
            sd.send(path, "Gyroscope:Center", g)
            sd.send(path, "Accelerometer:Center", a)
            if monitor and now >= next_monitor:
                next_monitor = now + .05
                command = os.read(sys.stdin.fileno(), 4096) if select.select([sys.stdin], [], [], 0)[0] else None
                if command:
                    monitor_until = now + 1
                elif command == b"":
                    monitor = False
                if now < monitor_until:
                    print("GYRO_TEST " + json.dumps(gyro_frame(p, biases, now, g)), flush=True)
            if not started or lost_at is not None:
                started = True
                lost_at = None
                print(f"ACTIVE {args.source} : {device} via profil.", flush=True)
            if args.diagnostic:
                timing.record(now, time.monotonic())
    finally:
        if legacy:
            legacy.close(sd)
        if profile_routing:
            try:
                if profile_routing.recover(busctl, owner):
                    print("Profil OpenGamepadUI restauré.", flush=True)
            except Exception as e:
                print(f"ATTENTION : restauration du profil non confirmée : {e}", file=sys.stderr)
        if sd:
            sd.close()
        if fd is not None:
            os.close(fd)

if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError, KeyError) as e:
        code = getattr(e, "ui_status", "")
        print(f"Erreur [{code}] : {e}" if code else f"Erreur : {e}", file=sys.stderr)
        sys.exit(1)
