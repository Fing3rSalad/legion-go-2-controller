"""Own the optional, read-only Gyro DSU process for the Decky plugin."""

import ctypes
import errno
from inspect import getsource
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib


ADDRESS = ("127.0.0.1", 26760)
PACKAGE = Path(__file__).resolve().parent
if PACKAGE.name == "backend":
    PACKAGE = PACKAGE.parent
BINARY = PACKAGE / "vendor" / "gyro-dsu" / "LegionGoGyroDSU-Go2"


def version_request():
    packet = bytearray(struct.pack("<4sHHIII", b"DSUC", 1001, 4, 0, os.getpid() & 0xFFFFFFFF, 0x100000))
    struct.pack_into("<I", packet, 8, zlib.crc32(packet))
    return packet


class GyroDsu:
    def __init__(self, marker, logger, *, address=ADDRESS, binary=BINARY):
        self.marker = marker
        self.logger = logger
        self.address = address
        self.binary = binary
        self.lock = threading.Lock()
        self.process = None
        self.error = None
        self.right_available = False
        self.status_fd = None
        self.retry_at = 0.0
        self.retiring = False

    @property
    def installed(self):
        return self.marker.is_file()

    @property
    def running(self):
        process = self.process
        return process is not None and process.poll() is None

    def install(self):
        with self.lock:
            if self.retiring:
                return False
            try:
                if not self.binary.is_file():
                    raise OSError("Packaged DSU executable is missing")
                self.binary.chmod(0o755)
                self.marker.touch()
                self.error = None
                return True
            except OSError as error:
                self.error = "gyroDsuInstallFailed"
                self.logger.warning("DSU installation: %s", error)
                return False

    def status(self):
        with self.lock:
            running = self.running
            if running:
                self._read_right_status()
            return {"installed": self.installed, "running": running, "error": self.error,
                    "rightAvailable": running and self.right_available}

    def read_event(self):
        with self.lock:
            return self._read_right_status()

    def _read_right_status(self):
        if self.status_fd is None:
            return
        try:
            chunk = os.read(self.status_fd, 4096)
        except BlockingIOError:
            return True
        if chunk:
            self.right_available = chunk.endswith(b"1")
        return bool(chunk)

    def _confirm_start(self):
        deadline = time.monotonic() + 0.8
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(0.1)
            client.connect(self.address)
            while self.running and time.monotonic() < deadline:
                try:
                    client.send(version_request())
                    reply = client.recv(128)
                except (ConnectionRefusedError, TimeoutError):
                    time.sleep(0.04)
                    continue
                if (len(reply) == 22 and reply[:4] == b"DSUS"
                        and struct.unpack_from("<IH", reply, 16) == (0x100000, 1001)):
                    return self.running
        return False

    def sync(self, enabled, *, force=False):
        with self.lock:
            if not enabled or self.retiring or not self.installed:
                self._stop()
                if self.error != "gyroDsuInstallFailed":
                    self.error = None
                self.retry_at = 0.0
                return
            if self.running:
                self._read_right_status()
                return
            if not force and time.monotonic() < self.retry_at:
                return
            self._stop()
            self.retry_at = time.monotonic() + 5
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.bind(self.address)
            except OSError as error:
                self.error = "gyroDsuPortBusy" if error.errno == errno.EADDRINUSE else "gyroDsuStartFailed"
                return
            env = dict(os.environ, LGDSU_IP=self.address[0], LGDSU_PORT=str(self.address[1]))
            env.pop("LGDSU_GYRO_MATRIX", None)
            env.pop("LGDSU_ACCEL_MATRIX", None)
            try:
                if not os.access(self.binary, os.X_OK):
                    self.binary.chmod(0o755)
                self.status_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
                try:
                    self.process = subprocess.Popen(
                        ["/usr/bin/python3", "-I", str(Path(__file__).resolve()), "run",
                         str(os.getpid()), str(self.binary)],
                        env={**env, "LGDSU_STATUS_FD": str(write_fd)}, pass_fds=(write_fd,),
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                finally:
                    os.close(write_fd)
                if not self._confirm_start():
                    raise RuntimeError("DSU did not respond on the configured port")
                self.error = None
            except (OSError, RuntimeError) as error:
                self._stop()
                self.error = "gyroDsuStartFailed"
                self.logger.warning("DSU startup: %s", error)

    def _stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=0.6)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process = None
        if self.status_fd is not None:
            os.close(self.status_fd)
            self.status_fd = None
        self.right_available = False

    def close(self):
        self.retiring = True
        self.sync(False)

    def schedule_uninstall_cleanup(self):
        try:
            marker_identity = self.marker.stat()
        except FileNotFoundError:
            return
        # Decky can replace the whole installation directory on an upgrade.
        identity = (marker_identity.st_ino, marker_identity.st_mtime_ns)
        subprocess.run(
            ["/usr/bin/systemd-run", "--quiet", "--collect", "--property=Type=exec",
             "--description=Remove Legion Go 2 DSU consent after uninstall",
             "/usr/bin/python3", "-I", "-c", CLEANUP_WORKER, str(PACKAGE), str(self.marker),
             *(str(value) for value in identity)],
            check=True, timeout=3,
        )


def remove_if_uninstalled(package, marker, identity=None, *, wait=15, grace=20, interval=0.25):
    deadline = time.monotonic() + wait
    missing_since = None
    while True:
        now = time.monotonic()
        if package.exists():
            if missing_since is not None or now >= deadline:
                return
        elif missing_since is None:
            missing_since = now
        elif now - missing_since >= grace:
            try:
                current = marker.stat()
            except FileNotFoundError:
                return
            if not package.exists() and (identity is None or identity == (current.st_ino, current.st_mtime_ns)):
                marker.unlink(missing_ok=True)
            return
        time.sleep(interval)


CLEANUP_WORKER = "\n".join((
    "import sys, time",
    "from pathlib import Path",
    getsource(remove_if_uninstalled),
    "remove_if_uninstalled(Path(sys.argv[1]), Path(sys.argv[2]), tuple(map(int, sys.argv[3:5])))",
))


def run(parent, binary):
    # Arm parent death before exec; the second check covers a parent exiting
    # before the child managed to set it. No shell or persistent service.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_PDEATHSIG)")
    if os.getppid() != parent:
        return
    os.execv(binary, [binary, "--motion-source=legion-go-2-decky"])


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(int(sys.argv[2]), sys.argv[3])
