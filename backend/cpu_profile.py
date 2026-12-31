"""CPU Boost preferences, direct Linux control and legacy OGUI migration."""

import json
from pathlib import Path
import subprocess
import threading


PROPERTIES = {"boost": "BoostEnabled", "smt": "SmtEnabled", "cores": "CoresEnabled"}
BUS = ("busctl", "--system", "--timeout=2s", "--json=short")
CPU = ("org.shadowblip.PowerStation", "/org/shadowblip/Performance/CPU", "org.shadowblip.CPU")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")


BOOST = Path("/sys/devices/system/cpu/cpufreq/boost")


class DirectBoost:
    """Hold only an explicit override and recover it across Decky reloads."""

    def __init__(self, directory):
        self.journal = directory / "direct-boost.json"
        self.lock = threading.Lock()

    def read(self):
        value = BOOST.read_text().strip()
        if value not in ("0", "1"):
            raise ValueError("Invalid CPU Boost state")
        return value == "1"

    def sync(self, requested):
        with self.lock:
            if requested is None and not self.journal.exists():
                return
            boot = BOOT_ID.read_text().strip()
            baseline = None
            if self.journal.exists():
                record = json.loads(self.journal.read_text())
                if record["boot"] == boot and type(record["baseline"]) is bool:
                    baseline = record["baseline"]
                else:
                    self.journal.unlink()
            if baseline is None and requested is None:
                return
            current = self.read()
            if baseline is None:
                baseline = current
                temporary = self.journal.with_suffix(".tmp")
                temporary.write_text(json.dumps({"boot": boot, "baseline": current}))
                temporary.replace(self.journal)
            desired = baseline if requested is None else requested
            if current != desired:
                BOOST.write_text("1" if desired else "0")
                if self.read() != desired:
                    raise RuntimeError("CPU Boost readback mismatch")
            if requested is None:
                self.journal.unlink()


def process_start():
    try:
        stat = Path("/proc/self/stat").read_text(encoding="utf-8")
        return stat.rsplit(") ", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def validate(value):
    if not isinstance(value, dict) or type(value.get("boost")) is not bool:
        return None
    settings = {"boost": value["boost"]}
    # Keep beta 1 settings in saved profiles, even while hardware hotplug is suspended.
    if type(value.get("smt")) is bool and type(value.get("cores")) is int and value["cores"] > 0:
        settings.update(smt=value["smt"], cores=value["cores"])
    return settings


def read_cpu():
    response = subprocess.run(
        (*BUS, "get-property", *CPU, *PROPERTIES.values(), "CoresCount"),
        check=True, capture_output=True, text=True, timeout=3,
    )
    boost, smt, cores, total = (json.loads(line)["data"] for line in response.stdout.splitlines())
    if (type(boost) is not bool or type(smt) is not bool or type(cores) is not int
            or type(total) is not int or not 1 <= cores <= total):
        raise ValueError("Invalid PowerStation CPU properties")
    return {"boost": boost, "smt": smt, "cores": cores}, total


def take_legacy_recovery(journal):
    pending = journal.with_suffix(".migration")
    if not pending.is_file() and not journal.is_file():
        return pending, None
    import fcntl

    with journal.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if journal.is_file():
            journal.replace(pending)
        try:
            record = json.loads(pending.read_text(encoding="ascii"))
        except FileNotFoundError:
            return pending, None
        baseline = validate(record.get("baseline")) if isinstance(record, dict) else None
        if baseline is None or record.get("boot") != BOOT_ID.read_text().strip():
            pending.unlink()
            return pending, None
        return pending, baseline["boost"]
