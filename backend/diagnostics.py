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
    versions = {}
    for package in ("inputplumber", "opengamepadui", "powerstation", "decky-loader"):
        try:
            versions[package] = subprocess.check_output(
                ["/usr/bin/rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}", package],
                text=True, timeout=1, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.SubprocessError):
            continue
    return versions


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
    print(save_report(sys.stdin.read(), downloads_directory()))
