"""Recover Bazzite's power button service if it spins after suspend."""

import asyncio
import time


UNIT = "steamos-powerbuttond.service"
SAMPLE_SECONDS = 3
MIN_CORE_USAGE = 0.90


async def measure(systemctl):
    code, output, _ = await systemctl(
        "show", "-p", "ActiveState", "-p", "MainPID", "-p", "CPUUsageNSec", UNIT,
    )
    properties = dict(line.split("=", 1) for line in output.decode().splitlines() if "=" in line)
    pid = properties.get("MainPID", "0")
    cpu = properties.get("CPUUsageNSec", "")
    if code == 0 and properties.get("ActiveState") == "active" and pid != "0" and cpu.isdecimal():
        return pid, int(cpu), time.monotonic_ns()
    return None


async def recover(systemctl, suspend_offset, wake_offset, threshold, logger):
    previous = await measure(systemctl)
    if previous is None:
        return

    for _ in range(2):
        await asyncio.sleep(SAMPLE_SECONDS)
        current = await measure(systemctl)
        offset = suspend_offset()
        if current is None or offset is None or offset - wake_offset >= threshold:
            return
        pid, cpu, now = current
        previous_pid, previous_cpu, before = previous
        if pid != previous_pid or cpu - previous_cpu < (now - before) * MIN_CORE_USAGE:
            return
        previous = current

    code, _, error = await systemctl("try-restart", UNIT)
    if code == 0:
        logger.info("Restarted %s after sustained CPU use following resume.", UNIT)
    else:
        logger.warning("Could not restart %s after resume: %s", UNIT, error.decode(errors="replace").strip())


async def watch(run_in_session, username, home, suspend_offset, threshold, logger):
    async def systemctl(*args):
        return await run_in_session(username, home, "/usr/bin/systemctl", "--user", *args)

    previous = suspend_offset()
    while True:
        await asyncio.sleep(2)
        offset = suspend_offset()
        if offset is None:
            continue
        woke = previous is not None and offset - previous >= threshold
        previous = offset
        if woke:
            try:
                await recover(systemctl, suspend_offset, offset, threshold, logger)
            except (OSError, RuntimeError, TimeoutError) as error:
                logger.warning("Could not check %s after resume: %s", UNIT, error)
