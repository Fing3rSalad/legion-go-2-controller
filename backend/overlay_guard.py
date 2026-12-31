"""Session-only Game Mode relay. Run as the desktop user with system Python."""
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request

import dbus
import dbus.mainloop.glib
import gi
from Xlib import X, display

gi.require_version("Soup", "3.0")
from gi.repository import GLib, GLibUnix, Soup

SERVICE = "org.shadowblip.InputPlumber"
ROOT = "/org/shadowblip/InputPlumber"
COMPOSITE = "org.shadowblip.Input.CompositeDevice"
TARGET = "org.shadowblip.Input.Target"
PROPS = "org.freedesktop.DBus.Properties"
OM = "org.freedesktop.DBus.ObjectManager"
TYPES = {"ds5-edge": 48, "xbox-elite": 46}
KEYS = dict(zip("accept back action context l1 r1 l2 r2 up down left right select option l3 r3".split(), range(1, 17)))
# Watch readiness edges without consuming X11, D-Bus or backend data. An idle
# menu has no deadline. Only an outstanding event requires a GLib reply.
RECOVERY = """
import os, select, signal, subprocess, sys, time
worker, *sources = map(int, sys.argv[1:5])
events = select.epoll()
events.register(0, select.EPOLLIN)
events.register(worker, select.EPOLLIN)
for fd in sources:
    events.register(fd, select.EPOLLIN | select.EPOLLET)
deadline = None
while True:
    ready = dict(events.poll(-1 if deadline is None else max(0, deadline-time.monotonic())))
    if 0 in ready:
        data = os.read(0, 64)
        if b'D' in data:
            sys.exit()
        if not data:
            break
        deadline = None
    if worker in ready:
        break
    if deadline is not None and time.monotonic() >= deadline:
        # A pidfd can only refer to the relay that armed this helper.
        try:
            signal.pidfd_send_signal(worker, signal.SIGKILL)
        except ProcessLookupError:
            pass
        break
    if deadline is None and any(fd in ready for fd in sources):
        try:
            os.write(1, b'?')
        except BrokenPipeError:
            break
        deadline = time.monotonic() + 5
restore_mode = sys.argv[5]
args = [*sys.argv[6:], 'InterceptMode']
cmd = ['/usr/bin/busctl', '--timeout=2s']
if subprocess.check_output(cmd + ['get-property', *args]).strip() == b'u 3':
    subprocess.run(cmd + ['set-property', *args, 'u', restore_mode], check=True)
"""


def report(state, target="", reason=""):
    print(json.dumps(dict(state=state, target=str(target), reason=str(reason))), flush=True)


