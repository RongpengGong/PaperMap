"""Reading positions on long documents and when leaving before the next animation frame."""

from pathlib import Path

from .test_reader_navigation import run_js


def test_variable_height_pages_and_queued_scroll_on_hide():
    script = Path(__file__).parents[1] / "src/papermap/web/static/reader-position.js"
    run_js(r"""
const assert = require("node:assert/strict"), vm = require("node:vm");
const on = {}, window = {}, document = {}, view = {scrollTop:0, clientHeight:400}, requests = [];
window.self = window;
window.top = {};
for (const el of [window, document, view]) el.addEventListener = (name, fn) => on[name] = fn;
vm.runInNewContext(require("node:fs").readFileSync(process.argv[1], "utf8"), {
  window, document, setTimeout: () => 1, clearTimeout() {}, performance,
  fetch: async (url, opts) => { requests.push(JSON.parse(opts.body)); return {ok:true}; }
});
let top = 12, accesses = 0;
const pages = Array.from({length:2000}, (_, i) => {
  const offset = top, height = i % 2 ? 750 : 400;
  top += height + 22;
  return {get offsetTop() { accesses++; return offset; }, offsetHeight:height};
});
const progress = window.pmReadingProgress({dataset:{paper:43}}, view, pages, "test");
progress.start();
on.wheel({isTrusted:true});
view.scrollTop = pages[1900].offsetTop - 12;
accesses = 0;
assert.equal(progress.position(112).offset, .25);
assert.ok(accesses < 20, "A single position lookup walked the document");
assert.equal(progress.position(412).page, 1900);
assert.equal(progress.position(413).page, 1901);
assert.equal(progress.position(413).offset, 0);
view.scrollTop += 100;
on.scroll();
document.hidden = true;
on.visibilitychange();
assert.equal(requests.length, 1);
assert.equal(requests[0].page, 1900);
assert.equal(requests[0].offset, .25);
""", str(script))
