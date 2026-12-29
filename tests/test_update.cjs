const assert = require("node:assert/strict");
const fs = require("node:fs");
const ts = require("typescript");
const source = ts.transpileModule(fs.readFileSync("src/update.tsx", "utf8"), {
  compilerOptions: {module:ts.ModuleKind.CommonJS, target:ts.ScriptTarget.ES2020, jsx:ts.JsxEmit.ReactJSX}
}).outputText;
let day = 1, calls = 0, offline = false, status, saved;
let modal, response = {status:"current"};
const tokens = [];
const jsx = (component, props) => typeof component === "function" ? component(props) : props;
const mocks = {
  "../package.json": require("../package.json"),
  "@decky/api": {callable: () => async token => {
    tokens.push(token);
    calls++;
    if (offline) throw Error("offline");
    return response;
  }, toaster:{toast(){}}},
  "@decky/ui": {showModal: dialog => {modal = dialog;}},
  "react/jsx-runtime": {jsx, jsxs:jsx},
  react: {useRef: current => ({current}), useEffect: fn => fn(), useState: initial => [initial, next => {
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
  assert.equal(modal, undefined);
  response = {status:"available", version:"1.4.0", path:"test.zip", token:"verified",
    notes:"## Changes\r\n- **Overlay**\n[Guide](https://example.org)"};
  day++;
  open();
  await flush();
  assert.equal(modal, undefined);
  open().onClick();
  await flush();
  assert.equal(modal.strTitle, "updateNotes · 1.4.0");
  const notes = () => modal.strDescription.children[0].children[0].children;
  assert.equal(notes(), "Changes\n• Overlay\nGuide");
  assert.equal(modal.strOKButtonText, "updateDownload");
  assert.ok(tokens.every(token => token === ""));
  response = {...response, status:"saved"};
  modal.onOK();
  await flush();
  assert.equal(tokens.at(-1), "verified");
  for (const state of ["saved", "conflict"]) {
    response = {...response, status:state, notes:""};
    open().onClick();
    await flush();
    assert.equal(notes(), "updateNoNotes");
    assert.equal(modal.onOK, undefined);
    assert.equal(modal.strOKButtonText, "updateClose");
  }
  console.log("Daily checks, release notes and download confirmation OK");
})();
