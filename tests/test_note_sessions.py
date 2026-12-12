"""Desktop note sessions must not drop edits or write a card after it was removed."""
from pathlib import Path

from .test_reader_navigation import run_js


NOTES = Path(__file__).parents[1] / "src/papermap/web/static/notestream.js"


def run_stream(check):
    # Exercise the real event handlers with the plain-text editor fallback. Resolve each
    # POST explicitly so a slow server and a second user action are deterministic.
    run_js(r"""
const assert = require('node:assert/strict');
const tick = () => new Promise(resolve => setImmediate(resolve));
class Element {
  dataset = {};
  classList = { add() {}, remove() {} };
  events = {};
  children = {};
  isConnected = true;
  querySelector(sel) { return this.children[sel] ||= new Element(); }
  addEventListener(name, fn) { this.events[name] = fn; }
  appendChild(el) { this.editor = el; }
  after(el) { this.editor = el; }
  focus() {}
  remove() { this.isConnected = false; }
  insertAdjacentHTML(where, html) { this.html = (this.html || []).concat(html); }
  type(value) { this.value = value; this.events.input(); }
}
global.window = new Element();
global.document = Object.assign(new Element(), {
  body: new Element(), getElementById: () => null, querySelector: () => null, createElement: () => new Element()
});
global.t = msg => msg;
global.crypto ||= require('node:crypto').webcrypto;
global.Blob ||= require('node:buffer').Blob;
window.pmDialog = () => true;
const posts = [];
global.fetch = (url, opts) => new Promise(resolve => {
  const {id, body, finish} = JSON.parse(opts.body);
  posts.push({url, id, body, finish, keepalive: opts.keepalive, done(ok = true) {
    resolve({ok: true, json: () => ({ok, card: body ? {id, body, html: body} : null})});
  }});
});
require(process.argv[1]);
const root = new Element();
root.dataset = {save:'save', delete:'delete'};
const stream = window.pmNoteStream(root);
const area = root.querySelector('[data-compose]').querySelector('[data-compose-editor]');
const list = root.querySelector('[data-note-list]'), art = new Element();
art.dataset.card = 'abc';
const body = art.querySelector('[data-note-body]');
const click = action => list.events.click({target:{closest: sel =>
  sel === '.note-card' ? art : (sel === '[data-note-' + action + ']')}});
const guard = setTimeout(() => { throw Error('A note request never completed'); }, 3000);
(async () => {
""" + check + """
})().finally(() => clearTimeout(guard)).catch(e => { console.error(e); process.exitCode = 1; });
""", str(NOTES))


def test_finish_during_autosave_and_edit_during_finish():
    run_stream(r"""
await stream.begin();
area.editor.type('draft');
stream.flush();
const done = stream.finish();
stream.finish();
assert.equal(posts.length, 1);
posts[0].done();
await tick();
assert.equal(posts.length, 2);
assert.equal(posts[1].finish, true);
area.editor.type('latest');
posts[1].done();
await tick();
assert.equal(posts.length, 3);
assert.equal(posts[2].body, 'latest');
assert.equal(new Set(posts.map(p => p.id)).size, 1);
posts[2].done();
await done;
assert.equal(list.html.length, 1);
assert.match(list.html[0], /latest/);
assert.equal(area.editor.isConnected, false);
""")


def test_failed_navigation_preserves_editor_and_retries_same_id():
    run_stream(r"""
await stream.begin();
area.editor.type('字'.repeat(24000));
const first = stream.leave();
assert.equal(posts[0].keepalive, false);  // keepalive is limited by UTF-8 bytes
posts[0].done(false);
assert.equal(await first, false);
assert.equal(area.editor.isConnected, true);
const retry = stream.leave();
area.editor.type('edit while navigating');
posts[1].done();
await tick();
assert.equal(posts[2].body, 'edit while navigating');
assert.equal(new Set(posts.map(p => p.id)).size, 1);
posts[2].done();
assert.equal(await retry, true);
stream.dispose();
assert.equal(area.editor.isConnected, false);
""")


def test_edit_failure_and_delete_wait_for_pending_writes():
    run_stream(r"""
await click('edit');
await tick();
body.editor.editor.type('unsaved change');
const first = stream.leave();
posts[0].done(false);
assert.equal(await first, false);
assert.equal(body.editor.editor.isConnected, true);
assert.equal(body.editor.editor.value, 'unsaved change');
stream.flush();
const deleted = click('delete');
await tick();
assert.equal(posts.length, 2);
posts[1].done();
await tick();
assert.deepEqual(posts.map(p => p.url), ['save', 'save', 'delete']);
posts[2].done();
await deleted;
assert.equal(art.isConnected, false);
assert.equal(await stream.leave(), true);
""")


def test_late_editor_load_cannot_mount_after_dispose():
    run_stream(r"""
let resolve;
window.pmLoadEditor = () => new Promise(done => { resolve = done; });
const started = stream.begin();
assert.equal(await stream.leave(), true);
stream.dispose();
resolve();
await started;
assert.equal(area.editor, undefined);
assert.equal(posts.length, 0);
""")


def test_emptying_published_card_only_moves_to_trash_on_completion():
    run_stream(r"""
await click('edit');
await tick();
body.editor.editor.type('');
stream.flush();
assert.equal(posts.length, 0);
assert.equal(stream.pending, true);
const done = stream.leave();
assert.equal(posts[0].url, 'delete');
assert.equal(posts[0].id, 'abc');
posts[0].done();
assert.equal(await done, true);
assert.equal(stream.pending, false);
assert.equal(art.isConnected, false);
""")
