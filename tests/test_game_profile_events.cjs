const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const ts = require("typescript");
const {test} = require("node:test");
const {setImmediate: flush} = require("node:timers/promises");

const source = ts.transpileModule(fs.readFileSync("src/game-profile.tsx", "utf8"), {
  compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020}
}).outputText;

function steam(onCall = () => {}) {
  let removed, token, lifetime, interval, visible, now = 0;
  const calls = [], exports = {}, store = {RunningApps: []};
  vm.runInNewContext(source, {
    exports, console,
    require: name => {
      assert.equal(name, "@decky/api");
      return {
        addEventListener(_, fn) { return removed = fn; },
        removeEventListener(_, fn) { assert.equal(fn, removed); removed = undefined; },
        callable: () => async (app, name, ambiguous, generation) => {
          token = generation;
          calls.push([app, name, ambiguous]);
          return onCall(app, name, ambiguous);
        }
      };
    },
    document: {
      addEventListener: (_, fn) => { visible = fn; },
      removeEventListener: (_, fn) => { assert.equal(fn, visible); visible = undefined; }
    },
    SteamUIStore: store,
    SteamClient: {GameSessions: {RegisterForAppLifetimeNotifications(fn) {
      lifetime = fn;
      return {unregister: () => { lifetime = undefined; }};
    }}},
    performance: {now: () => now},
    setInterval(fn, ms) { interval = {fn, ms}; return interval; },
    clearInterval(id) { assert.equal(id, interval); interval = undefined; },
    setTimeout, clearTimeout
  });
  const stop = exports.watchActiveGame();
  return {
    calls, generation: () => token, removed: (app, id = token) => removed(app, id),
    watching: () => interval !== undefined,
    event(unAppID, bRunning, nInstanceID = 1) { lifetime({unAppID, bRunning, nInstanceID}); },
    async tick(...ids) {
      store.RunningApps = ids.map(appid => ({appid}));
      now += interval.ms;
      interval.fn();
      await flush();
    },
    close() {
      stop();
      assert.equal(removed, undefined);
      assert.deepEqual([lifetime, interval, visible], [undefined, undefined, undefined]);
    }
  };
}

test("whole-app removal clears leftover instances and ignores stale exit after relaunch", async () => {
  const s = steam();
  s.event(42, true);
  s.event(42, true, 2);
  await flush();
  const first = s.generation();
  s.event(42, false);
  s.removed(42);
  await flush();
  await s.tick(42);
  s.event(42, true, 3);
  await flush();
  s.removed(42, first);
  await flush();
  assert.deepEqual(s.calls, [[42, "", false], [null, "", false], [42, "", false]]);
  s.close();
});

test("idle Steam subscription stops the timer and restarts it for the next game", async () => {
  const s = steam();
  await s.tick();
  await s.tick();
  assert.equal(s.watching(), false);
  s.event(42, true);
  assert.equal(s.watching(), true);
  s.event(42, false);
  assert.equal(s.watching(), false);
  s.close();
});

test("rapid switch to a signed shortcut ID discards obsolete queued transitions", async () => {
  const s = steam();
  s.event(42, true);
  await flush();
  s.event(-2, true);
  s.event(42, false);
  await flush();
  await s.tick(42, -2);
  assert.deepEqual(s.calls, [[42, "", false], [4294967294, "", false]]);
  s.close();
});

test("a crash during profile application restores globals after the in-flight call", async () => {
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const s = steam(app => app === 42 ? pending : undefined);
  s.event(42, true);
  await flush();
  s.event(42, false);
  s.event(-2, true);
  await flush();
  s.event(-2, false);
  await flush();
  assert.deepEqual(s.calls, [[42, "", false]]);
  release();
  await flush();
  await s.tick(42, -2); // Steam's list can lag behind both exit events.
  await s.tick();
  assert.deepEqual(s.calls, [[42, "", false], [null, "", false]]);
  assert.equal(s.watching(), false);
  s.close();
});

test("a silent exit during overlap selects the surviving game before restoring globals", async () => {
  const s = steam();
  s.event(-2, true);
  await flush();
  s.event(42, true);
  await flush();
  await s.tick(42);
  await s.tick(42);
  await s.tick(42);
  s.event(42, false);
  await flush();
  assert.deepEqual(s.calls, [[4294967294, "", false], [null, "", true], [42, "", false], [null, "", false]]);
  assert.equal(s.watching(), false);
  s.close();
});

test("a shortcut disappearing without a stop event restores globals exactly once", async () => {
  const s = steam();
  await s.tick(-2);
  await s.tick();
  await s.tick();
  assert.equal(s.calls.length, 1);
  await s.tick();
  assert.equal(s.watching(), false);
  assert.deepEqual(s.calls, [[4294967294, "", false], [null, "", false]]);
  s.close();
});

test("only the last instance closing ends the profile, including during overlap", async () => {
  const s = steam();
  s.event(42, true);
  s.event(42, true, 2);
  await flush();
  s.event(57, true);
  await flush();
  s.event(42, false);
  await flush();
  s.event(42, false, 2);
  await flush();
  s.event(57, false);
  await flush();
  assert.deepEqual(s.calls, [[42, "", false], [null, "", true], [57, "", false], [null, "", false]]);
  s.close();
});
