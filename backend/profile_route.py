"""Apply gyro and button mappings to the active InputPlumber profile."""

import json
import os
import re
import time
import uuid
from pathlib import Path

import yaml

if __package__:
    from .targets import composite_paths
    from .button_keys import BUTTON_SOURCES, target_events
else:
    from targets import composite_paths
    from button_keys import BUTTON_SOURCES, target_events


SERVICE = "org.shadowblip.InputPlumber"
IFACE = "org.shadowblip.Input.CompositeDevice"
JOURNAL = Path("/run/legion-go-2-gyro-profile.json")
PROFILE_PREFIX = "Legion Go 2 Gyro Selector "
BUTTON_COPY = Path("/run/legion-go-2-buttons.json")
COPY_SUFFIX = " OGUI"
IMU_FIELDS = ("gyroscope", "accelerometer")


class FilterConfirmationError(RuntimeError):
    ui_status = "filterFailed"



def normalize(value):
    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [normalize(item) for item in value]
    return value


def build_profile(original, name, mute_gyro=True, buttons=None):
    mappings = original["mapping"]
    if original.get("target_devices") is not None:
        raise RuntimeError("Le profil InputPlumber change les manettes virtuelles.")
    if mute_gyro and any(mapping["source_event"].get(field) is not None
                         for mapping in mappings for field in IMU_FIELDS):
        raise RuntimeError("Le profil InputPlumber contient déjà des règles gyro personnalisées.")

    remaps = {BUTTON_SOURCES[button]: target_events(action) for button, action in (buttons or {}).items()}
    # Replace rules for the selected buttons only. Keep the profile's other mappings.
    mappings = [mapping for mapping in mappings
                if (mapping["source_event"].get("gamepad") or {}).get("button") not in remaps]
    mappings.extend({"name": f"Gyro Selector: {source}",
                     "source_event": {"gamepad": {"button": source}},
                     "target_events": events}
                    for source, events in remaps.items())
    if mute_gyro:
        mappings.extend(
            {"name": f"Gyro Selector: {field} {side}",
             "source_event": {field: {"name": side}}, "target_events": []}
            for field in IMU_FIELDS for side in ("Left", "Right", "Center")
        )
    return {**original, "name": name, "mapping": mappings}


def _read(busctl, path, operation, field):
    data = json.loads(busctl("--json=short", operation, SERVICE, path, IFACE, field))["data"]
    return data[0] if isinstance(data, list) else data


def _profile(busctl, path):
    return yaml.safe_load(_read(busctl, path, "call", "GetProfileYaml"))


def _load_yaml(busctl, path, profile):
    busctl("call", SERVICE, path, IFACE, "LoadProfileFromYaml", "s", yaml.safe_dump(profile))
    if normalize(_profile(busctl, path)) != normalize(profile):
        raise FilterConfirmationError("InputPlumber n’a pas confirmé le profil gyro.")


def recover(busctl, owner):
    if not JOURNAL.exists():
        return False
    entry = json.loads(JOURNAL.read_text())
    path = entry["path"]
    name = entry["name"]
    if not re.fullmatch(r"/org/shadowblip/InputPlumber/CompositeDevice\d+", path):
        raise RuntimeError("Journal du profil gyro invalide.")
    if not re.fullmatch(re.escape(PROFILE_PREFIX) + r"[0-9a-f]{32}", name):
        raise RuntimeError("Identifiant du profil gyro invalide.")
    if owner() == entry["owner"]:
        paths = composite_paths(call=busctl)
        if path in paths and _read(busctl, path, "get-property", "ProfileName") in (name, name + COPY_SUFFIX):
            original = entry["profile"]
            original_path = Path(entry["profile_path"])
            try:
                disk_profile = yaml.safe_load(original_path.read_bytes())
            except (OSError, yaml.YAMLError):
                disk_profile = None
            if normalize(disk_profile) == normalize(original):
                busctl("call", SERVICE, path, IFACE, "LoadProfilePath", "s", str(original_path))
                if normalize(_profile(busctl, path)) != normalize(original):
                    raise RuntimeError("Le profil OpenGamepadUI d’origine n’a pas été confirmé.")
            else:
                _load_yaml(busctl, path, original)
            JOURNAL.unlink()
            return True
    JOURNAL.unlink()
    return False


