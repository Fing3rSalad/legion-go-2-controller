const assert = require("node:assert/strict");
const fs = require("node:fs");
const ts = require("typescript");
const {setTimeout: wait} = require("node:timers/promises");

const ring = {name: "#LED_JoystickRing", id: 1, enabled: true, supports_brightness: true, brightness: .65};
const calls = [], writes = [], hooks = {};
let reads = 0;
const register = key => fn => {
  hooks[key] = fn;
  return {unregister: () => delete hooks[key]};
};
const ok = {BSuccess: () => true};
const manager = {
  RegisterForNotifyStateChanged: register("changed"),
  GetState: async () => {
    reads++;
    const state = {is_service_available:true, devices:[{...ring}]};
    return {...ok, Body: () => ({toObject: () => ({state})})};
  },
  SetBrightness: async ({brightness}) => {
    writes.push(brightness);
    ring.brightness = brightness;
    hooks.changed();
    return ok;
  },
  SetEnabled() {}, SetColor() {}, SetEffect() {},
};
for (const name of ["GetState", "SetBrightness", "SetColor"]) {
  manager[name+"Handler"] = {name:"LEDManager."+name+"#1"};
}
global.SteamClient = {System: {RegisterForOnSuspendRequest: register("sleep"),
  RegisterForOnResumeFromSuspend: register("wake")}};
global.window = global.document = new EventTarget();
const mocks = {
  "@decky/api": {
    callable: name => async (...args) => { calls.push([name,...args]); },
    addEventListener: (key, fn) => hooks[key] = fn,
    removeEventListener: key => delete hooks[key],
  },
  "@decky/ui": {findModuleExport: match => match(manager) ? manager : undefined},
  react: {}, "react/jsx-runtime": {},
};
function load(file) {
  const {outputText} = ts.transpileModule(fs.readFileSync(file, "utf8"), {
    fileName: file,
    compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX},
  });
  const result = {};
  new Function("require","exports",outputText)(key => mocks[key],result);
  return result;
}
mocks["./steam-rgb"] = load("src/steam-rgb.ts");
const {watchSteamRgb} = load("src/rgb.tsx");
(async () => {
  const stop = watchSteamRgb();
  await wait(10);
  assert.deepEqual(calls.pop(), ["track_steam_rgb_brightness",true,65,false]);
  ring.brightness = .42;
  hooks.changed(); hooks.changed();
  await wait(120);
  assert.equal(reads, 2);
  assert.deepEqual(calls.pop(), ["track_steam_rgb_brightness",true,42,false]);
  hooks.sleep();
  ring.brightness = 0;
  hooks.changed();
  await wait(100);
  assert.equal(reads, 2);
  hooks.wake();
  assert.deepEqual(calls.pop(), ["rgb_resume"]);
  hooks.rgb_resume(42);
  await wait(120);
  assert.deepEqual(writes, [.42]);
  assert.deepEqual(calls.pop(), ["track_steam_rgb_brightness",true,42,false]);
  ring.brightness = .8;
  hooks.rgb_resume(42);
  await wait(10);
  assert.deepEqual(writes, [.42]);
  ring.enabled = false;
  ring.brightness = 0;
  hooks.rgb_resume(42);
  await wait(10);
  assert.deepEqual(writes, [.42]);
  ring.enabled = true;
  hooks.changed();
  await wait(120);
  assert.deepEqual(calls.pop(), ["track_steam_rgb_brightness",true,0,false]);
  ring.brightness = .46;
  hooks.rgb_resume(46, false);
  await wait(10);
  assert.deepEqual(writes, [.42]);
  hooks.rgb_resume(46, true);
  await wait(120);
  assert.deepEqual(writes, [.42, .46]);
  ring.brightness = .8;
  hooks.rgb_resume(46, true);
  await wait(10);
  assert.deepEqual(writes, [.42, .46]);
  const idle = reads;
  await wait(2100);
  assert.equal(reads, idle);
  hooks.changed();
  stop();
  await wait(110);
  assert.equal(reads, idle);
  assert.deepEqual(hooks, {});
  // Recent Steam builds keep the manager in module scope only.
  mocks["@decky/ui"].findModuleExport = () => undefined;
  global.DFL = {findModuleScopeByVar(fn) {
    assert.equal(fn({GetStateHandler: manager.GetStateHandler}), false);
    assert.equal(fn(manager), true);
    return {unrelated: true};
  }};
  const steam = load("src/steam-rgb.ts");
  const target = await steam.findSteamRings();
  assert.equal(target.manager, manager);
  manager.SetEnabled = async ({enabled}) => { ring.enabled = enabled; return ok; };
  ring.enabled = false;
  ring.brightness = 0;
  const off = await steam.findSteamRings();
  await steam.applySteamRgb(off, {enabled:true});
  assert.equal(ring.enabled, true);
  assert.equal(ring.brightness, 0);
  assert.deepEqual(writes, [.42, .46]);
  const state = manager.GetState;
  let attempts = 0;
  manager.GetState = async () => ++attempts === 1 ? {BSuccess: () => false} : state();
  assert.equal((await steam.findSteamRings()).manager, manager);
  assert.equal(attempts, 2);
  const edits = [];
  manager.SetEffect = async ({effect}) => {
    edits.push(effect);
    ring.effect = effect;
    return ok;
  };
  manager.SetSpeed = async ({speed}) => { edits.push(speed); return ok; };
  manager.SetColor = async ({color}) => { edits.push(color); return ok; };
  let samples = 0;
  manager.GetState = async () => {
    if (++samples === 2) Object.assign(ring, {supports_speed:true, supports_color:true, color:[{}]});
    return state();
  };
  await steam.applySteamRgb(target, {effect:"breathe", hue:120, speed:72});
  assert.deepEqual(edits, ["breathe", {r:0,g:1,b:0}, .72]);
  assert.equal(samples, 2);
  manager.GetState = async () => ({BSuccess: () => false});
  await assert.rejects(steam.findSteamRings(), /temporarily unavailable/);
  console.log("Steam LED event tests passed");
})().catch(error => {console.error(error); process.exitCode = 1;});
