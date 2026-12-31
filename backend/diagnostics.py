"""Read-only diagnostic report helpers and the unprivileged export entry point."""

from datetime import datetime
from collections import Counter, deque
from threading import Lock
import time
import logging
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile


class SessionTrace:
    """Keep bounded transitions and counters. Export runs on a worker."""

    def __init__(self):
        self.started = time.monotonic()
        self.lock = Lock()
        self.events = deque(maxlen=80)
        self.counts = Counter()
        self.states = {}

    def count(self, name):
        with self.lock:
            self.counts[name] += 1

    def record(self, event, *, changes_only=False, **fields):
        with self.lock:
            if changes_only:
                if self.states.get(event) == fields:
                    return
                self.states[event] = fields
            elapsed = round((time.monotonic() - self.started) * 1000)
            self.events.append({"ms": elapsed, "event": event, **fields})

    def snapshot(self):
        with self.lock:
            return {"counts": dict(self.counts), "events": list(self.events)}


class RecentMessages(logging.Handler):
    """Keep recent plugin messages in memory until a report is requested."""

    def __init__(self):
        super().__init__(logging.INFO)
        self.messages = deque(maxlen=150)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))

    def emit(self, record):
        self.messages.append(self.format(record)[:1500])

    def snapshot(self, home, username):
        with self.lock:
            messages = tuple(self.messages)
        return [redact(message, home, username) for message in messages]


