// Notes as a stream of small cards: a paper's "My notes", the jots page (随笔) and the jot drawer.
// One card is written at a time. "结束这条" closes it; whatever is written next starts a new card.
// The editor is only created when writing starts, and Markdown is serialised when saving, not on
// every keystroke, so typing stays smooth in long notes.
(function () {
  const csrf = document.body.dataset.csrf;
  const say = m => window.pmToast && window.pmToast(m);
  const tidy = md => (window.pmTidyMarkdown ? window.pmTidyMarkdown(md) : md.trim());
  const loadEditor = () => (window.pmLoadEditor ? window.pmLoadEditor() : Promise.reject());
  const post = (url, body) => {
    const data = JSON.stringify({ csrf, ...body });
    // keepalive lets the last save finish when the window or the page goes away (small notes only)
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: data, keepalive: data.length < 60000 })
      .then(r => r.json()).catch(() => ({ ok: false }));
  };
  const uploader = prefix => async file => {
    const r = await fetch("/api/kb/attachments", { method: "POST", body: file,
      headers: { "Content-Type": "application/octet-stream", "X-CSRF": csrf, "X-Filename": encodeURIComponent(file.name || "image") } })
      .then(x => x.json()).catch(() => ({ ok: false }));
    if (!r.ok) { say(r.message || t("图片上传失败")); return null; }
    return { src: prefix + r.name, alt: r.alt };
  };
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // "[[" suggestions for papers and fields inside the editor
  function linkSuggest(editor) {
    const pop = document.createElement("div"); pop.className = "link-pop"; pop.hidden = true; document.body.appendChild(pop);
    let items = [], sel = 0, range = null, seq = 0, timer = 0;
    const close = () => { pop.hidden = true; range = null; };
    const render = () => {
      pop.innerHTML = items.map((it, i) => `<div class="lp-item ${i === sel ? "on" : ""}" data-i="${i}">${esc(it.label)}</div>`).join("")
        || `<div class="lp-empty">${t("没有匹配的论文或学科")}</div>`;
    };
    const pick = i => {
      const it = items[i]; if (!it || !range) return;
      editor.chain().focus().deleteRange(range).insertContent(it.insert).run();
      close();
    };
    const lookup = async () => {
      const { from } = editor.state.selection;
      const before = editor.state.doc.textBetween(Math.max(0, from - 80), from, "\n", "\n");
      const at = before.lastIndexOf("[[");
      if (at === -1 || before.slice(at).includes("]]") || before.slice(at).includes("\n")) { close(); return; }
      const q = before.slice(at + 2);
      range = { from: from - q.length - 2, to: from };
      const mine = ++seq;
      const res = await fetch("/api/link-suggest?q=" + encodeURIComponent(q)).then(r => r.json()).catch(() => []);
      if (mine !== seq || !range) return;
      items = res; sel = 0; render();
      const c = editor.view.coordsAtPos(from);
      pop.style.left = Math.max(8, Math.min(innerWidth - 540, c.left)) + "px"; pop.style.top = Math.min(innerHeight - 260, c.bottom + 6) + "px";
      pop.style.width = Math.min(520, innerWidth - 16) + "px"; pop.hidden = false;
    };
    // only look when "[[" is near the cursor; never block typing on it
    editor.on("update", () => {
      if (pop.hidden && !editor.state.doc.textBetween(Math.max(0, editor.state.selection.from - 80), editor.state.selection.from, "\n", "\n").includes("[[")) return;
      clearTimeout(timer); timer = setTimeout(lookup, 120);
    });
    editor.view.dom.addEventListener("keydown", e => {
      if (pop.hidden) return;
      if (e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); sel = Math.min(items.length - 1, sel + 1); render(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); sel = Math.max(0, sel - 1); render(); }
      else if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); pick(sel); }
      else if (e.key === "Escape") { e.stopPropagation(); close(); }
    }, true);
    pop.addEventListener("mousedown", e => { const d = e.target.closest(".lp-item"); if (d) { e.preventDefault(); pick(+d.dataset.i); } });
    editor.on("blur", () => setTimeout(close, 150));
    editor.on("destroy", () => pop.remove());
  }

  // A writing session on one card (new or existing). Saves while typing, finishes on request.
  function session(host, { id, text, placeholder, prefix, save, onSaved, onStatus, onFinishKey }) {
    let editor = null, fallback = null, dirty = false, timer = 0, saving = null, cardId = id || "", last = text || "";
    let inserted = "";  // a link put in for the user: on its own it is not worth a card
    const current = () => editor ? tidy(editor.getMarkdown()) : (fallback ? fallback.value.trim() : last);
    const touched = () => { dirty = true; onStatus(t("编辑中…")); clearTimeout(timer); timer = setTimeout(flush, 900); };
    async function flush(finish = false) {
      clearTimeout(timer); timer = 0;
      if (saving) await saving;
      const body = current();
      if (!dirty && !finish) return;
      if (!cardId && (!body || body === inserted)) { dirty = false; return null; }
      dirty = false;
      saving = (async () => {
        const r = await save({ id: cardId || undefined, body, finish });
        if (!r.ok) { dirty = true; onStatus(t("保存失败")); return null; }
        last = body;
        if (r.card || r.jot) cardId = (r.card || r.jot).id;
        onStatus(t("已保存 ") + new Date().toLocaleTimeString());
        onSaved && onSaved(r.card || r.jot || null, finish);
        return r.card || r.jot || null;
      })();
      const out = await saving; saving = null; return out;
    }
    const keys = e => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") { e.preventDefault(); flush(); }
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); onFinishKey && onFinishKey(); }
    };
    const ready = loadEditor().then(() => {
      editor = window.PMEditor.create(host, text || "", placeholder, touched, () => flush(), uploader(prefix));
      linkSuggest(editor);
      editor.view.dom.addEventListener("keydown", keys);
      editor.commands.focus("end");
    }).catch(() => {  // no editor bundle: a plain Markdown box still works
      fallback = document.createElement("textarea"); fallback.className = "notes note-fallback"; fallback.value = text || "";
      fallback.placeholder = placeholder; host.appendChild(fallback);
      fallback.addEventListener("input", touched); fallback.addEventListener("blur", () => flush());
      fallback.addEventListener("keydown", keys); fallback.focus();
    });
    return {
      ready,
      get id() { return cardId; },
      flush,
      insert(textToAdd) { if (!cardId && !current()) inserted = tidy(textToAdd); ready.then(() => { if (editor) editor.chain().focus().insertContent(textToAdd + " ").run(); else if (fallback) { fallback.value += textToAdd + " "; touched(); } }); },
      empty: () => !current() || (!cardId && current() === inserted),
      text: () => current(),
      destroy() { clearTimeout(timer); if (editor) editor.destroy(); if (fallback) fallback.remove(); editor = fallback = null; },
    };
  }

  // root: [data-note-stream] with data-save, data-delete, data-prefix; children [data-compose], [data-note-list]
  window.pmNoteStream = function (root, opts = {}) {
    if (!root || root._pmStream) return root && root._pmStream;
    const saveUrl = root.dataset.save, deleteUrl = root.dataset.delete, prefix = root.dataset.prefix || "../attachments/";
    const compose = root.querySelector("[data-compose]"), list = root.querySelector("[data-note-list]");
    const status = root.querySelector("[data-note-status]");
    const setStatus = m => { if (status) status.textContent = m; };
    const save = body => post(saveUrl, body);
    let writing = null, editing = null;

    const cardHtml = c => `<article class="note-card" data-card="${esc(c.id)}" id="${opts.anchor ? opts.anchor + esc(c.id) : ""}">
      <header class="note-card-head"><time>${esc(c.when || "")}</time>${opts.cardExtra ? opts.cardExtra(c) : ""}<span class="grow"></span>
        <button type="button" class="note-act" data-note-edit title="${t("编辑这张笔记卡片")}">${t("编辑")}</button>
        <button type="button" class="note-act danger" data-note-delete title="${t("删除这张笔记卡片")}">×</button></header>
      <div class="md note-card-body" data-note-body>${c.html || ""}</div>
      <textarea hidden data-note-src>${esc(c.body || "")}</textarea></article>`;
    const refreshEmpty = () => { const e = root.querySelector("[data-note-empty]"); if (e) e.hidden = !!list.querySelector(".note-card"); };

    // --- the composer: the card being written now
    const start = compose.querySelector("[data-compose-start]"), area = compose.querySelector("[data-compose-editor]");
    const finishBtn = compose.querySelector("[data-compose-finish]"), draftSrc = compose.querySelector("[data-compose-src]");
    const preview = compose.querySelector("[data-compose-preview]");
    function begin(prefill) {
      if (editing) stopEditing();
      if (writing) { if (prefill) writing.insert(prefill); return writing.ready; }
      compose.classList.add("writing"); start.hidden = true; if (preview) preview.hidden = true; finishBtn.hidden = false;
      writing = session(area, { id: compose.dataset.id || "", text: draftSrc ? draftSrc.value : "",
        placeholder: opts.placeholder || t("写下这一条… 直接粘贴图片；输入 [[ 链接论文或学科；⌘↩ 结束这条"),
        prefix, save, onStatus: setStatus, onFinishKey: finish,
        onSaved: c => { if (c) compose.dataset.id = c.id; if (draftSrc && c) draftSrc.value = c.body; opts.onChange && opts.onChange(); } });
      if (prefill) writing.insert(prefill);
      return writing.ready;
    }
    async function finish() {
      if (!writing) return;
      finishBtn.disabled = true;
      const w = writing;
      const card = await w.flush(true);
      finishBtn.disabled = false;
      if (w.empty() && !card) { reset(); return; }
      if (!card) return;  // save failed; keep writing
      reset();
      list.insertAdjacentHTML("afterbegin", cardHtml(card));
      refreshEmpty();
      say(t("已存成一张卡片。再写就是新的一张。"));
      opts.onChange && opts.onChange();
    }
    function reset() {
      if (writing) writing.destroy();
      writing = null; compose.dataset.id = ""; if (draftSrc) draftSrc.value = "";
      if (preview) { preview.innerHTML = ""; preview.hidden = true; }
      compose.classList.remove("writing"); start.hidden = false; finishBtn.hidden = true; setStatus("");
    }
    start.addEventListener("click", () => begin());
    preview && preview.addEventListener("click", e => { if (!e.target.closest("a")) begin(); });
    finishBtn.addEventListener("click", finish);

    // --- an existing card, edited in place
    async function stopEditing() {
      const ed = editing; if (!ed) return;
      editing = null;
      const card = await ed.s.flush(true);
      ed.s.destroy();
      ed.art.classList.remove("editing");
      if (card === null && ed.s.empty()) { ed.art.remove(); refreshEmpty(); return; }
      if (card) { ed.art.querySelector("[data-note-body]").innerHTML = card.html; ed.art.querySelector("[data-note-src]").value = card.body; }
      ed.art.querySelector("[data-note-body]").hidden = false;
      ed.art.querySelector("[data-note-edit]").textContent = t("编辑");
    }
    function edit(art) {
      if (editing && editing.art === art) { stopEditing(); return; }
      if (editing) stopEditing();
      if (writing && writing.empty()) reset();
      const body = art.querySelector("[data-note-body]"), host = document.createElement("div");
      host.className = "note-card-editor"; body.hidden = true; body.after(host);
      art.classList.add("editing"); art.querySelector("[data-note-edit]").textContent = t("完成");
      const s = session(host, { id: art.dataset.card, text: art.querySelector("[data-note-src]").value, placeholder: "",
        prefix, save, onStatus: setStatus, onFinishKey: () => stopEditing(), onSaved: () => opts.onChange && opts.onChange() });
      const origDestroy = s.destroy; s.destroy = () => { origDestroy(); host.remove(); };
      editing = { art, s };
    }
    list.addEventListener("click", async e => {
      const art = e.target.closest(".note-card"); if (!art) return;
      if (e.target.closest("[data-note-edit]")) { edit(art); return; }
      if (e.target.closest("[data-note-delete]")) {
        const ok = window.pmDialog ? await window.pmDialog(t("删除这张笔记卡片？") + "\n\n" + t("会移到资料目录的回收站（trash/notes），需要时可以从那里找回。"), { okText: t("删除"), danger: true })
          : confirm(t("删除这张笔记卡片？"));
        if (!ok) return;
        if (editing && editing.art === art) { editing.s.destroy(); editing = null; }
        const r = await post(deleteUrl, { id: art.dataset.card });
        if (r.ok) { art.remove(); refreshEmpty(); opts.onChange && opts.onChange(); } else say(t("删除失败"));
      }
    });
    list.addEventListener("dblclick", e => { const art = e.target.closest(".note-card"); if (art && !art.classList.contains("editing") && !e.target.closest("a")) edit(art); });

    const api = {
      begin, finish,
      // leaving this paper / closing the drawer: save what is there, keep the draft for later
      async leave() { if (writing) await writing.flush(); if (editing) await stopEditing(); },
      latest() {  // the first lines of the newest card, for the card tab's "My notes" tile
        const src = (writing && !writing.empty()) ? null : list.querySelector(".note-card [data-note-src]");
        return src ? src.value : (draftSrc ? draftSrc.value : "");
      },
      count: () => list.querySelectorAll(".note-card").length,
      composing: () => writing ? writing.text() : (draftSrc ? draftSrc.value : ""),
      card: cardHtml,
    };
    window.addEventListener("pagehide", () => { writing && writing.flush(); editing && editing.s.flush(); });
    root._pmStream = api;
    return api;
  };
})();

