const assert = require("node:assert/strict");
const fs = require("node:fs");
const ts = require("typescript");
const source = ts.transpileModule(fs.readFileSync("src/update.tsx", "utf8"), {
  compilerOptions: {module:ts.ModuleKind.CommonJS, target:ts.ScriptTarget.ES2020, jsx:ts.JsxEmit.ReactJSX}
}).outputText;
let day = 1, calls = 0, offline = false, status, saved;
const jsx = (_, props) => props;
const mocks = {
  "../package.json": require("../package.json"),
  "@decky/api": {callable: () => async () => {
    calls++;
    if (offline) throw Error("offline");
    return {status:"current"};
  }, toaster:{toast(){}}},
  "@decky/ui": {},
  "react/jsx-runtime": {jsx, jsxs:jsx},
  react: {useEffect: fn => fn(), useState: initial => [initial, next => {
    if (typeof next === "string") status = next;
  }]},
};
function load() {
  const plugin = {};
  new Function("exports", "require", "Date", "localStorage", source)(
    plugin, key => mocks[key], class {toDateString() {return String(day);}},
    {getItem: () => saved, setItem: (_, value) => saved = value});
  return (visible = true) => plugin.UpdateButton({visible, t:key => key});
}
const flush = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  let open = load();
  open(false);
  assert.equal(calls, 0);
  open();
  open();
  await flush();
  assert.equal(status, "updateCurrent");
  open = load();
  open();
  assert.equal(calls, 1);
  day++;
  offline = true;
  open();
  await flush();
  assert.equal(status, "updateRetry");
  offline = false;
  const button = open();
  assert.equal(calls, 2);
  button.onClick();
  await flush();
  assert.equal(calls, 3);
  assert.equal(status, "updateCurrent");
  console.log("Daily update checks OK");
})();
