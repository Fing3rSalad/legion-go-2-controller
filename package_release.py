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
SOURCES = (
    "LICENSE",
    "LICENSE.DECKY",
    "LICENSE.MIT",
    "LICENSE.HUESYNC",
    "LICENSE.LEGIONGO2COMPANION",
    "LICENSE.VIBRATION-MIT",
    "button_keys.py",
    "diagnostics.py",
    "fan_control.py",
    "fan_logic.py",
    "game_profiles.py",
    "gyro_dsu.py",
    "handle_gyro.py",
    "joystick_rgb.py",
    "main.py",
    "native_gyro.py",
    "ogui_bridge.py",
    "ogui-extension/plugin.json",
    "ogui-extension/plugin.gd",
    "package-lock.json",
    "package.json",
    "package_release.py",
    "plugin.json",
    "power_button.py",
    "profile_route.py",
    "relay.py",
    "rollup.config.js",
    "steam_controller_filter.py",
    "steam_keyboard.py",
    "src/fan.tsx",
    "src/fps-mouse.tsx",
    "src/game-profile.tsx",
    "src/gyro-test.tsx",
    "src/i18n.ts",
    "src/index.tsx",
    "src/rgb.tsx",
    "src/steam-rgb.ts",
    "src/vibration.tsx",
    "targets.py",
    "tsconfig.json",
    "vendor/gyro-dsu/LegionGoGyroDSU-Go2",
    "vendor/gyro-dsu/LICENSE",
    "vendor/gyro-dsu/LICENSE.Asio",
    "vendor/gyro-dsu/LICENSE.CRCpp",
    "vendor/gyro-dsu/source.tar.gz",
    "vibration.py",
)


def add_file(archive, name, data, *, executable=False):
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


def package():
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    bundle_files = SOURCES + ("dist/index.js", "dist/index.js.map")
    if not all((ROOT / name).is_file() for name in bundle_files):
        raise SystemExit("Required files are missing. Run npm run build first.")

    extension = BytesIO()
    extension_source = ROOT / "ogui-extension"
    extension_version = json.loads((extension_source / "plugin.json").read_text(encoding="utf-8"))["plugin.version"]
    declared_version = re.search(r'^const EXTENSION_VERSION := "([^"]+)"$',
                                 (extension_source / "plugin.gd").read_text(encoding="utf-8"), re.MULTILINE)
    if not declared_version or declared_version[1] != extension_version:
        raise SystemExit("OpenGamepadUI manifest and script versions do not match.")
    with ZipFile(extension, "w", ZIP_DEFLATED) as archive:
        for name in ("plugin.json", "plugin.gd"):
            archive.writestr(
                ZipInfo(f"plugins/legion-gyro-ogui/{name}"),
                (extension_source / name).read_bytes(),
                compress_type=ZIP_DEFLATED,
            )

    destination = ROOT / "build" / f"LegionGo2Controller-v{version}.zip"
    destination.parent.mkdir(exist_ok=True)
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for name in bundle_files:
            add_file(archive, f"{PLUGIN_FOLDER}/{name}", (ROOT / name).read_bytes(),
                     executable=name == "vendor/gyro-dsu/LegionGoGyroDSU-Go2")
        # Rollup embeds @decky/api in dist/index.js. Include its matching npm sources.
        decky_api = ROOT / "node_modules" / "@decky" / "api"
        api_sources = sorted(path for path in (decky_api / "src").rglob("*") if path.is_file())
        if not api_sources:
            raise SystemExit("Matching @decky/api sources are missing. Run npm ci first.")
        for path in [decky_api / "package.json", decky_api / "LICENSE", *api_sources]:
            name = path.relative_to(decky_api).as_posix()
            add_file(archive, f"{PLUGIN_FOLDER}/vendor/decky-api/{name}", path.read_bytes())
        add_file(archive, f"{PLUGIN_FOLDER}/README.md", (ROOT / "README.md").read_bytes())
        add_file(archive, f"{PLUGIN_FOLDER}/legion-gyro-ogui.zip", extension.getvalue())

    print(destination)


if __name__ == "__main__":
    package()
