#!/usr/bin/env python3
"""Package the built Decky plugin and its OpenGamepadUI extension."""

from io import BytesIO
import json
from pathlib import Path
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
# Decky uses this folder name for settings and calibration from earlier versions.
PLUGIN_FOLDER = "LegionGo2GyroSelector"
SOURCES = (
    "LICENSE",
    "LICENSE.HUESYNC",
    "LICENSE.LEGIONGO2COMPANION",
    "button_keys.py",
    "joystick_rgb.py",
    "main.py",
    "ogui_bridge.py",
    "package-lock.json",
    "package.json",
    "plugin.json",
    "profile_route.py",
    "relay.py",
    "rollup.config.js",
    "src/gyro-test.tsx",
    "src/i18n.ts",
    "src/index.tsx",
    "src/rgb.tsx",
    "src/steam-rgb.ts",
    "targets.py",
    "tsconfig.json",
)


def add_file(archive, name, data):
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (stat.S_IFREG | 0o644) << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


def package():
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    bundle_files = SOURCES + ("dist/index.js", "dist/index.js.map")
    if not all((ROOT / name).is_file() for name in bundle_files):
        raise SystemExit("Required files are missing. Run npm run build first.")

    extension = BytesIO()
    with ZipFile(extension, "w", ZIP_DEFLATED) as archive:
        for name in ("plugin.json", "plugin.gd"):
            archive.writestr(
                ZipInfo(f"plugins/legion-gyro-ogui/{name}"),
                (ROOT / "ogui-extension" / name).read_bytes(),
                compress_type=ZIP_DEFLATED,
            )

    destination = ROOT / "build" / f"LegionGo2Controller-v{version}.zip"
    destination.parent.mkdir(exist_ok=True)
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for name in bundle_files:
            add_file(archive, f"{PLUGIN_FOLDER}/{name}", (ROOT / name).read_bytes())
        add_file(archive, f"{PLUGIN_FOLDER}/README.md", (ROOT / "README.md").read_bytes())
        add_file(archive, f"{PLUGIN_FOLDER}/legion-gyro-ogui.zip", extension.getvalue())

    print(destination)


if __name__ == "__main__":
    package()
