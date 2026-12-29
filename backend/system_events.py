"""Dedicated read-only sd-bus connection for InputPlumber and logind signals."""

import asyncio
import ctypes as C
import os
import subprocess


INPUT = "org.shadowblip.InputPlumber"
LOGIN = "org.freedesktop.login1"
MATCHES = (
    f"sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='{INPUT}'",
    f"sender='{INPUT}',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged',"
    "arg0='org.shadowblip.Input.CompositeDevice'",
    f"sender='{INPUT}',interface='org.freedesktop.DBus.ObjectManager',member='InterfacesAdded'",
    f"sender='{INPUT}',interface='org.freedesktop.DBus.ObjectManager',member='InterfacesRemoved'",
    f"sender='{LOGIN}',interface='org.freedesktop.login1.Manager',member='PrepareForSleep'",
)
PTR = C.c_void_p
HANDLER = C.CFUNCTYPE(C.c_int, PTR, PTR, PTR)


def system_stopping():
    """Only skip normal unload work when PID 1 confirms a system shutdown."""
    try:
        # "stopping" has a nonzero exit status, as do several normal states.
        result = subprocess.run(["/usr/bin/systemctl", "is-system-running"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=.4)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.stdout.strip() == b"stopping"


def checked(result):
    if result < 0:
        raise OSError(-result, os.strerror(-result))
    return result


class SystemEvents:
    def __init__(self):
        lib = C.CDLL("libsystemd.so.0")

        def bind(name, args, result=C.c_int):
            function = getattr(lib, "sd_bus_" + name)
            function.argtypes, function.restype = args, result
            return function

        open_bus = bind("open_system", [C.POINTER(PTR)])
        self._close = bind("close_unref", [PTR], PTR)
        match = bind("add_match", [PTR, PTR, C.c_char_p, HANDLER, PTR])
        self._process = bind("process", [PTR, PTR])
        self._member = bind("message_get_member", [PTR], C.c_char_p)
        self._read = bind("message_read_basic", [PTR, C.c_char, PTR])
        get_fd = bind("get_fd", [PTR])
        self._pending = set()
        self._callback = HANDLER(self._receive)
        self.bus = PTR()
        checked(open_bus(C.byref(self.bus)))
        try:
            for rule in MATCHES:
                checked(match(self.bus, None, ("type='signal'," + rule).encode(), self._callback, None))
            self.fd = checked(get_fd(self.bus))
        except BaseException:
            self.close()
            raise

    def _receive(self, message, *_):
        if self._member(message) == b"PrepareForSleep":
            sleeping = C.c_int()
            if self._read(message, b"b", C.byref(sleeping)) > 0:
                self._pending.add("suspend" if sleeping.value else "resume")
        else:
            self._pending.add("input")
        return 0

    def drain(self):
        while checked(self._process(self.bus, None)):
            pass
        pending, self._pending = self._pending, set()
        return pending

    def close(self):
        if self.bus:
            self.bus = self._close(self.bus)
        self._callback = None


async def watch(changed, resume, offset, threshold, logger, *, suspend=None):
    loop = asyncio.get_running_loop()
    failed = False
    while True:
        bus = None
        try:
            bus = SystemEvents()
            ready = asyncio.Event()
            loop.add_reader(bus.fd, ready.set)
            changed()
            if failed:
                logger.info("System bus notifications restored")
            failed = False
            while True:
                ready.clear()
                changes = bus.drain()
                if "suspend" in changes and suspend:
                    suspend()
                if "resume" in changes:
                    resume()
                elif "input" in changes:
                    changed()
                await ready.wait()
        except (OSError, AttributeError, NotImplementedError) as error:
            if not failed:
                logger.warning("System bus unavailable, using recovery checks: %s", error)
            failed = True
        finally:
            if bus:
                loop.remove_reader(bus.fd)
                bus.close()
        previous = offset()
        await asyncio.sleep(5)
        current = offset()
        if previous is not None and current is not None and current - previous >= threshold:
            resume()
        changed()

