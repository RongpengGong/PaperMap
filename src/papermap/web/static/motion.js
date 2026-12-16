// Motion helpers and "soft refresh": after an action, update only the parts of the page that changed
// instead of reloading it, so the reading position, open forms and typed text stay where they were.
//
// Pages mark the blocks that can change with data-soft="<stable key>" (a card, a list item, a section,
// a heading with a count). After an action, pmSoftReload() fetches the same page again and walks both
// trees: blocks that are gone collapse away, new ones fade in, changed ones are swapped in place and
// flash briefly. Anything outside marked blocks must be unchanged; if it is not (the page's frame
// changed), the page reloads the ordinary way and comes back at the same scroll position.
// Elements that are swapped lose listeners bound directly to them, so page scripts use delegated
// listeners, or initialise new nodes on the "pm:patched" event.
(() => {
  const DUR = 260;
  const still = () => window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  function leave(el) {
    return new Promise(done => {
      if (!el || !el.isConnected) return done();
      if (still()) { el.remove(); return done(); }
      el.style.height = el.getBoundingClientRect().height + "px";
      el.style.overflow = "hidden";
      el.classList.add("pm-leave");
      void el.offsetHeight;
      el.style.height = "0px";
      setTimeout(() => { el.remove(); done(); }, DUR + 40);
    });
  }
  function enter(el) {
    if (!el || still()) return;
    el.classList.remove("pm-enter"); void el.offsetWidth; el.classList.add("pm-enter");
    setTimeout(() => el.classList.remove("pm-enter"), DUR + 120);
  }
  function flash(el) {
    if (!el || still()) return;
    el.classList.remove("pm-flash"); void el.offsetWidth; el.classList.add("pm-flash");
    setTimeout(() => el.classList.remove("pm-flash"), 1300);
  }

  // ---------------------------------------------------------------- soft refresh
  const keyOf = el => el.getAttribute("data-soft");
  // marked blocks whose nearest marked ancestor is ``root``
  function kids(root) {
    const out = [];
    for (const el of root.querySelectorAll("[data-soft]")) {
      let p = el.parentElement;
      while (p && p !== root && !p.hasAttribute("data-soft")) p = p.parentElement;
      if (p === root) out.push(el);
    }
    return out;
  }
  // the element's own markup and attributes with its marked blocks taken out
  function frame(el) {
    const c = el.cloneNode(true);
    for (const k of kids(c)) k.remove();
    return c.innerHTML.replace(/>\s+</g, "><").replace(/\s+/g, " ").trim()
      + "|" + [...el.attributes].map(a => a.name + "=" + a.value).sort().join(" ");
  }
  const same = (a, b) => a.outerHTML.replace(/\s+/g, " ") === b.outerHTML.replace(/\s+/g, " ");
  const byKey = list => { const m = new Map(); for (const k of list) { if (m.has(keyOf(k))) return null; m.set(keyOf(k), k); } return m; };

  // typed-in values inside ``el`` that differ from the page as served, by control name
  function dirty(el) {
    const out = {};
    for (const c of el.querySelectorAll("input[name], textarea[name], select[name]")) {
      if (c.type === "hidden") continue;
      const changed = c.type === "checkbox" || c.type === "radio" ? c.checked !== c.defaultChecked
        : c.tagName === "SELECT" ? [...c.options].some(o => o.selected !== o.defaultSelected) : c.value !== c.defaultValue;
      if (changed) out[c.name + "|" + (c.type === "radio" ? c.value : "")] = c.type === "checkbox" || c.type === "radio" ? c.checked : c.value;
    }
    return out;
  }
  function restore(el, vals) {
    for (const c of el.querySelectorAll("input[name], textarea[name], select[name]")) {
      const k = c.name + "|" + (c.type === "radio" ? c.value : "");
      if (!(k in vals)) continue;
      if (c.type === "checkbox" || c.type === "radio") c.checked = vals[k]; else c.value = vals[k];
    }
  }

  class Fallback extends Error {}

  // Plan the changes. ``was``: the block as last served; ``now``: as served now; ``live``: the block on
  // screen (scripts may have changed it, so it is never compared, only acted on).
  function plan(was, now, live, ops, isRoot) {
    if (!isRoot && same(was, now)) return;
    const wasKids = kids(was), nowKids = kids(now), liveKids = kids(live);
    const wasBy = byKey(wasKids), nowBy = byKey(nowKids), liveBy = byKey(liveKids);
    if (frame(was) !== frame(now) || !wasBy || !nowBy || !liveBy) {
      if (isRoot) throw new Fallback("frame");
      ops.replace.push([live, now]);
      return;
    }
    for (const k of wasKids) if (!nowBy.has(keyOf(k)) && liveBy.has(keyOf(k))) ops.leave.push(liveBy.get(keyOf(k)));
    nowKids.forEach((n, i) => {
      const w = wasBy.get(keyOf(n)), l = liveBy.get(keyOf(n));
      if (w && l) { plan(w, n, l, ops, false); return; }
      if (w && !l) return;  // a script on the page already took it away
      // a new block: place it next to a neighbour that is on screen
      for (let j = i - 1; j >= 0; j--) {
        const prev = liveBy.get(keyOf(nowKids[j]));
        if (prev && nowKids[j].parentElement === n.parentElement) { ops.insert.push({ node: n, after: prev }); return; }
      }
      for (let j = i + 1; j < nowKids.length; j++) {
        const next = liveBy.get(keyOf(nowKids[j]));
        if (next && nowKids[j].parentElement === n.parentElement) { ops.insert.push({ node: n, before: next }); return; }
      }
      if (isRoot) throw new Fallback("cannot place " + keyOf(n));
      ops.replace.push([live, now]);
    });
  }

  // the sidebar's counters (to review, new papers) follow the page
  function syncSidebar(doc) {
    for (const a of document.querySelectorAll("aside a[href='/review'], aside a[href='/tracking'], aside a[href^='/tracking?lens=']")) {
      const n = doc.querySelector(`aside a[href='${a.pathname}']`);
      if (n && n.innerHTML !== a.innerHTML) a.innerHTML = n.innerHTML;
    }
  }

  const SCROLL_KEY = "pm_soft_scroll";
  function hardReload() {
    const main = document.getElementById("main_content");
    try {
      sessionStorage.setItem(SCROLL_KEY, JSON.stringify({ path: location.pathname + location.search,
        main: main ? main.scrollTop : 0, win: window.scrollY }));
    } catch (e) { /* private mode */ }
    location.reload();
  }
  // coming back from hardReload(): restore where the reader was
  document.addEventListener("DOMContentLoaded", () => {
    let s = null;
    try { s = JSON.parse(sessionStorage.getItem(SCROLL_KEY) || "null"); sessionStorage.removeItem(SCROLL_KEY); } catch (e) { /* */ }
    if (!s || s.path !== location.pathname + location.search) return;
    const main = document.getElementById("main_content");
    requestAnimationFrame(() => { if (main) main.scrollTop = s.main; window.scrollTo(0, s.win); });
  });

  // the page as served, taken before later scripts change it (motion.js loads ahead of them)
  function snapshot() {
    const main = document.getElementById("main_content");
    return main?.querySelector("[data-soft], [data-soft-form]") ? main.cloneNode(true) : null;
  }
  let served = snapshot();
  if (!document.getElementById("main_content")) {
    document.addEventListener("DOMContentLoaded", () => { served = snapshot(); });
  }

  let busy = Promise.resolve();
  // ``html``: the page as the server now renders it (e.g. the answer to a form post); fetched if absent
  function softReload(opts = {}) {
    busy = busy.then(() => run(opts)).catch(() => hardReload());
    return busy;
  }
  async function run({ html } = {}) {
    const main = document.getElementById("main_content");
    if (!main) return hardReload();
    if (html == null) {
      const r = await fetch(location.href, { cache: "no-store", headers: { "X-PM-Soft": "1" } });
      if (!r.ok) return hardReload();
      html = await r.text();
    }
    const doc = new DOMParser().parseFromString(html, "text/html");
    const fresh = doc.getElementById("main_content");
    if (!fresh) return hardReload();
    const ops = { leave: [], replace: [], insert: [] };
    if (!served) return hardReload();
    try { plan(served, fresh, main, ops, true); } catch (e) { if (e instanceof Fallback) return hardReload(); throw e; }
    await Promise.all(ops.leave.map(leave));
    for (const [o, n] of ops.replace) {
      if (!o.isConnected) continue;
      const vals = dirty(o), focus = o.contains(document.activeElement) && document.activeElement.name;
      const node = document.importNode(n, true);
      o.replaceWith(node);
      restore(node, vals);
      if (focus) node.querySelector(`[name="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true });
      // a heading or counter changing is not news; a card changing is
      if (!/^H[1-6]$|^NAV$/.test(node.tagName) && !node.hasAttribute("data-soft-quiet")) flash(node);
    }
    for (const op of ops.insert) {
      const node = document.importNode(op.node, true);
      if (op.after && op.after.isConnected) op.after.after(node);
      else if (op.before && op.before.isConnected) op.before.before(node);
      else continue;
      enter(node);
    }
    served = fresh.cloneNode(true);
    syncSidebar(doc);
    document.dispatchEvent(new CustomEvent("pm:patched", { detail: { root: main } }));
  }

  // forms marked data-soft-form post in the background; the answer page is patched in, or followed
  // when it is another page (e.g. "merge into field" goes to that field)
  document.addEventListener("submit", async e => {
    const form = e.target.closest && e.target.closest("form[data-soft-form]");
    if (!form || e.defaultPrevented) return;
    e.preventDefault();
    const data = new FormData(form, e.submitter || undefined);
    const buttons = [...form.querySelectorAll("button")];
    buttons.forEach(b => { b.disabled = true; });
    let r;
    try { r = await fetch(form.getAttribute("action") || location.href, { method: "POST", body: data }); }
    catch (err) { buttons.forEach(b => { b.disabled = false; }); (window.pmToast || alert)(t("网络错误")); return; }
    const to = new URL(r.url, location.href);
    if (to.pathname !== location.pathname) { location.assign(to.href); return; }
    if (to.search !== location.search) history.replaceState(null, "", to.pathname + location.search + location.hash);
    await softReload({ html: await r.text() });
    buttons.forEach(b => { if (b.isConnected) b.disabled = false; });
  });

  window.pmMotion = { leave, enter, flash };
  window.pmSoftReload = softReload;
  window.pmHardReload = hardReload;
})();

// A box whose newest text stays in view while it grows, until the reader scrolls up: from then on nothing
// moves it. Scrolling back down to the end (or pressing the "latest" button) picks the following up again.
window.pmFollow = (box, pill) => {
  let on = true, held = false, last = box.scrollTop;
  const gap = () => box.scrollHeight - box.scrollTop - box.clientHeight;
  const mark = () => { if (pill) pill.hidden = on || gap() < 80; };
  const set = v => { on = v; mark(); };
  box.addEventListener("wheel", e => { if (e.deltaY < 0 && box.scrollTop > 0) set(false); }, { passive: true });
  box.addEventListener("scroll", () => {
    const top = box.scrollTop;
    // the direction decides, not the distance: the first pixel upwards already lets go
    if (top < last - 0.5) { if (gap() > 1) on = false; }
    else if (top > last && gap() <= 8) on = true;
    last = top; mark();
  }, { passive: true });
  // never move the text under a pressed mouse or finger (selecting, dragging the scrollbar)
  box.addEventListener("pointerdown", () => { held = true; }, { passive: true });
  for (const end of ["pointerup", "pointercancel"]) window.addEventListener(end, () => { held = false; }, { passive: true });
  const bottom = () => { on = true; box.scrollTop = box.scrollHeight; last = box.scrollTop; mark(); };
  pill?.addEventListener("click", bottom);
  return { bottom, grew: () => { if (on && !held) bottom(); else mark(); }, get on() { return on; } };
};
// Show newer HTML in el, touching only the blocks that changed: what was already written keeps its
// nodes, so a text selection and the scroll position survive while an answer is still being written.
window.pmPatchHtml = (el, html) => {
  const tpl = document.createElement("template"); tpl.innerHTML = html;
  const next = [...tpl.content.childNodes], now = [...el.childNodes];
  let i = 0;
  while (i < next.length && i < now.length && now[i].isEqualNode(next[i])) i += 1;
  now.slice(i).forEach(n => n.remove());
  el.append(...next.slice(i));
};
