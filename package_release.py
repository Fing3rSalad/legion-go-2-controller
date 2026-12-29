#!/usr/bin/env python3
"""Package the built Decky plugin and its OpenGamepadUI extension."""

from io import BytesIO
import json
from pathlib import Path
import re
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
# Decky uses this folder name for settings and calibration from earlier versions.
PLUGIN_FOLDER = "LegionGo2GyroSelector"
BACKEND_SOURCES = (
    "button_keys.py",
    "cpu_profile.py",
    "detached_gyro.py",
    "diagnostics.py",
    "event_supervisor.py",
    "fan_control.py",
    "fan_logic.py",
    "game_profiles.py",
    "gyro_dsu.py",
    "handle_gyro.py",
    "joystick_rgb.py",
    "main.py",
    "native_gyro.py",
    "ogui_bridge.py",
    "overlay_guard.py",
    "overlay_supervisor.py",
    "plugin_unload.py",
    "plugin_update.py",
    "power_button.py",
    "profile_route.py",
    "relay.py",
    "steam_controller_filter.py",
    "steam_keyboard.py",
    "system_events.py",
    "targets.py",
    "vibration.py",
)
SOURCES = (
    "LICENSE",
    "licenses/LICENSE.DECKY",
    "licenses/LICENSE.MIT",
    "licenses/LICENSE.HUESYNC",
    "licenses/LICENSE.LEGIONGO2COMPANION",
    "licenses/LICENSE.VIBRATION-MIT",
    "licenses/gyro-dsu/LICENSE",
    "licenses/gyro-dsu/LICENSE.Asio",
    "licenses/gyro-dsu/LICENSE.CRCpp",
    "ogui-extension/plugin.json",
    "ogui-extension/plugin.gd",
    "ogui-extension/cpu_boost.gd",
    "package-lock.json",
    "package.json",
    "package_release.py",
    "plugin.json",
    "rollup.config.js",
    "src/fan.tsx",
    "src/fps-mouse.tsx",
    "src/game-profile.tsx",
    "src/gyro-test.tsx",
    "src/i18n.ts",
    "src/index.tsx",
    "src/rgb.tsx",
    "src/settings-section.tsx",
    "src/steam-rgb.ts",
    "src/update.tsx",
    "src/vibration.tsx",
    "tsconfig.json",
    "vendor/gyro-dsu/LegionGoGyroDSU-Go2",
    "vendor/gyro-dsu/source.tar.gz",
)


def add_file(archive, name, data, *, executable=False):
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


def read_source(path):
    """Match the LF line endings of text sources stored in Git."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def package(destination=None):
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    bundle_files = {name: ROOT / name for name in (*SOURCES, "dist/index.js", "dist/index.js.map")}
    # Decky loads main.py from the archive root, where its sibling modules also live.
    backend_dir = ROOT / "backend"
    if not backend_dir.is_dir():
        backend_dir = ROOT  # Also support rebuilding from an extracted plugin ZIP.
    bundle_files.update({name: backend_dir / name for name in BACKEND_SOURCES})
    if not all(path.is_file() for path in bundle_files.values()):
        raise SystemExit("Required files are missing. Run npm run build first.")

    extension = BytesIO()
    extension_source = ROOT / "ogui-extension"
    extension_version = json.loads((extension_source / "plugin.json").read_text(encoding="utf-8"))["plugin.version"]
    declared_version = re.search(r'^const EXTENSION_VERSION := "([^"]+)"$',
                                 (extension_source / "plugin.gd").read_text(encoding="utf-8"), re.MULTILINE)
    if not declared_version or declared_version[1] != extension_version:
        raise SystemExit("OpenGamepadUI manifest and script versions do not match.")
    with ZipFile(extension, "w", ZIP_DEFLATED) as archive:
        for name in ("plugin.json", "plugin.gd", "cpu_boost.gd"):
            archive.writestr(
                ZipInfo(f"plugins/legion-gyro-ogui/{name}"),
                read_source(extension_source / name),
                compress_type=ZIP_DEFLATED,
            )

    # Rollup embeds @decky/api in dist/index.js. Include its matching npm sources.
    decky_api = ROOT / "node_modules" / "@decky" / "api"
    api_sources = sorted(path for path in (decky_api / "src").rglob("*") if path.is_file())
    if not api_sources:
        raise SystemExit("Matching @decky/api sources are missing. Run npm ci first.")

    if destination is None:
        destination = ROOT / "build" / f"LegionGo2Controller-v{version}.zip"
    destination.parent.mkdir(exist_ok=True)
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for name, path in bundle_files.items():
            executable = name == "vendor/gyro-dsu/LegionGoGyroDSU-Go2"
            if executable or name.endswith(".tar.gz") or name.startswith("dist/"):
                data = path.read_bytes()
            else:
                data = read_source(path)
            add_file(archive, f"{PLUGIN_FOLDER}/{name}", data, executable=executable)
        for path in [decky_api / "package.json", decky_api / "LICENSE", *api_sources]:
            name = path.relative_to(decky_api).as_posix()
            add_file(archive, f"{PLUGIN_FOLDER}/vendor/decky-api/{name}", path.read_bytes())
        add_file(archive, f"{PLUGIN_FOLDER}/README.md", read_source(ROOT / "README.md"))
        add_file(archive, f"{PLUGIN_FOLDER}/legion-gyro-ogui.zip", extension.getvalue())

    print(destination)


if __name__ == "__main__":
    package()