def redact(message, home, username):
    if home:
        message = message.replace(str(home), "<home>")
    message = re.sub(r"(?<![0-9])7656119[0-9]{10}(?![0-9])", "<steam-user>", message)
    message = re.sub(r"(?<=/userdata/)\d+(?=/)", "<account>", message)
    if username:
        message = re.sub(rf"(?<![\w-]){re.escape(username)}(?![\w-])", "<user>", message)
    rules = (
        (r"(?i)https?://[^\s'\"]+", "<url>"),
        (r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "<email>"),
        (r"(?i)\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", "<mac>"),
        (r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<ip>"),
        (r"(?i)(?<![\w:])(?:[0-9a-f]{1,4}:){2,}[0-9a-f]{0,4}(?![\w:])", "<address>"),
        (r"(?i)(\b(?:token|secret|password|authorization|cookie)\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+", r"\1<redacted>"),
    )
    for pattern, replacement in rules:
        message = re.sub(pattern, replacement, message)
    return message


def read_hardware(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None


def component_versions():
    packages = ("inputplumber", "opengamepadui", "powerstation", "decky-loader", "steamos-manager")
    pacman = Path("/usr/bin/pacman").is_file()
    command = (["/usr/bin/pacman", "-Q"] if pacman else
               ["/usr/bin/rpm", "-q", "--qf", "%{NAME} %{VERSION}-%{RELEASE}\\n"])
    try:
        # A partial result is expected when optional packages are absent.
        result = subprocess.run([*command, *packages], capture_output=True, text=True, timeout=1)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    return {name: version for line in result.stdout.splitlines()
            for name, sep, version in [line.partition(" ")]
            if sep and name in packages and version and " " not in version}


def python_dependencies():
    import importlib
    checks = {}
    for module in ("yaml", "dbus", "dbus.mainloop.glib", "gi", "Xlib.display",
                   "gi.repository.GLib", "gi.repository.GLibUnix", "gi.repository.Soup"):
        try:
            if module == "gi.repository.Soup":
                import gi
                gi.require_version("Soup", "3.0")
            importlib.import_module(module)
            checks[module] = "ok"
        except Exception as error:
            checks[module] = type(error).__name__
    return checks


def input_interfaces():
    # Only export method availability and interception mode, never profile contents.
    service = "org.shadowblip.InputPlumber"
    prefix = ["/usr/bin/busctl", "--system", "--no-pager", "--timeout=1s"]
    def query(*args):
        return subprocess.check_output([*prefix, *args], timeout=1, text=True, stderr=subprocess.DEVNULL)
    try:
        import json
        root = "/org/shadowblip/InputPlumber"
        xml = json.loads(query("--json=short", "call", service, root,
                               "org.freedesktop.DBus.Introspectable", "Introspect"))["data"][0]
        paths = [root + "/" + node for node in re.findall(r'<node\s+name="(CompositeDevice\d+)"', xml)]
        devices = {}
        for path in paths[:4]:
            data = query("introspect", service, path, "org.shadowblip.Input.CompositeDevice")
            mode = re.search(r"\.InterceptMode\s+property\s+u\s+(\d+)", data)
            name = re.search(r'\.Name\s+property\s+s\s+"([^"]+)"', data)
            devices[path.rsplit("/", 1)[1]] = {
                "legion": name[1] if name and name[1] in ("Lenovo Legion Go 2", "Lenovo Legion Go") else "other",
                "intercept": int(mode[1]) if mode else None,
                "methods": {key: bool(re.search(r"\." + key + r"\s+method\b", data))
                            for key in ("SetTargetDevices", "GetProfileYaml", "LoadProfileFromYaml")}}
        return {"count": len(paths), "devices": devices}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return {"error": type(error).__name__}


def steam_context():
    # Keep only presence, never the debugging URLs or other window titles.
    import http.client
    import json
    client = http.client.HTTPConnection("127.0.0.1", 8080, timeout=.5)
    try:
        client.request("GET", "/json/list")
        response = client.getresponse()
        if response.status != 200:
            return "http_error"
        contexts = json.loads(response.read(524288))
        return sum(1 for item in contexts if item.get("title") == "SharedJSContext"
                   and str(item.get("webSocketDebuggerUrl")).startswith("ws://127.0.0.1:8080/"))
    except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError) as error:
        return type(error).__name__
    finally:
        client.close()


def compatibility():
    import platform
    fields = ("ID", "VERSION_ID", "BUILD_ID", "VARIANT_ID")
    release = dict(line.split("=", 1) for line in (read_hardware("/etc/os-release") or "").splitlines()
                   if "=" in line and line.split("=", 1)[0] in fields)
    driver = Path("/sys/bus/hid/drivers/hid-lenovo-go")
    files = ("left_handle/imu_enabled", "right_handle/imu_enabled", "fps_switch_status",
             "fps_mode_dpi", "touchpad/vibration_enabled")
    paths = {"cpu_boost": "/sys/devices/system/cpu/cpufreq/boost", "fan_port": "/dev/port",
             "battery": "/sys/class/power_supply/BAT0/charge_types",
             "rings": "/sys/class/leds/go:rgb:joystick_rings", "x11_socket_0": "/tmp/.X11-unix/X0",
             "steam_pipe": Path.home() / ".steam/steam.pipe",
             "steam_remote": Path.home() / ".steam/root/ubuntu12_32/steam-runtime/amd64/usr/bin/steam-runtime-steam-remote"}
    return {
        "schema": 1, "os": {k: v.strip('"') for k, v in release.items()},
        "kernel": platform.release(), "system_python": platform.python_version(),
        "model": read_hardware("/sys/class/dmi/id/product_name"),
        "bios": read_hardware("/sys/class/dmi/id/bios_version"),
        "packages": component_versions(), "imports": python_dependencies(),
        "tools": {name: Path("/usr/bin", name).is_file()
                  for name in ("busctl", "systemctl", "systemd-run", "curl", "xwininfo", "xdg-user-dir")},
        "paths_present": {name: Path(path).exists() for name, path in paths.items()},
        "hid_lenovo_go": {name: any(driver.glob("*:17EF:*/" + name)) for name in files},
        "inputplumber": input_interfaces(), "steam_shared_contexts": steam_context(),
    }


def compatibility_text():
    import json
    try:
        data = compatibility()
    except Exception as error:
        data = {"probe_error": type(error).__name__}
    return "System compatibility (read-only, session user)\n" + json.dumps(data, indent=2, sort_keys=True) + "\n"


def imu_state(read_switch, path, initializing=()):
    try:
        return "enabled" if read_switch(path) else "disabled"
    except initializing:
        return "initializing"
    except (OSError, RuntimeError):
        return "unavailable"


def save_report(report, directory):
    if not directory.is_absolute():
        raise ValueError("An absolute downloads directory is required")
    directory.mkdir(parents=True, exist_ok=True)
    prefix = datetime.now().strftime("legion-go-2-diagnostic-%Y%m%d-%H%M%S-")
    file = NamedTemporaryFile(mode="w", encoding="utf-8", prefix=prefix, suffix=".txt",
                              dir=directory, delete=False)
    path = Path(file.name)
    try:
        with file:
            file.write(report)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path.name


def downloads_directory():
    home = Path.home()
    try:
        result = subprocess.check_output(["/usr/bin/xdg-user-dir", "DOWNLOAD"], text=True, timeout=2).strip()
        directory = Path(result)
        if directory.is_absolute() and directory != home:
            return directory
    except (OSError, subprocess.SubprocessError):
        pass
    return home / "Downloads"


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        print(compatibility_text())
        sys.exit()
    if sys.argv[1:] != ["--export"]:
        report = compatibility_text()
    else:
        report = sys.stdin.read()
        # Run imports outside Decky. A failed native module must not lose the log.
        try:
            extra = subprocess.check_output(
                [sys.executable, "-IB", __file__, "--probe"],
                text=True, timeout=4, stderr=subprocess.DEVNULL)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            extra = "Compatibility probe failed: " + type(error).__name__
        report = extra + "\n" + report
    print(save_report(report, downloads_directory()))
