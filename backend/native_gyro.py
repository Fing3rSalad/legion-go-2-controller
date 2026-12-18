"""Select the Legion's native motion events using InputPlumber's FilteredEvents."""

import json
from pathlib import Path
from subprocess import SubprocessError
import time


JOURNAL = Path("/run/legion-go-2-native-gyro.json")
EXCLUDED = {
    "right": ("Center", "Left"),
    "left": ("Center", "Right"),
    "both": ("Center",),
}


class NativeGyro:
    def __init__(self, api, journal=JOURNAL):
        self.api = api
        self.journal = journal
        self.entry = None

    def _load(self):
        if self.entry is None and self.journal.is_file():
            self.entry = json.loads(self.journal.read_text(encoding="utf-8"))
        return self.entry

    def _forget(self):
        self.journal.unlink(missing_ok=True)
        self.entry = None

    def _events(self, path, source):
        filters = self.api.parse_map(self.api.prop(path, "FilteredEvents"))
        motion = set(filters.get(source, ())) & self.api.IMU
        return filters, motion

    def _set(self, path, source, filters, motion):
        # Set-property replaces the full map. Preserve other sources and unrelated events.
        events = (set(filters.get(source, ())) - self.api.IMU) | motion
        if events:
            filters[source] = sorted(events)
        else:
            filters.pop(source, None)
        self.api.write_map(path, filters)
        for _ in range(10):
            _, actual = self._events(path, source)
            if actual == motion:
                return
            time.sleep(.05)
        raise RuntimeError("InputPlumber did not confirm the motion filters")

    def _same_device(self, entry, owner, path, source):
        return (entry["owner"], entry["path"], entry["source"]) == (owner, path, source)

    def apply(self, mode):
        if mode == "native":
            self.restore()
            return
        entry = self._load()
        desired = {f"{kind}:{side}" for side in EXCLUDED[mode] for kind in ("Gyroscope", "Accelerometer")}
        if entry and set(entry["active"]) == desired:
            try:
                _, current = self._events(entry["path"], entry["source"])
                if current == desired:
                    return
            except (OSError, RuntimeError, SubprocessError):
                pass
        owner = self.api.owner()
        if entry and entry["owner"] == owner:
            path, source = entry["path"], entry["source"]
            try:
                candidates = self.api.parse_map(self.api.prop(path, "FilterableEvents"))
            except (OSError, RuntimeError, SubprocessError):
                candidates = {}
            if not self.api.IMU <= set(candidates.get(source, ())):
                path, source, _ = self.api.discover(require_motion_target=False)
        else:
            path, source, _ = self.api.discover(require_motion_target=False)
        filters, current = self._events(path, source)
        if entry and self._same_device(entry, owner, path, source):
            baseline = set(entry["baseline"])
            if current not in (baseline, set(entry["active"]), set(entry.get("previous", ()))):
                raise RuntimeError("Another process changed this source's motion filters")
            if current == desired and set(entry["active"]) == desired:
                return
        else:
            baseline = current
        entry = {"owner": owner, "path": path, "source": source, "baseline": sorted(baseline),
                 "previous": sorted(current), "active": sorted(desired)}
        self.api.atomic_json(self.journal, entry)
        self.entry = entry
        if current != desired:
            self._set(path, source, filters, desired)

    def restore(self):
        entry = self._load()
        if not entry:
            return
        owner = self.api.owner()
        if owner == entry["owner"]:
            paths = self.api.busctl("tree", self.api.SERVICE, "--list").splitlines()
            if entry["path"] in {path.strip() for path in paths}:
                candidates = self.api.parse_map(self.api.prop(entry["path"], "FilterableEvents"))
                if self.api.IMU <= set(candidates.get(entry["source"], ())):
                    filters, current = self._events(entry["path"], entry["source"])
                    baseline = set(entry["baseline"])
                    if current != baseline and current in (set(entry["active"]), set(entry.get("previous", ()))):
                        self._set(entry["path"], entry["source"], filters, baseline)
        self._forget()
