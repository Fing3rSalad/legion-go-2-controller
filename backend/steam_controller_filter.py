"""Maintain the Legion Go 2 evdev blacklist in the Steam client's own configuration."""

import ctypes
import errno
import json
import logging
import os
from pathlib import Path
import re
import select
import sys
import tempfile
import time

if os.name == "posix":
    import fcntl


CONTROLLERS = ("17ef/61eb", "17ef/61ed")
ENTRY = re.compile(rb'(?mi)^([\t ]*"controller_blacklist"[\t ]*")([^"\r\n]*)("[\t ]*)(\r?\n|$)')
logger = logging.getLogger(__name__)


def read_entry(data):
    entries = list(ENTRY.finditer(data))
    if len(entries) > 1:
        raise ValueError("Multiple Steam controller blacklist entries")
    entry = entries[0] if entries else None
    ids = [part.strip() for part in entry[2].decode("ascii").split(",") if part.strip()] if entry else []
    return entry, ids


def set_entry(data, entry, ids, *, keep_empty=False):
    encoded = ",".join(ids).encode("ascii")
    if entry:
        if ids or keep_empty:
            return data[:entry.start(2)] + encoded + data[entry.end(2):]
        return data[:entry.start()] + data[entry.end():]
    if not ids:
        return data
    if not re.match(rb'^\s*"InstallConfigStore"\s*\{', data) or not data.rstrip().endswith(b'}'):
        raise ValueError("Unexpected Steam configuration structure")
    where = len(data.rstrip()) - 1
    newline = b'\r\n' if b'\r\n' in data else b'\n'
    row = b'\t"controller_blacklist"\t\t"' + encoded + b'"' + newline
    return data[:where] + row + data[where:]


def atomic_write(path, data, mode=0o600):
    fd, scratch = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            if hasattr(os, "fchmod"):
                os.fchmod(file.fileno(), mode)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(scratch, path)
    finally:
        Path(scratch).unlink(missing_ok=True)


def steam_pid(home):
    try:
        pid = int((home / ".steam/steam.pid").read_text())
        if pid > 0:
            fields = (Path("/proc") / str(pid) / "stat").read_bytes().rsplit(b")", 1)
            if fields[0].endswith(b"(steam") and fields[1].split()[0] != b"Z":
                return pid
    except (OSError, ValueError, IndexError):
        pass
    return None


def wait_for_steam(pid, plugin_dir, preferences=None, still_desired=None):
    try:
        fd = os.pidfd_open(pid)
    except (AttributeError, OSError) as error:
        if getattr(error, "errno", None) != errno.ESRCH:
            time.sleep(.25)
        return
    changes = -1
    try:
        libc = ctypes.CDLL(None)
        changes = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        paths = [plugin_dir.parent]
        if preferences:
            paths.append(preferences.parent)
        # Subscribe before rechecking the desired state. The pidfd becomes
        # readable on Steam exit, including an unexpected exit.
        if changes < 0 or any(libc.inotify_add_watch(changes, os.fsencode(path), 0xFC8) < 0 for path in paths):
            select.select([fd], [], [], 2)
        elif still_desired is None or still_desired():
            select.select([fd, changes], [], [])
    finally:
        if changes >= 0:
            os.close(changes)
        os.close(fd)


class SteamFilter:
    def __init__(self, home):
        self.home = home
        self.config = home / ".local/share/Steam/config/config.vdf"
        self.record = self.config.with_name("legion-go-2-controller-filter.json")
        self._status_stamp = None
        self._status = "unverified"

    def status(self):
        try:
            info = self.config.stat()
            stamp = (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
            if stamp != self._status_stamp:
                _, ids = read_entry(self.config.read_bytes())
                self._status = "ready" if set(CONTROLLERS).issubset(item.lower() for item in ids) else "pending"
                self._status_stamp = stamp
        except (OSError, ValueError):
            return "unverified"
        return self._status

    def apply_if_closed(self, *, remove, plugin_dir=None, still_desired=None):
        # Steam rewrites config.vdf when exiting. Return the PID to wait for if active.
        if not self.config.is_file() or (remove and not self.record.is_file()):
            return None
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", self.record.parent))
        lock_path = runtime / "legion-go-2-controller-filter.lock"
        with lock_path.open("a") as lock:
            if os.name == "posix":
                fcntl.flock(lock, fcntl.LOCK_EX)
            if plugin_dir is not None and plugin_dir.is_dir() == remove:
                return None
            if still_desired is not None and not still_desired():
                return None
            data = self.config.read_bytes()
            entry, ids = read_entry(data)
            record = json.loads(self.record.read_text()) if self.record.is_file() else {}
            added = set(record.get("added", ())) & set(CONTROLLERS)
            if remove:
                updated = [value for value in ids if value.lower() not in added]
            else:
                missing = [value for value in CONTROLLERS if value not in {item.lower() for item in ids}]
                if not missing:
                    return None
                updated = [*ids, *missing]
                added.update(missing)
            pid = steam_pid(self.home)
            if pid:
                return pid
            keep_empty = bool(entry) and not record.get("created", False)
            if updated != ids:
                changed = set_entry(data, entry, updated, keep_empty=keep_empty)
                if not remove:
                    # Save ownership first so a partial write can still be cleaned up.
                    record = {"added": sorted(added), "created": record.get("created", entry is None)}
                    atomic_write(self.record, json.dumps(record).encode())
                atomic_write(self.config, changed, self.config.stat().st_mode & 0o777)
            if remove:
                self.record.unlink(missing_ok=True)
            if updated != ids:
                logger.info("Legion Go 2 Steam controller filter %s", "removed" if remove else "applied")
        return None

    def configure(self, plugin_dir, preferences):
        def removal_requested():
            try:
                data = json.loads(preferences.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return False
            modules = data.get("modules") if isinstance(data, dict) else None
            return isinstance(modules, dict) and modules.get("filter") is False

        remove = removal_requested()

        def still_desired():
            return plugin_dir.is_dir() and removal_requested() == remove

        while still_desired():
            pid = self.apply_if_closed(remove=remove, still_desired=still_desired)
            if pid is None:
                return
            wait_for_steam(pid, plugin_dir, preferences, still_desired)

    def run(self, plugin_dir, *, remove):
        if remove:
            # Decky briefly removes the directory during updates. If Steam is
            # exiting anyway, use that window before the next client starts.
            original_steam = steam_pid(self.home)
            start = time.monotonic()
            missing = None
            while True:
                now = time.monotonic()
                if plugin_dir.is_dir():
                    if missing is not None or now - start >= 10:
                        return
                else:
                    missing = now if missing is None else missing
                    if now - missing >= 15 or (original_steam and steam_pid(self.home) is None):
                        break
                time.sleep(.25)
        while plugin_dir.is_dir() != remove:
            pid = self.apply_if_closed(remove=remove, plugin_dir=plugin_dir)
            if pid is None:
                return
            wait_for_steam(pid, plugin_dir, still_desired=lambda: plugin_dir.is_dir() != remove)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        steam_filter = SteamFilter(Path.home())
        if sys.argv[1] == "configure":
            steam_filter.configure(Path(sys.argv[2]), Path(sys.argv[3]))
        else:
            steam_filter.run(Path(sys.argv[2]), remove=sys.argv[1] == "remove")
    except (OSError, ValueError, TypeError) as error:
        logger.warning("Legion Go 2 Steam controller filter: %s", type(error).__name__)
        sys.exit(1)
