"""Install and exchange requests with the optional OGUI plugin as the session user."""
import asyncio
import ctypes
from contextlib import contextmanager
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from zipfile import BadZipFile, ZipFile


PLUGIN_ID = "legion-gyro-ogui"
TARGETS = {"xbox-elite", "ds5-edge", "deck-uhid", "hori-steam"}
PROTOCOL = 1
PREVIOUS_EXTENSION_SHA256 = {
    "fc5b0340ffcbc0bc8d838ed2079111315f10e0f40166078e46eeb1ac2934da6d",
    "bf0d8c8e4b8ba9be833c77bc9cf463b391cd434a7159ab6e63a2cbda33bfa6fc",
    "fd61ca99d4e359a709c48d84130d0b6cd2d15520792d729a9440c24b6264e227",
    "083848a277030b962c25eeb19da905888e17e292b508dfa91809de8921a44436",
    "84a8ef8f357264b861b04de8c56ef479b0603d7f55031ee649f63abacf357ed6",
    "1032f9619fabd30f44e7c50833237e2ab0df4e29a25cdf832ddafe640ef6c663",
    "4706af1aaf8ac21d8d3d4d2e0965975c88ff3a2164a1982dd5b12ed52c3e27c6",
    "312694a92adaaed78a9b8c07584dd05a8c2f1d475d58b6de929cf965485946a4",
    "28c1a4abe083058c0822d1513d9de473d6493b65a0e329249d54e2e150867398",
    "61e7117ad8b1a328503c9c52bb702622aa7cc35475502db1b52c15224ee54ea4",
    "1ccc425540220303a62260fec576f238ae6c028ff98b95b8bb4be2ab056f8ed1",
    "7d1ee13db022393f63bca69e82c83e2a6abf36d06024974b51f2a9fff5444773",
    "4a08fc95f848f476318b918a64e1ec0741b289b80fd3ccc0daa75f47634577ca",
    "4a9d2e4f6780597886de4916673f90da37235dab84823882385905fb2a603230",
    "7ec8a8b37a3ba88b6a452d4fb0001f633852ddfb1da9cf1c96a11e3015da9efa",
    "1689d6ee648ee0dfab7552cb30693c938f2c50c2f38bf968e05639dd5dec7d2f",
    "38ef790d9e67f6fc8609acbf0ed222e1a7c8f3ceaee51d0c7e56a30c97ee4c8c",
    "3e779dbd6ee73d75bfed2cd7a68cb8668d389b3027211d5e30f427dc2864b7d6",
}
REQUEST_TTL = 5
MAX_CPU_POLICY = 262144
GAME_SESSION = "gamescope-session-plus@ogui-steam.service"


async def watch_controller_events(runtime, notify):
    """OGUI atomically renames one marker on startup and resume. Ignore heartbeats."""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    loop = asyncio.get_running_loop()
    header = struct.Struct("iIII")
    moved_to = 0x80

    def receive():
        try:
            data = os.read(fd, 65536)
        except BlockingIOError:
            return
        pos = 0
        while pos < len(data):
            _, mask, _, size = header.unpack_from(data, pos)
            pos += header.size
            name = data[pos:pos + size].rstrip(b"\0")
            pos += size
            if mask & moved_to and name == b"legion-gyro-ogui-controller.json":
                notify()

    try:
        if libc.inotify_add_watch(fd, os.fsencode(runtime), moved_to) < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch")
        loop.add_reader(fd, receive)
        await asyncio.Future()
    finally:
        loop.remove_reader(fd)
        os.close(fd)


def session_runtime(username, home):
    return _session_user(username, home)["env"]["XDG_RUNTIME_DIR"]


def _session_user(username, user_home):
    import pwd

    user = pwd.getpwnam(username) if username else pwd.getpwuid(Path(user_home).stat().st_uid)
    if user.pw_uid == 0:
        raise RuntimeError("Decky n’a pas identifié le compte de la session de jeu.")
    credentials = {}
    if os.geteuid() == 0:
        credentials = dict(user=user.pw_uid, group=user.pw_gid, extra_groups=[])
    return dict(cwd="/", env={"HOME": user.pw_dir, "XDG_RUNTIME_DIR": f"/run/user/{user.pw_uid}"},
                **credentials)


