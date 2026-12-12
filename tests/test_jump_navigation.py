"""Desktop quick jump should only navigate using the current dialog and query."""

from pathlib import Path

from .test_reader_navigation import run_js


def test_jump_fast_enter_reopen_composition_and_offline_pages():
    script = Path(__file__).parents[1] / "src/papermap/web/static/jump.js"
    run_js(r"""
const assert = require("node:assert/strict");
const timers = new Map(), requests = [], dialogs = [], visited = [];
let timer = 0;
global.setTimeout = fn => { timers.set(++timer, fn); return timer; };
global.clearTimeout = id => timers.delete(id);
function tick() { for (const [id, fn] of timers) { timers.delete(id); fn(); } }
global.window = {};
global.location = { set href(url) { visited.push(url); } };
global.fetch = (url, options) => new Promise((resolve, reject) => {
  const reply = (...titles) => resolve({json: async () => ({
    items: titles.map(label => ({kind:"paper", label, url:"/" + label})),
  })});
  requests.push({url, reply, reject, signal:options?.signal});
});
const nav = (label, href, group = false) => ({
  getAttribute: () => href,
  querySelector: s => s === ".name" && !group ? null : {textContent: group && s === "span" ? "" : label},
});
global.document = {
  body:{appendChild() {}}, addEventListener() {},
  querySelectorAll: () => [nav("设置","/settings"), nav("研究分组","/?c=7",true)],
  createElement() {
    const handlers = {}, list = {querySelector() {}, addEventListener() {}};
    const input = {value:"", focus() {}, addEventListener(k,fn) { handlers[k] = fn; }};
    const type = (value, composing = false) => { input.value = value; handlers.input({isComposing:composing}); };
    const key = (key, extra = {}) => handlers.keydown({key, preventDefault() {}, ...extra});
    dialogs.push({handlers, list, type, key});
    return {remove() {}, querySelector: s => s === "input" ? input : list, addEventListener() {}};
  },
};
require(process.argv[1]);
const open = () => { window.pmJump(); return dialogs.at(-1); };
const settle = () => new Promise(r => setImmediate(r));
(async () => {
  let d = open();
  requests.at(-1).reply("recent"); await settle();
  d.type("wanted"); d.key("Enter");
  assert.deepEqual(visited, []); // do not open "recent" during the debounce
  assert.equal(requests.at(-1).url, "/api/jump?q=wanted");
  d.key("Enter"); tick();
  assert.equal(requests.length, 2);
  requests.at(-1).reply("wanted"); await settle();
  assert.deepEqual(visited, ["/wanted"]);

  d = open();
  d.type("old"); tick();
  const old = requests.at(-1);
  d.key("Enter"); d.type("queued"); d.key("Escape");
  assert.ok(old.signal.aborted);
  d = open(); tick();
  assert.equal(requests.at(-1).url, "/api/jump?q=");
  requests.at(-1).reply("new"); await settle();
  old.reply("old"); await settle(); // even a response racing abort must be ignored
  assert.match(d.list.innerHTML, />new</);
  assert.deepEqual(visited, ["/wanted"]);

  const before = requests.length;
  d.type("she", true); d.key("Enter", {isComposing:true}); d.key("Enter", {keyCode:229}); tick();
  assert.equal(requests.length, before);
  assert.deepEqual(visited, ["/wanted"]);
  d.type("设置"); d.key("Enter"); await settle();
  assert.deepEqual(visited, ["/wanted","/settings"]);

  d = open(); requests.at(-1).reject(Error("offline")); await settle();
  assert.match(d.list.innerHTML, /研究分组/);
  d.type("研究分组"); tick(); requests.at(-1).reject(Error("offline")); await settle();
  d.key("Enter");
  assert.deepEqual(visited, ["/wanted","/settings","/?c=7"]);
})().catch(err => { console.error(err); process.exitCode = 1; });
""", str(script))
