"""Check stable GitHub releases and save a verified Decky ZIP as the desktop user."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

REPO = "Fing3rSalad/legion-go-2-controller"
LIMIT = 32 * 1024 * 1024
ROOT = "LegionGo2GyroSelector/"


def downloads(home):
    config = home / ".config/user-dirs.dirs"
    if config.is_file():
        for line in config.read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(r'\s*XDG_DOWNLOAD_DIR="([^"]+)"\s*', line)
            if match:
                value = match[1]
                folder = home / value[6:] if value.startswith("$HOME/") else Path(value)
                if folder.is_absolute():
                    return folder
    for name in ("Téléchargements", "Downloads"):
        if (home / name).is_dir():
            return home / name
    return home / "Downloads"


def fetch(url, destination=None):
    command = ["/usr/bin/curl", "-q", "-fsSL", "--proto", "=https",
               "--max-time", "120" if destination else "12",
               "--max-filesize", str(LIMIT if destination else 2 * 1024 * 1024)]
    if destination:
        command.extend(["-o", str(destination)])
    return subprocess.check_output([*command, url])


def verify(path, version, digest):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Invalid ZIP")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("SHA-256 mismatch")
        with zipfile.ZipFile(stream) as archive:
            for name in ("main.py", "plugin.json", "dist/index.js"):
                archive.getinfo(ROOT + name)
            package = archive.getinfo(ROOT + "package.json")
            if package.file_size > 65536 or json.loads(archive.read(package))["version"] != version:
                raise ValueError("Invalid package version")


def check(home, current, confirmed=""):
    release = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest"))
    tag = release["tag_name"]
    stable = re.fullmatch(r"v?(\d+\.\d+\.\d+)", tag)
    installed = re.fullmatch(r"v?(\d+\.\d+\.\d+)(-beta\.?\d+)?", current)
    if release["draft"] or release["prerelease"] or not stable or not installed:
        raise ValueError("Invalid release")
    version = stable[1]
    latest = tuple(map(int, version.split(".")))
    local = tuple(map(int, installed[1].split(".")))
    if latest < local or (latest == local and not installed[2]):
        return {"status": "current"}

    name = f"LegionGo2Controller-v{version}.zip"
    url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    asset = next(a for a in release["assets"] if a["name"] == name and a["browser_download_url"] == url)
    digest = asset["digest"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Missing SHA-256")
    dest = downloads(home) / name
    body = release.get("body")
    result = dict(version=version, path=str(dest), notes=body.strip() if isinstance(body, str) else "")
    if dest.exists() or dest.is_symlink():
        try:
            verify(dest, version, digest[7:])
        except (ValueError, OSError, KeyError, zipfile.BadZipFile):
            return dict(result, status="conflict")
        return dict(result, status="saved")
    token = version + digest
    if not confirmed:
        return dict(result, status="available", token=token)
    if confirmed != token:
        raise ValueError("Release changed")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / name
        fetch(url, staged)
        verify(staged, version, digest[7:])
        # Windows rename and POSIX link both fail if another file appeared.
        if os.name == "nt":
            staged.rename(dest)
        else:
            os.link(staged, dest)
    return dict(result, status="saved")


if __name__ == "__main__":
    print(json.dumps(check(Path.home(), *sys.argv[1:])))