def _schedule_user_task(username, user_home, script, *args, description):
    # Read the worker before Decky removes this directory. It only accesses user files.
    command = ["/usr/bin/python3", "-I", "-c", script.read_text(encoding="utf-8"), *args]
    session = _session_user(username, user_home)
    if "user" not in session:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, **session)
        return

    # Keep Steam and OGUI cleanup outside Decky's service and under the session UID.
    subprocess.run(
        ["/usr/bin/systemd-run", "--quiet", "--collect", "--property=Type=exec",
         f"--description={description}", f"--uid={session['user']}", f"--gid={session['group']}",
         *(f"--setenv={key}={value}" for key, value in session["env"].items()), *command],
        check=True, timeout=3,
    )


def schedule_removal(username, user_home):
    script = Path(__file__).resolve()
    _schedule_user_task(username, user_home, script, "remove_if_uninstalled", str(script.parent),
                        description="Remove Legion Go 2 OpenGamepadUI extension")


def schedule_steam_filter(username, user_home, *, remove=False, preferences=None):
    script = Path(__file__).resolve().with_name("steam_controller_filter.py")
    action = "remove" if remove else "configure" if preferences is not None else "ensure"
    args = (str(preferences),) if action == "configure" else ()
    description = "Remove" if remove else "Sync"
    _schedule_user_task(username, user_home, script, action, str(script.parent),
                        *args, description=f"{description} Legion Go 2 Steam controller filter")


async def run_in_session(username, user_home, *command, input_data=None):
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE if input_data is not None else None,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        **_session_user(username, user_home),
    )
    try:
        output, error = await asyncio.wait_for(process.communicate(input_data), timeout=8)
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await process.wait()
        raise
    return process.returncode, output, error


async def call(username, user_home, action, *args):
    payload = None
    if action == "cpu_policy":
        payload = args[0].encode("utf-8")
        args = ()
    returncode, output, error = await run_in_session(
        username, user_home, "/usr/bin/python3", "-I", str(Path(__file__).resolve()), action, *args,
        input_data=payload,
    )
    if returncode:
        if output:
            raise RuntimeError(json.loads(output)["error"])
        raise RuntimeError(error.decode(errors="replace").strip())
    return json.loads(output)


def _same_extension(installed, bundled):
    """Compare files independently of ZIP compression, ordering and metadata."""
    def files(archive):
        return sorted((entry.filename, entry.file_size)
                      for entry in archive.infolist() if not entry.is_dir())

    try:
        with ZipFile(BytesIO(installed)) as archive:
            expected = files(bundled)
            if files(archive) != expected or len({name for name, _ in expected}) != len(expected):
                return False
            return all(archive.read(name) == bundled.read(name) for name, _ in expected)
    except (BadZipFile, EOFError, RuntimeError, ValueError, zlib.error):
        return False