def safe(func):
    def callback(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except Exception as exc:
            self.stop(str(exc))
            return False
    return callback


def properties(bus, owner, path):
    return dbus.Interface(bus.get_object(owner, path, introspect=False), PROPS)


def detect(bus, mode=None):
    owner = str(bus.get_name_owner(SERVICE))
    manager = properties(bus, owner, ROOT + "/Manager")
    order = manager.Get("org.shadowblip.InputManager", "GamepadOrder", timeout=1)
    if len(order) != 1:
        return None
    path = order[0]
    device = properties(bus, owner, path)
    def get(key):
        return device.Get(COMPOSITE, key, timeout=1)
    if get("Name") != "Lenovo Legion Go 2":
        return None
    current = get("InterceptMode")
    if current not in ((0, 1) if mode is None else (mode,)):
        return None
    pads = [p for p in get("TargetDevices") if "/gamepad" in p]
    routes = get("DbusDevices")
    if len(pads) != 1 or len(routes) != 1:
        return None
    kind = str(properties(bus, owner, pads[0]).Get(TARGET, "DeviceType", timeout=1))
    return owner, str(path), str(routes[0]), kind


class Guard:
    def __init__(self, game, dry=False, wake=None):
        self.inherited_wake = wake
        self.game = game
        self.dry = dry
        self.loop = GLib.MainLoop()
        self.bus = dbus.SystemBus()
        self.http = Soup.Session(timeout=3)
        self.display = display.Display(":0")
        self.root = self.display.screen().root
        self.window = None
        self.candidates = set()
        self.titles = [self.display.intern_atom(n) for n in ("WM_NAME", "_NET_WM_NAME", "WM_CLASS")]
        self.atoms = [self.display.intern_atom(n) for n in
                      ("GAMESCOPE_FOCUSED_APP_GFX", "STEAM_OVERLAY", "STEAM_INPUT_FOCUS")]
        self.find_window()
        self.current = None
        self.deck_route = None
        self.generation = 0
        self.ws = self.backup = self.identity = self.route = None
        self.restore_mode = None
        self.held = set()
        self.repeats = {}
        self.pending = {}
        self.serial = 0
        self.setup_timer = self.backup_watch = None
        self.started = None
        self.sleep_session = self.focus_timer = None
        self.wake_until = 0
        self.restores_left = 0
        self.bus.add_signal_receiver(self.sleep_changed, "PrepareForSleep", "org.freedesktop.login1.Manager",
                                     bus_name="org.freedesktop.login1", path="/org/freedesktop/login1")
        self.bus.add_signal_receiver(self.changed, "PropertiesChanged", PROPS, bus_name=SERVICE, path_keyword="path",
                                     sender_keyword="sender")
        for member in ("InterfacesAdded", "InterfacesRemoved"):
            self.bus.add_signal_receiver(self.topology, member, OM, path=ROOT, bus_name=SERVICE)
        self.bus.add_signal_receiver(self.owner_changed, "NameOwnerChanged", dbus.BUS_DAEMON_IFACE,
                                     arg0=SERVICE, bus_name=dbus.BUS_DAEMON_NAME)
        self.bus.call_on_disconnection(lambda *_: self.loop.quit())

    def watch_title(self, window):
        self.candidates.add(window)
        window.change_attributes(event_mask=X.PropertyChangeMask, onerror=lambda *_: True)

    def find_window(self, initial=True):
        # Subscribe before discovery so a late Big Picture map cannot be lost.
        self.root.change_attributes(event_mask=X.PropertyChangeMask | X.SubstructureNotifyMask)
        if initial and not self.dry:
            for child in self.root.query_tree().children:
                self.watch_title(child)
        self.display.sync()
        tree = subprocess.check_output(["/usr/bin/xwininfo", "-display", ":0", "-root", "-tree"],
                                       text=True, timeout=3)
        match = re.search(r'^\s*(0x\w+) ".*Big\s+Picture.*": \("steamwebhelper" "steam"\)', tree, re.M)
        if not match:
            if self.dry:
                raise RuntimeError("Big Picture")
            return
        self.window = self.display.create_resource_object("window", int(match[1], 16))
        for child in self.candidates:
            if child != self.window:
                child.change_attributes(event_mask=0, onerror=lambda *_: True)
        self.candidates.clear()
        self.window.change_attributes(event_mask=X.PropertyChangeMask | X.StructureNotifyMask)
        self.root.change_attributes(event_mask=X.PropertyChangeMask)
        self.display.sync()

    def read(self):
        def number(win, atom):
            prop = win.get_full_property(atom, X.AnyPropertyType)
            return int(prop.value[0]) if prop and len(prop.value) == 1 else 0
        game, opened, focus = self.atoms
        return (number(self.root, game), number(self.window, opened), number(self.window, focus))

    def run(self):
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.loop.quit)
        flags = GLib.IO_IN | GLib.IO_ERR | GLib.IO_HUP
        GLib.io_add_watch(self.display.fileno(), flags, self.xevent)
        if not self.dry:
            GLib.io_add_watch(0, flags, lambda *_: self.loop.quit())
        try:
            if not self.xevent(None, GLib.IO_IN):
                return
            if not self.dry or self.identity:
                self.loop.run()
        finally:
            self.stop("exit")
            self.display.close()

    def xevent(self, fd, condition):
        try:
            if condition != GLib.IO_IN:
                raise RuntimeError("X11")
            refresh = self.current is None
            while True:
                discover = False
                lost = False
                while self.display.pending_events():
                    event = self.display.next_event()
                    if self.window is not None and event.type == X.DestroyNotify and event.window == self.window:
                        self.stop("idle")
                        self.current = self.window = self.deck_route = None
                        lost = True
                        discover = True
                    elif self.window is None:
                        if event.type in (X.CreateNotify, X.MapNotify):
                            self.watch_title(event.window)
                            discover = True
                        elif event.type == X.DestroyNotify:
                            self.candidates.discard(event.window)
                        elif event.type == X.PropertyNotify and event.atom in self.titles:
                            discover = True
                    elif event.type == X.PropertyNotify and event.atom in self.atoms:
                        refresh = True
                if discover:
                    self.find_window(initial=lost)
                    refresh = True
                    continue
                if self.window is None:
                    break
                if not refresh:
                    break
                state = self.read()
                refresh = False
                self.update_focus(state)
            return True
        except Exception:
            self.loop.quit()
            raise

    def release_buttons(self):
        self.cancel_repeats()
        for button in self.held:
            self.forward(button, False)
        self.held.clear()

    @safe
    def sleep_changed(self, sleeping):
        if sleeping:
            self.wake_until = 0
            self.sleep_session = self.generation if self.backup else None
            self.release_buttons()
        elif self.sleep_session == self.generation and self.backup:
            self.sleep_session = None
            self.wake_until = time.monotonic() + 10
            self.restores_left = 2

    def update_focus(self, state, expired=False):
        # Steam briefly drops focus twice during the wake video.
        if (not expired and self.backup and time.monotonic() < self.wake_until
                and state == (self.current[0], 1, 0)):
            if self.focus_timer is None:
                self.focus_timer = GLib.timeout_add(80, self.focus_timeout)
                self.release_buttons()
            return
        if self.focus_timer is not None:
            GLib.source_remove(self.focus_timer)
            self.focus_timer = None
        if state != self.current:
            self.deck_route = None
            self.current = state
            self.resync()

    @safe
    def focus_timeout(self):
        self.focus_timer = None
        self.update_focus(self.read(), expired=True)
        return self.drain()

    def topology(self, path, data):
        if any(part in path for part in ("/gamepad", "/CompositeDevice", "/target/dbus")):
            self.retarget()

    @safe
    def retarget(self):
        # GamepadOnly belongs to the composite, not to its virtual gamepad.
        # Keep the existing route and recovery helper only on the same device.
        if not self.backup:
            return self.resync()
        device = detect(self.bus, mode=3)
        if not device or device[:3] != self.identity[:3] or device[3] not in TYPES:
            return self.resync()
        if device == self.identity:
            return
        if self.read() != self.current:
            GLib.idle_add(self.drain)
            return self.stop("idle")
        if self.display.pending_events():
            GLib.idle_add(self.drain)
        self.release_buttons()
        self.restores_left = 0
        self.identity = device
        index, _, style = self.args
        kind = TYPES[device[3]]
        self.args = (index, kind, style)
        # Steam's controller list can lag behind InputPlumber. Reuse the
        # validated navigation slot until Steam publishes its new list.
        self.evaluate(f"""(()=>{{
          const apps=SteamUIStore.RunningApps;
          if (apps.length!==1 || (apps[0].appid>>>0)!=={self.current[0]}) return false;
          const f=FocusNavController;
          f.ChangeNavigationSource(1,{index},{kind},{style});
          return f.NavigationSourceGlyphInfo.Value.nControllerType==={kind};
        }})()""")
        report("active", device[3], "continuous")

    def owner_changed(self, name, old, new):
        self.deck_route = None
        self.resync()

    @safe
    def changed(self, iface, values, invalid, path, sender):
        if iface == "org.shadowblip.InputManager" and "GamepadOrder" in set(values) | set(invalid):
            return self.retarget()
        if not self.identity or sender != self.identity[0]:
            return
        names = set(values) | set(invalid)
        if iface == TARGET and "DeviceType" in names:
            return self.retarget()
        if path == self.identity[1] and iface == COMPOSITE:
            if self.backup and "InterceptMode" in names and values.get("InterceptMode") != 3:
                started = time.monotonic()
                mode = self.props.Get(COMPOSITE, "InterceptMode", timeout=1)
                if mode != 3:
                    if (mode == self.restore_mode and self.restores_left and started < self.wake_until
                            and self.restore_wake(started)):
                        return
                    return self.stop("external mode", disarm=True)
            if names & {"TargetDevices", "DbusDevices"}:
                self.retarget()

    def restore_wake(self, started):
        # The device and profile can each reset the original mode once during wake.
        # Never renew this allowance on a property change.
        self.restores_left -= 1
        if (self.identity[3] not in TYPES or detect(self.bus, self.restore_mode) != self.identity
                or self.ws.get_state() != Soup.WebsocketState.OPEN or self.backup.poll() is not None):
            return False
        state = self.read()
        GLib.idle_add(self.drain)
        if state != self.current or time.monotonic() >= self.wake_until:
            return False
        if self.props.Get(COMPOSITE, "InterceptMode", timeout=1) != self.restore_mode:
            return False
        self.props.Set(COMPOSITE, "InterceptMode", dbus.UInt32(3, variant_level=1), timeout=1)
        if self.props.Get(COMPOSITE, "InterceptMode", timeout=1) != 3:
            return False
        self.release_buttons()
        report("active", self.identity[3], f"wake {(time.monotonic()-started)*1000:.1f} ms")
        return True

    @safe
    def resync(self):
        self.started = time.monotonic()
        inherited, self.inherited_wake = self.inherited_wake, None
        self.stop("idle")
        if self.current is None:
            return
        app, overlay, focus = self.current
        if app != self.game or app in (0, 769) or (not self.dry and (overlay, focus) != (1, 1)):
            return
        device = detect(self.bus)
        if not device or device[3] not in TYPES:
            if device and device[3] == "deck-uhid" and not self.dry:
                # Only keep the identity of the bypassed route for this menu.
                self.deck_route = device[:3]
            report("bypass", device[3] if device else "")
            return
        if inherited and device[3] == inherited[0] and self.started < inherited[1] <= self.started + 10:
            # One remaining profile reset for the initially visible menu only.
            self.wake_until = inherited[1]
            self.restores_left = 1
        # Capture the idle mode before Steam's asynchronous navigation checks.
        # OGUI normally uses Pass (1), standalone InputPlumber uses None (0).
        self.restore_mode = int(properties(self.bus, *device[:2]).Get(COMPOSITE, "InterceptMode", timeout=1))
        if self.restore_mode not in (0, 1):
            return self.stop("busy")
        self.identity = device
        with urllib.request.urlopen("http://127.0.0.1:8080/json/list", timeout=1) as response:
            url, = [t["webSocketDebuggerUrl"] for t in json.load(response) if t["title"] == "SharedJSContext"]
        if not url.startswith("ws://127.0.0.1:8080/"):
            raise RuntimeError("Steam endpoint")
        self.http.websocket_connect_async(Soup.Message.new("GET", url), None, None, 0,
                                          None, self.connected, self.generation)
        self.setup_timer = GLib.timeout_add(3000, self.setup_timeout)

    def setup_timeout(self):
        self.setup_timer = None
        self.stop("timeout")
        return False

    @safe
    def connected(self, session, result, generation):
        if generation != self.generation:
            return
        self.ws = session.websocket_connect_finish(result)
        self.ws.connect("closed", lambda w: self.stop("Steam") if self.ws is w else None)
        self.ws.connect("message", self.message)
        self.snapshot(wait=not self.dry)

    def snapshot(self, wait):
        self.waiting_for_list = wait
        from_deck = not self.dry and self.deck_route == self.identity[:3]
        params = json.dumps([self.current[0], TYPES[self.identity[3]], self.dry, wait, from_deck])
        self.evaluate("""(([app,expected,dry,wait,fromDeck])=>{
          const f=FocusNavController,s=f.NavigationSource.Value;
          const apps=SteamUIStore.RunningApps.map(a=>a.appid>>>0);
          const pads=ControllerStore.GetControllers();
          const index=s.nActiveGamepadIndex>=0?s.nActiveGamepadIndex:s.nLastActiveGamepadIndex;
          let pad=pads.length===1?pads[0]:ControllerStore.GetController(index);
          const previous=f.NavigationSourceGlyphInfo.Value.nControllerType;
          // InputPlumber already switched away from Deck. Reuse Steam's single
          // navigation slot while its controller list still contains Deck.
          const resume=fromDeck && pads.length<=1 && (!pad || pad.eControllerType===100)
            && Number.isInteger(index) && index>=0 && (!pad || pad.nControllerIndex===index);
          if (resume) pad={eControllerType:expected,nControllerIndex:index,eControllerStyle:1};
          const valid=pad?.eControllerType===expected && Number.isInteger(pad.nControllerIndex)
            && pad.nControllerIndex>=0 && pad.eControllerStyle>0;
          // Steam can publish its controller list after the D-Bus topology change.
          // The listener only reports readiness. Never change glyphs asynchronously.
          if (wait && !valid && apps.length===1 && apps[0]===app) {
            const key=Object.getOwnPropertySymbols(ControllerStore)
              .find(k=>k.description==='mobx administration');
            const list=ControllerStore[key]?.values_?.get('m_controllerList');
            if (typeof list?.observe_==='function') return new Promise(resolve=>{
              const finish=result=>{clearTimeout(timer); dispose(); resolve(result)};
              const timer=setTimeout(()=>finish('expired'),2000);
              const dispose=list.observe_(event=>{
                if (event.newValue?.some(c=>c.eControllerType===expected)) finish('ready');
              },false);
            });
          }
          if (!dry && valid && apps.length===1 && apps[0]===app && (pads.length===1 || resume)
              && previous!==expected && typeof f.ChangeNavigationSource==='function')
            f.ChangeNavigationSource(1,pad.nControllerIndex,expected,pad.eControllerStyle);
          const g=f.NavigationSourceGlyphInfo.Value;
          return [apps,g.nControllerType,pad?.eControllerStyle,pad?.nControllerIndex,valid,previous,
            typeof f.OnButtonDown==='function' && typeof f.OnButtonUp==='function'];
        })(""" + params + ")", True)

    def evaluate(self, expression, setup=False, track=True):
        self.serial += 1
        self.ws.send_text(json.dumps(dict(id=self.serial, method="Runtime.evaluate",
                                          params=dict(expression=expression, returnByValue=True, awaitPromise=setup))))
        if track:
            self.pending[self.serial] = (setup, GLib.timeout_add(2500 if setup else 1500, self.no_reply, self.serial))

    def no_reply(self, key):
        self.pending.pop(key, None)
        self.stop("Steam timeout")
        return False

    @safe
    def message(self, ws, typ, payload):
        if ws != self.ws:
            return
        data = json.loads(payload.get_data())
        item = self.pending.pop(data.get("id"), None)
        if not item:
            return
        setup, timer = item
        GLib.source_remove(timer)
        response = data.get("result", {}).get("result", {})
        if "value" not in response:
            reason = data.get("error", {}).get("message", "missing Steam response")
            if not setup or not getattr(self, "waiting_for_list", False):
                return self.stop(reason)
            # Only retry setup. Never replay a navigation action.
            report("starting", self.identity[3], reason)
            return self.recheck()
        value = response["value"]
        if not setup:
            if value is not True:
                self.stop("Steam navigation")
            return
        if value in ("ready", "expired"):
            return self.recheck()
        apps, kind, style, index, valid, previous, available = value
        owner, path, route, target = self.identity
        if self.dry:
            report("check", target, (self.current, apps, kind, style, index, valid, available))
        if (apps != [self.current[0]] or not available or not valid
                or type(index) is not int or index < 0 or type(style) is not int):
            return self.stop("game or navigation")
        self.args = (index, kind, style)
        self.route = self.bus.add_signal_receiver(self.event, "InputEvent", "org.shadowblip.Input.DBusDevice",
                                                  bus_name=owner, path=route)
        if detect(self.bus, self.restore_mode) != self.identity:
            return self.stop("target changed")
        if kind != TYPES[target]:
            return self.stop("glyph mismatch")
        if self.dry:
            report("ready", target)
            self.loop.quit()
            return
        # A close may have arrived while Steam or D-Bus was answering.
        if self.read() != self.current:
            self.current = None
            GLib.idle_add(self.drain)
            return self.stop("idle")
        if self.display.pending_events():
            GLib.idle_add(self.drain)
        self.props = properties(self.bus, owner, path)
        GLib.source_remove(self.setup_timer)
        self.setup_timer = None
        self.arm_backup(owner, path)
        if self.props.Get(COMPOSITE, "InterceptMode", timeout=1) != self.restore_mode:
            return self.stop("busy", disarm=True)
        self.props.Set(COMPOSITE, "InterceptMode", dbus.UInt32(3, variant_level=1), timeout=1)
        if self.props.Get(COMPOSITE, "InterceptMode", timeout=1) != 3:
            return self.stop("activation")
        self.deck_route = None
        elapsed = round((time.monotonic() - self.started) * 1000, 1)
        report("active", target, f"{elapsed} ms, glyphs {previous}->{kind}")

    def arm_backup(self, owner, path):
        from contextlib import ExitStack
        with ExitStack() as stack:
            worker = os.pidfd_open(os.getpid())
            stack.callback(os.close, worker)
            backend = os.dup(0)
            stack.callback(os.close, backend)
            fds = (worker, backend, self.display.fileno(), self.bus.get_unix_fd())
            self.backup = subprocess.Popen(
                ["/usr/bin/python3", "-IBSu", "-c", RECOVERY, *map(str, fds),
                 str(self.restore_mode), owner, path, COMPOSITE],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                pass_fds=fds, start_new_session=True)
        self.backup_watch = GLib.io_add_watch(self.backup.stdout.fileno(),
            GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.backup_event)

    @safe
    def backup_event(self, fd, condition):
        if condition != GLib.IO_IN or os.read(fd, 1) != b'?':
            self.backup_watch = None
            self.stop("recovery offline")
            return False
        self.backup.stdin.write(b'A')
        return True

    def recheck(self):
        state = self.read()
        GLib.idle_add(self.drain)
        if state != self.current or detect(self.bus, self.restore_mode) != self.identity:
            return self.stop("idle")
        self.snapshot(wait=False)

    def drain(self):
        self.xevent(None, GLib.IO_IN)
        return False

    def forward(self, b, down, repeat=False, track=True):
        index, kind, style = self.args
        method = "OnButtonDown" if down else "OnButtonUp"
        self.evaluate(f"""(()=>{{const f=FocusNavController;
            f.{method}({b},1,{index},{str(repeat).lower()},{kind},{style});
            return f.NavigationSourceGlyphInfo.Value.nControllerType==={kind};
        }})()""", track=track)

    @safe
    def repeat(self, b):
        self.repeats.pop(b, None)
        if b in self.held:
            self.forward(b, True, True)
            self.repeats[b] = GLib.timeout_add(125, self.repeat, b)
        return False

    @safe
    def event(self, key, value):
        if not self.backup or self.focus_timer is not None:
            return
        key = key.removeprefix("ui_")
        # InputPlumber sends these natively after returning to Pass. Forwarding
        # the same press to Steam toggles the panel twice.
        if key in ("guide", "quick"):
            if value >= 0.55:
                self.cancel_repeats()
                # Don't undo the native transition to Pass just after resume.
                self.restores_left = 0
            return
        b = KEYS.get(key)
        if not b:
            return
        down = value >= (0.3 if b in self.held else 0.55)
        if (b in self.held) == down:
            return
        (self.held.add if down else self.held.discard)(b)
        if down and b in (1, 2):
            self.cancel_repeats()
        self.forward(b, down)
        if 9 <= b <= 12:
            if down:
                self.repeats[b] = GLib.timeout_add(450, self.repeat, b)
            elif b in self.repeats:
                GLib.source_remove(self.repeats.pop(b))

    def cancel_repeats(self):
        for timer in self.repeats.values():
            GLib.source_remove(timer)
        self.repeats.clear()

    def stop(self, reason, disarm=False):
        self.inherited_wake = None
        self.wake_until = 0
        self.restores_left = 0
        self.sleep_session = None
        if self.focus_timer is not None:
            GLib.source_remove(self.focus_timer)
            self.focus_timer = None
        self.generation += 1
        self.identity = None
        backup, self.backup = self.backup, None
        if self.backup_watch is not None:
            GLib.source_remove(self.backup_watch)
            self.backup_watch = None
        if backup:
            try:
                if not disarm and self.props.Get(COMPOSITE, "InterceptMode", timeout=1) == 3:
                    self.props.Set(COMPOSITE, "InterceptMode", dbus.UInt32(self.restore_mode, variant_level=1), timeout=1)
                    if self.props.Get(COMPOSITE, "InterceptMode", timeout=1) == 3:
                        raise RuntimeError("InterceptMode")
                backup.stdin.write(b"D")
            except Exception:
                reason = "recovery"
            finally:
                backup.stdin.close()
                backup.wait(timeout=6)
                backup.stdout.close()
        self.cancel_repeats()
        if self.setup_timer:
            GLib.source_remove(self.setup_timer)
            self.setup_timer = None
        for _, timer in self.pending.values():
            GLib.source_remove(timer)
        self.pending.clear()
        if self.route:
            self.route.remove()
            self.route = None
        if self.ws:
            try:
                if self.ws.get_state() == Soup.WebsocketState.OPEN:
                    for b in self.held:
                        self.forward(b, False, track=False)
                    self.ws.close(1000, "done")
            finally:
                self.ws = None
        self.held.clear()
        if self.dry:
            if reason not in ("idle", "exit"):
                report("error", reason=reason)
                self.loop.quit()
        else:
            report("idle" if reason in ("idle", "exit") else "error", reason=reason)


if __name__ == "__main__":
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    wake = (sys.argv[3], float(sys.argv[4])) if len(sys.argv) == 5 and sys.argv[2] == "--wake" else None
    Guard(int(sys.argv[1]), dry="--check" in sys.argv[2:], wake=wake).run()