// Jots (随笔): the /notes page, and a drawer on every other page (⇧⌘J, or "随笔" on a paper).
(function () {
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const papers = c => (c.papers || []).slice(0, 4).map(p => `<a class="note-paper" href="/?id=${p.id}" title="${esc(p.title)}">${esc(p.label)}</a>`).join("");
  const opts = { anchor: "jot-", cardExtra: papers, placeholder: t("写下这一条想法… 输入 [[ 链接论文或学科；⌘↩ 结束这条") };

  const page = document.querySelector("[data-jots-page] [data-note-stream]");
  if (page) {
    const stream = window.pmNoteStream(page, opts);
    const hash = location.hash.match(/^#jot-([0-9a-z]+)$/);
    const target = hash && document.getElementById("jot-" + hash[1]);
    if (target) { target.classList.add("flash-target"); target.scrollIntoView({ block: "center" }); }
    if (new URLSearchParams(location.search).get("new") === "1") stream.begin();
  }

  const drawer = document.getElementById("jot_drawer");
  if (!drawer) return;
  const root = drawer.querySelector("[data-note-stream]");
  let stream = null, loaded = null;
  const load = () => loaded = loaded || fetch("/api/jots?limit=20").then(r => r.json()).then(j => {
    const compose = root.querySelector("[data-compose]");
    if (j.draft) { compose.dataset.id = j.draft.id; compose.querySelector("[data-compose-src]").value = j.draft.body; }
    root.querySelector("[data-note-list]").innerHTML = (j.jots || []).map(stream.card).join("");
    root.querySelector("[data-note-empty]").hidden = !!(j.jots || []).length;
  }).catch(() => { loaded = null; });
  async function open({ paper } = {}) {
    drawer.hidden = false; document.body.classList.add("jot-open");
    stream = stream || window.pmNoteStream(root, opts);
    await load();
    let prefill = "";
    if (paper) {
      const l = await fetch(`/api/jots/link/${paper}`).then(r => r.json()).catch(() => null);
      const label = l && l.insert ? l.insert.slice(l.insert.indexOf("|") + 1, -2) : "";
      const now = stream.composing() || "";
      if (l && l.insert && !now.includes(l.insert) && !(label && now.includes("|" + label + "]]"))) prefill = l.insert;
    }
    stream.begin(prefill);
  }
  function close() {
    if (stream) stream.leave();
    drawer.hidden = true; document.body.classList.remove("jot-open");
  }
  window.pmJot = open;
  document.getElementById("jot_close").addEventListener("click", close);
  document.addEventListener("keydown", e => {
    if ((e.metaKey || e.ctrlKey) && e.shiftKey && (e.key === "j" || e.key === "J")) {
      e.preventDefault();
      if (!drawer.hidden) { close(); return; }
      const paper = document.querySelector(".panel[data-paper]")?.dataset.paper;
      open({ paper });
    } else if (e.key === "Escape" && !drawer.hidden && !document.querySelector(".link-pop:not([hidden])")) close();
  });
})();
