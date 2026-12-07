"""Decky backend: supervise the measured HID -> InputPlumber relay."""
import asyncio
from contextlib import closing
import json
import os
import time
from pathlib import Path

import decky
import importlib.util


def _load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"gyro_selector_{name}", Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


targets = _load_sibling("targets")
button_keys = _load_sibling("button_keys")
ogui_bridge = _load_sibling("ogui_bridge")
joystick_rgb = _load_sibling("joystick_rgb")
fan_logic = _load_sibling("fan_logic")
fan_control = _load_sibling("fan_control")

MODES = {"native", "left", "right", "both"}
RELAY_ERROR_CODES = {"filterFailed", "calibrationNeeded"}

class Plugin:
    async def _main(self):
        self.dir = Path(decky.DECKY_PLUGIN_SETTINGS_DIR)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pref = self.dir / "gyro-selector.json"
        self.bias = self.dir / "gyro-bias.json"
        self.relay_module = None
        self.gyro_reader = None
        self.gyro_test_lock = asyncio.Lock()
        self.gyro_test_frame = None
        self.gyro_test_heartbeat = 0
        self.relay = Path(__file__).with_name("relay.py")
        self.mode, self.auto = "native", False
        self.buttons = {}
        self.rgb = joystick_rgb.JoystickRgb(logger=decky.logger)
        self.fan = fan_control.FanControl(self.dir / "fan-control.json", decky.logger,
                                          fan_logic, joystick_rgb.suspend_offset,
                                          joystick_rgb.SUSPEND_THRESHOLD_SECONDS)
        self.fan_changed = asyncio.Event()
        await asyncio.to_thread(self.fan.start)
        try:
            s = json.loads(self.pref.read_text())
            if not isinstance(s, dict):
                s = {}
            if s.get("mode") in MODES:
                self.mode = s["mode"]
            self.auto = s.get("auto") is True
            self.buttons = button_keys.configured_keys(s.get("buttons"))
        except (OSError,ValueError,TypeError):
            pass
        self.proc = None
        self.reader = None
        self.worker_mode = None
        self.buttons_active = False
        self.button_message = ""
        self.lock = asyncio.Lock()
        self.ogui_lock = asyncio.Lock()
        self.ogui = {"state": "checking", "preferred": ""}
        self.ogui_check_after = 0
        self.ogui_load_until = time.monotonic() + 15
        self.ogui_suspend_offset = joystick_rgb.suspend_offset()
        self.ogui_message = ""
        self.reconnect = asyncio.Event()
        self.status = "native" if self.mode == "native" else "stopped"
        self.message = "nativeActive" if self.mode == "native" else "chooseSource"
        self.closing = False
        self.target = ""
        self.target_name = ""
        self.watch_allowed = self.auto and self.mode != "native" and self.bias.is_file()
        if os.geteuid() != 0:
            self.status = "error"
            self.message = "rootRequired"
            self.watch_allowed = False
        try:
            self._cache_ogui(await self._ogui_call("upgrade"))
        except Exception as error:
            decky.logger.warning("Mise à jour de l’extension OGUI : %s", error)
        await self._refresh_target()
        self.watch = asyncio.create_task(self._supervise())
        self.rgb_watch = asyncio.create_task(self.rgb.watch())
        self.fan_watch = asyncio.create_task(self._watch_fan())

    async def _watch_fan(self):
        while not self.closing:
            self.fan_changed.clear()
            interval = await asyncio.to_thread(self.fan.tick)
            try:
                await asyncio.wait_for(self.fan_changed.wait(), interval)
            except asyncio.TimeoutError:
                pass

    async def get_fan_status(self):
        return await asyncio.to_thread(self.fan.status)

    async def set_fan_settings(self, changes):
        result = await asyncio.to_thread(self.fan.update, changes)
        self.fan_changed.set()
        return result

    async def reset_fan_settings(self):
        result = await asyncio.to_thread(self.fan.reset)
        self.fan_changed.set()
        return result

    def _save(self):
        tmp = self.pref.with_suffix(".tmp")
        with open(tmp,"w") as f:
            json.dump({"mode": self.mode, "auto": self.auto, "buttons": self.buttons},f)
        os.replace(tmp,self.pref)

    def _result(self):
        return {"mode": self.mode, "state": self.status, "message": self.message,
                "auto": self.auto, "calibrated": self.bias.is_file(),
                "running": self.proc is not None and self.proc.returncode is None,
                "target": self.target, "targetName": self.target_name,
                "buttons": self.buttons, "buttonsActive": self.buttons_active,
                "buttonMessage": self.button_message, "ogui": self.ogui,
                "oguiMessage": self.ogui_message}

    async def get_status(self, refresh_ogui=False):
        offset = joystick_rgb.suspend_offset()
        resumed = (offset is not None and self.ogui_suspend_offset is not None
                   and offset - self.ogui_suspend_offset >= joystick_rgb.SUSPEND_THRESHOLD_SECONDS)
        self.ogui_suspend_offset = offset
        if refresh_ogui is True or resumed:
            self._check_ogui_after_session_change()
        if time.monotonic() >= self.ogui_check_after:
            async with self.ogui_lock:
                if time.monotonic() >= self.ogui_check_after:
                    await self._refresh_ogui()
        return self._result()

    async def get_gyro_test(self):
        if self.closing:
            return None
        async with self.gyro_test_lock:
            proc = self.proc
            now = time.monotonic()
            if proc and proc.returncode is None and proc.stdin and self.worker_mode != "native":
                if now >= self.gyro_test_heartbeat:
                    self.gyro_test_heartbeat = now + .25
                    try:
                        proc.stdin.write(b"1")
                        await proc.stdin.drain()
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                frame = self.gyro_test_frame
                if frame and self.status == "active" and now - frame["time"] < .25:
                    return frame
                if self.status == "active":
                    return None
            if self.gyro_reader is None:
                self.gyro_reader = self._relay_api().GyroReader(self.bias)
            return await asyncio.to_thread(self.gyro_reader.sample)

    async def get_rgb_status(self):
        return self.rgb.status()

    async def track_rgb_settings(self):
        return self.rgb.track()

    async def track_steam_rgb_brightness(self, enabled, brightness):
        if not self.closing and type(enabled) is bool and type(brightness) is int and 0 <= brightness <= 100:
            self.rgb.track_steam_brightness(enabled, brightness)

    async def set_rgb_settings(self, changes):
        if self.closing or not isinstance(changes, dict):
            return self.rgb.status(failed=True)
        limits = {"hue": 300, "brightness": 100, "speed": 100}
        for key, value in changes.items():
            if key == "enabled" and type(value) is bool:
                continue
            if key == "effect" and value in joystick_rgb.RGB_EFFECTS:
                continue
            if key in limits and type(value) is int and 0 <= value <= limits[key]:
                continue
            return self.rgb.status(failed=True)
        return self.rgb.change(changes)

    async def _ogui_call(self, action, *args):
        return await ogui_bridge.call(getattr(decky, "DECKY_USER", ""),
                                      decky.DECKY_USER_HOME, action, *args)

    def _check_ogui_after_session_change(self):
        self.ogui_load_until = time.monotonic() + 15
        self.ogui_check_after = 0

    def _cache_ogui(self, status):
        self.ogui = status
        now = time.monotonic()
        # A newly started session may need a few checks before the extension responds.
        self.ogui_check_after = (now + 2 if status["state"] == "waiting"
                                 and now + 2 <= self.ogui_load_until else float("inf"))

    async def _refresh_ogui(self):
        try:
            status = await self._ogui_call("status")
        except Exception as error:
            decky.logger.warning("État de l’extension OGUI indisponible : %s", error)
            status = {"state": "unavailable", "preferred": ""}
        self._cache_ogui(status)

    async def install_ogui_extension(self):
        async with self.ogui_lock:
            self.ogui_message = ""
            try:
                self._cache_ogui(await self._ogui_call("install"))
            except Exception as error:
                decky.logger.warning("Installation de l’extension OGUI : %s", error)
                self.ogui_message = "installFailed"
        return self._result()

    async def restart_steam(self):
        async with self.ogui_lock:
            try:
                await self._ogui_call("restart_steam")
                self._check_ogui_after_session_change()
                self.ogui_message = "restartRequested"
            except Exception as error:
                decky.logger.warning("Relance de Steam : %s", error)
                self.ogui_message = "restartFailed"
        return self._result()

    async def set_controller(self, target):
        async with self.ogui_lock:
            self.ogui_message = ""
            try:
                if not isinstance(target, str) or target not in ogui_bridge.TARGETS:
                    return self._result()
                reply = await self._ogui_call("select", target)
                match reply["result"]:
                    case "saved":
                        for _ in range(8):
                            if await self._refresh_target() and self.target == target:
                                break
                            await asyncio.sleep(0.35)
                        else:
                            self.ogui_message = "controllerSavedUnverified"
                    case "device_missing":
                        self.ogui_message = "controllerDeviceMissing"
                    case "game_override":
                        self.ogui_message = "controllerGameOverride"
                    case _:
                        self.ogui_message = "controllerSaveFailed"
            except Exception as error:
                decky.logger.warning("Changement de manette OGUI : %s", error)
                self.ogui_message = "controllerUnconfirmed"
            await self._refresh_ogui()
        return self._result()

    def _relay_api(self):
        if self.relay_module is None:
            self.relay_module = _load_sibling("relay")
        return self.relay_module

    def _read_target(self):
        try:
            with closing(self._relay_api().SD()) as bus:
                return targets.current(bus)
        except (ImportError, AttributeError, OSError, RuntimeError, ValueError):
            return targets.current()

    async def _refresh_target(self):
        try:
            self.target, self.target_name = await asyncio.to_thread(self._read_target)
            return True
        except Exception:
            self.target_name = ""
            return False

    def _suspend_xbox(self):
        self.status = "suspended"
        self.message = "xboxUnavailable"

    def _desired_worker(self):
        if self.watch_allowed and self.mode != "native" and self.target != "xbox-elite" and self.bias.is_file():
            return self.mode
        return "native" if self.buttons else None

    def _idle_status(self):
        if self.mode == "native":
            self.status = "native"
            self.message = "nativeRestored"
        elif self.target == "xbox-elite":
            self._suspend_xbox()
        else:
            self.status = "stopped"
            self.message = "chooseSource"

    async def _start(self, recalibrate=False, cached_only=False, *, mode=None):
        source = self.mode if mode is None else mode
        if self.closing or (source == "native" and not self.buttons):
            return
        if source != "native" and self.target == "xbox-elite":
            self._suspend_xbox()
            return
        if os.geteuid() != 0:
            raise RuntimeError("Decky doit exécuter ce plugin avec les droits root.")
        args = ["/usr/bin/python3","-u",str(self.relay),source,"--seconds","0","--orientation","auto",
                "--routing","profile","--decky-parent",str(os.getpid()),"--bias-file",str(self.bias)]
        if source != "native":
            args.append("--gyro-monitor")
        for button, key in self.buttons.items():
            args.extend((f"--{button}-key", key))
        if recalibrate:
            args.append("--recalibrate")
        if cached_only:
            args.append("--cached-only")
        self.button_message = ""
        if source == "native":
            self._idle_status()
        else:
            self.status = "starting"
            self.message = "gyroPreparing"
        proc = await asyncio.create_subprocess_exec(*args,stdin=asyncio.subprocess.PIPE if source != "native" else None,
                                                       stdout=asyncio.subprocess.PIPE,
                                                       stderr=asyncio.subprocess.STDOUT)
        self.gyro_test_frame = None
        self.gyro_test_heartbeat = 0
        self.proc = proc
        self.worker_mode = source
        self.reader = asyncio.create_task(self._read(proc, source))

    async def _read(self, proc, source):
        active = False
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            msg = line.decode(errors="replace").strip()
            if msg.startswith("GYRO_TEST "):
                if self.proc is proc:
                    self.gyro_test_frame = json.loads(msg.removeprefix("GYRO_TEST "))
                continue
            decky.logger.info(msg)
            if self.proc is not proc or self.status == "stopping":
                continue
            if msg == "BUTTONS ACTIVE":
                self.buttons_active = True
                self.button_message = ""
            elif msg.startswith("ACTIVE "):
                active = True
                self.watch_allowed = True
                self.buttons_active = bool(self.buttons)
                self.button_message = ""
                self.status = "active"
                self.message = f"{self.mode}Active"
            elif msg.startswith("CALIBRATION"):
                self.status = "calibration"
                self.message = "calibrationHold" if msg.startswith("CALIBRATION MEASURE") else "calibrationWait"
            elif msg.startswith("RECONNECTING "):
                self.status = "reconnecting"
                self.message = "gyroReconnect"
            elif msg.startswith(("Erreur", "ATTENTION")):
                code = msg.removeprefix("Erreur [").split("]", 1)[0]
                if code not in RELAY_ERROR_CODES:
                    if msg.startswith("ATTENTION"):
                        code = "restoreFailed"
                    else:
                        code = "calibrationFailed" if self.status == "calibration" else "relayFailed"
                if self.buttons:
                    self.button_message = code if source != "native" or code == "restoreFailed" else "buttonsFailed"
                if source != "native":
                    self.message = code
                    self.status = "error"
        await proc.wait()
        if self.proc is proc:
            self.buttons_active = False
        if source == "native":
            return
        if self.proc is proc and self.status not in {"stopping","native"}:
            self.status = "reconnecting" if self.watch_allowed else ("error" if proc.returncode else "stopped")
            if self.watch_allowed:
                self.message = "relayRetry"
                if active:
                    self.reconnect.set()

    async def _return_native(self):
        if os.geteuid() != 0:
            raise RuntimeError("Droits root manquants dans Decky. Réinstaller le plugin puis redémarrer Decky.")
        proc = await asyncio.create_subprocess_exec("/usr/bin/python3","-u",str(self.relay),"native",
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
        try:
            out,_ = await asyncio.wait_for(proc.communicate(),timeout=15)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("Délai de restauration dépassé.")
        if proc.returncode:
            raise RuntimeError(out.decode(errors="replace").strip() or "Restauration impossible")
        if out:
            decky.logger.info(out.decode(errors="replace").strip())

    async def _stop(self):
        proc = self.proc
        self.status = "stopping"
        if proc is not None and proc.returncode is None:
            self._terminate_relay()
            try:
                await asyncio.wait_for(proc.wait(),timeout=12)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        if self.reader:
            try:
                await asyncio.wait_for(self.reader,timeout=2)
            except (asyncio.TimeoutError,asyncio.CancelledError):
                pass
        self.proc = self.reader = None
        self.worker_mode = None
        self.buttons_active = False
        await self._return_native()

    def _terminate_relay(self):
        if self.proc is not None and self.proc.returncode is None:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass

    async def set_mode(self, mode):
        if mode not in MODES:
            return self._result()
        async with self.lock:
            self.watch_allowed = False
            try:
                await self._stop()
                self.mode = mode
                self._save()
                if mode == "native":
                    self._idle_status()
                    await self._start(mode="native")
                elif self.target == "xbox-elite":
                    self.watch_allowed = True
                    self._suspend_xbox()
                    await self._start(mode="native")
                else:
                    await self._start()
            except Exception as e:
                decky.logger.warning("Changement de source gyro : %s", e)
                self.status = "error"
                self.message = "relayFailed"
        return self._result()

    async def set_button(self, button, key):
        if not isinstance(button, str) or not isinstance(key, str):
            return self._result()
        if button not in button_keys.BUTTON_SOURCES or (key != "default" and key not in button_keys.KEYS):
            return self._result()
        async with self.lock:
            if self.buttons.get(button, "default") == key:
                return self._result()
            if self.proc is not None and self.proc.returncode is None and self.worker_mode == self.mode != "native":
                self.watch_allowed = True
            try:
                await self._stop()
                if key == "default":
                    self.buttons.pop(button, None)
                else:
                    self.buttons[button] = key
                self._save()
                self.button_message = ""
                desired = self._desired_worker()
                if desired:
                    await self._start(cached_only=desired != "native", mode=desired)
                else:
                    self._idle_status()
            except Exception as e:
                decky.logger.warning("Affectation des boutons : %s", e)
                self.button_message = "buttonsFailed"
                self._idle_status()
        return self._result()

    async def recalibrate(self):
        if self.mode == "native" or self.target == "xbox-elite":
            return self._result()
        async with self.lock:
            self.watch_allowed = False
            try:
                await self._stop()
                await self._start(recalibrate=True)
            except Exception as e:
                decky.logger.warning("Calibration gyro : %s", e)
                self.status = "error"
                self.message = "calibrationFailed"
        return self._result()

    async def set_auto(self, enabled):
        if type(enabled) is not bool:
            return self._result()
        async with self.lock:
            self.auto = enabled
            self._save()
            if enabled and self.bias.is_file() and self.mode != "native":
                self.watch_allowed = True
            elif not enabled and self.status == "stopped":
                self.watch_allowed = False
        return self._result()

    async def _supervise(self):
        while not self.closing:
            retrying = self.watch_allowed and self.status == "reconnecting"
            try:
                await asyncio.wait_for(self.reconnect.wait(), timeout=2 if retrying else 5)
            except asyncio.TimeoutError:
                pass
            self.reconnect.clear()
            async with self.lock:
                if self.closing:
                    continue
                if not await self._refresh_target():
                    continue
                running = self.proc is not None and self.proc.returncode is None
                desired = self._desired_worker()
                try:
                    if running:
                        if self.target == "xbox-elite" and self.worker_mode != "native":
                            await self._stop()
                            self._idle_status()
                        elif self.worker_mode == "native" and desired not in (None, "native"):
                            await self._stop()
                        else:
                            continue
                    if self.target == "xbox-elite" and self.mode != "native":
                        self._suspend_xbox()
                    if not desired:
                        continue
                    # The next relay recovers the previous filters under its exclusive lock.
                    await self._start(cached_only=desired != "native", mode=desired)
                except Exception as e:
                    decky.logger.warning("Reconnexion du relais gyro : %s", e)
                    if self.buttons:
                        self.button_message = "buttonsFailed"
                    if desired != "native":
                        self.status = "reconnecting"
                        self.message = "relayRetry"

    async def _unload(self):
        self.closing = True
        self._terminate_relay()
        fan_watch = getattr(self, "fan_watch", None)
        if fan_watch is not None:
            fan_watch.cancel()
        try:
            if hasattr(self, "fan"):
                await asyncio.to_thread(self.fan.close)
            if fan_watch is not None:
                await fan_watch
        except asyncio.CancelledError:
            pass
        except Exception as error:
            decky.logger.warning("Fan monitor stopped unexpectedly: %s", error)
        rgb_watch = getattr(self, "rgb_watch", None)
        if rgb_watch:
            rgb_watch.cancel()
            try:
                await rgb_watch
            except asyncio.CancelledError:
                pass
        try:
            self.rgb.restore()
        except OSError as error:
            decky.logger.warning("Restauration des anneaux RGB : %s", error)
        try:
            ogui_bridge.schedule_removal(getattr(decky, "DECKY_USER", ""), decky.DECKY_USER_HOME)
        except Exception as error:
            decky.logger.warning("Vérification de la désinstallation OGUI : %s", error)
        if self.watch:
            self.watch.cancel()
            try:
                await self.watch
            except asyncio.CancelledError:
                pass
        async with self.lock:
            try:
                await self._stop()
            except Exception as e:
                decky.logger.error("Restauration gyro : " + str(e))
