"""Validate saved Boost settings and migrate recovery state from earlier betas."""

import json
from pathlib import Path
import subprocess


PROPERTIES = {"boost": "BoostEnabled", "smt": "SmtEnabled", "cores": "CoresEnabled"}
BUS = ("busctl", "--system", "--timeout=2s", "--json=short")
CPU = ("org.shadowblip.PowerStation", "/org/shadowblip/Performance/CPU", "org.shadowblip.CPU")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")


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