class Bridge:
    def __init__(self, data_dir, runtime_dir, bundle):
        self.plugins = data_dir / "opengamepadui" / "plugins"
        self.archive = self.plugins / f"{PLUGIN_ID}.zip"
        self.runtime = runtime_dir / PLUGIN_ID
        self.bundle = bundle

    def status(self):
        if not self.archive.is_file():
            return {"state": "missing", "preferred": ""}
        # A previous installation can still be active while the new bundle awaits a reload.
        bundle = self.bundle.read_bytes()
        installed = self.archive.read_bytes()
        try:
            with ZipFile(BytesIO(bundle)) as archive:
                if installed != bundle and not _same_extension(installed, archive):
                    return {"state": "update", "preferred": ""}
                manifest = json.loads(archive.read(f"plugins/{PLUGIN_ID}/plugin.json"))
                version = manifest["plugin.version"]
        except (BadZipFile, KeyError, TypeError, ValueError) as error:
            raise RuntimeError("Manifest de l’extension OGUI illisible.") from error
        heartbeat = self._read("status")
        tick = heartbeat.get("tick")
        if (heartbeat.get("version") == PROTOCOL
                and heartbeat.get("extension") == version
                and isinstance(tick, (int, float)) and 0 <= time.time() - tick < 4
                and isinstance(heartbeat.get("session"), str) and heartbeat["session"]):
            cpu = heartbeat.get("cpu")
            return {"state": "ready", "preferred": heartbeat.get("preferred", ""),
                    "temporary": heartbeat.get("temporary", ""),
                    "cpu": cpu if isinstance(cpu, dict) else {}}
        return {"state": "waiting", "preferred": ""}

    def install(self):
        state = self.status()
        if state["state"] not in {"missing", "update"}:
            return state
        self.archive.parent.mkdir(parents=True, exist_ok=True)
        self._replace(self.archive, self.bundle.read_bytes())
        return self.status()

    def upgrade(self):
        try:
            previous_digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        except FileNotFoundError:
            return self.status()
        if previous_digest in PREVIOUS_EXTENSION_SHA256:
            self._replace(self.archive, self.bundle.read_bytes())
        return self.status()

    def restart_steam(self, reason=""):
        if reason != "controller_filter" and self.status()["state"] != "waiting":
            raise RuntimeError("La relance est disponible quand l’extension attend son chargement.")
        steam_dir = Path.home() / ".steam"
        try:
            pid = int((steam_dir / "steam.pid").read_text())
            session = Path(f"/proc/{pid}/cgroup").read_text()
        except (OSError, ValueError):
            raise RuntimeError("La session Steam avec OpenGamepadUI est introuvable.") from None
        if not any(line.endswith("/" + GAME_SESSION) for line in session.splitlines()):
            raise RuntimeError("La session Steam avec OpenGamepadUI est introuvable.")

        # Use the same command forwarder as Bazzite's Steam launcher. After
        # Steam exits, OGUI shuts down and the normal session relogin reloads it.
        self._send_to_steam("-shutdown")
        return {"requested": True}

    def open_steam_keyboard(self):
        self._send_to_steam("steam://open/keyboard")
        return {"requested": True}

    @staticmethod
    def _send_to_steam(command):
        steam_dir = Path.home() / ".steam"
        remote = steam_dir / "root/ubuntu12_32/steam-runtime/amd64/usr/bin/steam-runtime-steam-remote"
        if not (steam_dir / "steam.pipe").is_fifo() or not os.access(remote, os.X_OK):
            raise RuntimeError("Le canal de commande Steam est indisponible.")
        try:
            subprocess.run([str(remote), command], capture_output=True, check=True, timeout=4)
        except (subprocess.SubprocessError, OSError):
            raise RuntimeError("Steam n’a pas accepté la commande.") from None

    def remove_if_uninstalled(self, decky_plugin_dir, *, wait=10, grace=15, interval=0.25):
        """Decky can remove the directory temporarily when replacing a plugin."""
        deadline = time.monotonic() + wait
        missing_since = None
        while True:
            now = time.monotonic()
            try:
                decky_plugin_dir.stat()
            except FileNotFoundError:
                if missing_since is None:
                    missing_since = now
                if now - missing_since >= grace:
                    break
            else:
                if missing_since is not None or now >= deadline:
                    return
            time.sleep(interval)

        extracted = self.plugins / PLUGIN_ID
        installed = self.archive.is_file() or extracted.exists() or extracted.is_symlink()
        self.archive.unlink(missing_ok=True)
        (self.runtime.parent / "legion-gyro-ogui-controller.json").unlink(missing_ok=True)
        if extracted.is_symlink():
            extracted.unlink()
        elif extracted.is_dir():
            shutil.rmtree(extracted)
        for name in ("request.json", "reply.json", "status.json", "cpu-boost.json"):
            (self.runtime / name).unlink(missing_ok=True)
        if installed:
            print("Legion Go 2 OpenGamepadUI extension removed", flush=True)

    def select(self, target):
        if target not in TARGETS:
            raise RuntimeError("Type de manette non pris en charge.")
        return self._request(target)

    def temporary(self, target, owner, fallback):
        if target and target not in TARGETS:
            raise RuntimeError("Type de manette non pris en charge.")
        return self._request(target, owner=int(owner), fallback=fallback if fallback in TARGETS else "")

    def cpu_policy(self, payload):
        if len(payload) > MAX_CPU_POLICY:
            raise RuntimeError("Profil CPU trop volumineux.")
        policy = json.loads(payload)
        if not isinstance(policy, dict):
            raise ValueError("Format du profil CPU invalide.")
        recovery = policy.pop("recover", None)
        policy["id"] = uuid.uuid4().hex
        data = json.dumps(policy).encode()
        if len(data) > MAX_CPU_POLICY:
            raise RuntimeError("Profil CPU trop volumineux.")
        self.runtime.mkdir(parents=True, exist_ok=True)
        with self._cpu_lock():
            recovery_path = self.runtime / "cpu-boost-recovery.json"
            if type(recovery) is bool and not recovery_path.exists():
                self._replace(recovery_path, json.dumps({"boost": recovery}).encode())
            self._replace(self.runtime / "cpu-boost.json", data)
        status = self.status()
        if status["state"] == "ready":
            def matches(value):
                cpu = value.get("cpu")
                return isinstance(cpu, dict) and cpu.get("id") == policy["id"]

            confirmed = self._wait_for("status", matches, 1.5)
            status["cpu"] = confirmed["cpu"] if confirmed else {"pending": True}
        return status

    def clear_cpu_policy(self, owner, instance):
        if not self.runtime.is_dir():
            return {}
        with self._cpu_lock():
            path = self.runtime / "cpu-boost.json"
            try:
                policy = json.loads(path.read_bytes())
            except FileNotFoundError:
                return {}
            if policy.get("owner") == int(owner) and policy.get("instance") == instance:
                path.unlink(missing_ok=True)
        return {}

    @contextmanager
    def _cpu_lock(self):
        if os.name == "posix":
            import fcntl

            with (self.runtime / "cpu-policy.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield
        else:
            yield

    def _request(self, target, **extra):
        if self.status()["state"] != "ready":
            raise RuntimeError("L’extension OGUI n’est pas encore active.")
        session = self._read("status").get("session")
        request = {"version": PROTOCOL, "session": session, "id": uuid.uuid4().hex,
                   "target": target, "until": time.time() + REQUEST_TTL, **extra}
        self._replace(self.runtime / "request.json", json.dumps(request).encode())
        try:
            def matches(value):
                return all(value.get(key) == request[key] for key in ("version", "session", "id"))

            reply = self._wait_for("reply", matches, REQUEST_TTL)
            if reply:
                return reply
            raise RuntimeError("OGUI n’a pas confirmé le changement de manette.")
        finally:
            if self._read("request").get("id") == request["id"]:
                (self.runtime / "request.json").unlink(missing_ok=True)

    def _wait_for(self, name, matches, timeout):
        # OGUI publishes by atomic rename. Subscribe before checking for an
        # already delivered response and always validate its session/request.
        deadline = time.monotonic() + timeout
        fd = -1
        try:
            if sys.platform == "linux":
                libc = ctypes.CDLL(None)
                fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
                if fd >= 0 and libc.inotify_add_watch(fd, os.fsencode(self.runtime), 0x80) < 0:
                    os.close(fd)
                    fd = -1
            while True:
                result = self._read(name)
                if matches(result):
                    return result
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                if fd < 0:
                    time.sleep(min(.1, remaining))
                elif select.select([fd], [], [], remaining)[0]:
                    os.read(fd, 65536)
        finally:
            if fd >= 0:
                os.close(fd)

    def _read(self, name):
        try:
            with (self.runtime / f"{name}.json").open("rb") as file:
                value = json.loads(file.read(4096))
            if isinstance(value, dict):
                return value
        except (OSError, ValueError):
            pass
        return {}

    @staticmethod
    def _replace(path, content):
        fd, scratch = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            os.replace(scratch, path)
        finally:
            Path(scratch).unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.argv[1] == "remove_if_uninstalled":
        bridge = Bridge(Path.home() / ".local/share", Path(os.environ["XDG_RUNTIME_DIR"]), None)
        bridge.remove_if_uninstalled(Path(sys.argv[2]))
        sys.exit()
    bridge = Bridge(Path.home() / ".local/share", Path(os.environ["XDG_RUNTIME_DIR"]),
                    Path(__file__).with_name(f"{PLUGIN_ID}.zip"))
    actions = {"status": bridge.status, "install": bridge.install, "select": bridge.select,
               "temporary": bridge.temporary,
               "cpu_policy": lambda: bridge.cpu_policy(sys.stdin.buffer.read(MAX_CPU_POLICY + 1)),
               "clear_cpu_policy": bridge.clear_cpu_policy,
               "upgrade": bridge.upgrade, "restart_steam": bridge.restart_steam,
               "open_steam_keyboard": bridge.open_steam_keyboard}
    try:
        print(json.dumps(actions[sys.argv[1]](*sys.argv[2:])))
    except (OSError, RuntimeError, ValueError) as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