class ProfileRouting:
    def __init__(self, path, original_owner, busctl, owner, atomic_json, *,
                 mute_gyro=True, buttons=None, profile_name=None):
        self.path = path
        self.original_owner = original_owner
        self.busctl = busctl
        self.owner = owner
        self.atomic_json = atomic_json
        self.mute_gyro = mute_gyro
        self.buttons = buttons
        self.name = PROFILE_PREFIX + uuid.uuid4().hex
        self.copy_verified = False
        self.copy_conflict = False
        self.overlay_path = None
        self.profile_name = profile_name or (lambda path: _read(busctl, path, "get-property", "ProfileName"))

    def _active_name(self):
        if self.owner() != self.original_owner:
            raise RuntimeError("InputPlumber a redémarré pendant le relais gyro.")
        return self.profile_name(self.path)

    def ensure(self, *, retry_overlay=True):
        """Apply the IMU mappings to the latest OpenGamepadUI profile when needed."""
        name = self._active_name()
        # On focus changes OGUI can briefly reload the previous worker's
        # copy before releasing it. Never adopt it or use it as a base.
        if (not self.mute_gyro and self.buttons and name != self.name + COPY_SUFFIX
                and re.fullmatch(re.escape(PROFILE_PREFIX) + r"[0-9a-f]{32}" + COPY_SUFFIX, name)):
            stale = name
            self.copy_conflict = True
            for delay in (0.025, 0.05, 0.1, 0.2, 0.4):
                time.sleep(delay)
                name = self._active_name()
                if name != stale:
                    break
        if name == self.name:
            self.copy_verified = False
            return False
        if name == self.name + COPY_SUFFIX:
            if not self.copy_verified:
                active = _profile(self.busctl, self.path)
                if not mappings_match(active, self.buttons):
                    expected = build_profile(active, self.name, False, self.buttons)
                    BUTTON_COPY.unlink(missing_ok=True)
                    if self.owner() != self.original_owner or _profile(self.busctl, self.path) != active:
                        raise RuntimeError("Le profil InputPlumber a changé durant la vérification.")
                    _load_yaml(self.busctl, self.path, expected)
                    return True
                self.copy_verified = True
            return False
        if name.startswith(PROFILE_PREFIX):
            raise RuntimeError("Un autre profil gyro temporaire est déjà actif.")
        profile_path = Path(_read(self.busctl, self.path, "get-property", "ProfilePath"))
        original = _profile(self.busctl, self.path)
        # OGUI can load the old and new target overlays a few ms apart.
        # Discard mixed snapshots before writing the recovery journal.
        if not self.mute_gyro and self.buttons:
            if Path(_read(self.busctl, self.path, "get-property", "ProfilePath")) != profile_path:
                if retry_overlay:
                    return self.ensure(retry_overlay=False)
                raise RuntimeError("Le profil InputPlumber a changé durant la préparation.")
        if not profile_path.is_absolute() or normalize(original) != normalize(yaml.safe_load(profile_path.read_bytes())):
            raise RuntimeError("Le profil actif diffère du fichier de restauration.")
        if self.copy_conflict or (self.overlay_path is not None and self.overlay_path != profile_path):
            # OGUI may reject the old request while switching targets and
            # cache its label. Give the new overlay its own identity.
            self.name = PROFILE_PREFIX + uuid.uuid4().hex
            self.copy_conflict = False
        candidate = build_profile(original, self.name, self.mute_gyro, self.buttons)
        if not self.mute_gyro:
            BUTTON_COPY.unlink(missing_ok=True)
            self.copy_verified = False
        if self.owner() != self.original_owner or _profile(self.busctl, self.path) != original:
            raise RuntimeError("Le profil InputPlumber a changé durant la préparation.")
        self.atomic_json(JOURNAL, {"path": self.path, "owner": self.original_owner,
                                  "name": self.name, "profile": original,
                                  "profile_path": str(profile_path)})
        _load_yaml(self.busctl, self.path, candidate)
        if not self.mute_gyro and self.buttons:
            self.overlay_path = profile_path
            self._publish_buttons(profile_path, original)
        return True

    def _publish_buttons(self, path, original):
        # Publish only the configured rules. The recovery journal stays root-only.
        match = re.fullmatch(r"global_default_overlay_(deck-uhid|ds5-edge|xbox-elite|hori-steam)\.json", path.name)
        if not match or original.get("name") != "OpenGamepadUI Default":
            return
        rules = build_profile({"mapping": []}, "", False, self.buttons)["mapping"]
        try:
            self.atomic_json(BUTTON_COPY, {"pid": os.getpid(), "target": match[1],
                                          "name": self.name + COPY_SUFFIX, "mapping": rules})
            BUTTON_COPY.chmod(0o644)
        except OSError:
            BUTTON_COPY.unlink(missing_ok=True)


def mappings_match(active, buttons):
    rules = build_profile({"mapping": []}, "", False, buttons)["mapping"]
    for rule in rules:
        targets = [m.get("target_events") for m in active["mapping"]
                   if normalize(m["source_event"]) == rule["source_event"]]
        if normalize(targets) != [rule["target_events"]]:
            return False
    return True
