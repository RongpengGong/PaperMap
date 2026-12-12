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
    const keepalive = data.length < 60000 && new Blob([data]).size < 60000;
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: data, keepalive })
      .then(r => r.ok ? r.json() : { ok: false }).catch(() => ({ ok: false }));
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
    const close = () => { clearTimeout(timer); timer = 0; seq++; pop.hidden = true; range = null; };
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
      const { from } = editor.state.selection;
      if (!editor.state.doc.textBetween(Math.max(0, from - 80), from, "\n", "\n").includes("[[")) {
        if (range || timer) close();
        return;
      }
      seq++; clearTimeout(timer); timer = setTimeout(lookup, 120);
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
    editor.on("destroy", () => { close(); pop.remove(); });
  }

  // A writing session on one card (new or existing). Saves while typing, finishes on request.
  function session(host, { id, text, placeholder, prefix, save, onSaved, onStatus, onFinishKey, published = false }) {
    let editor = null, fallback = null, dirty = false, timer = 0, saving = null, cardId = id || "", last = text || "";
    let disposed = false, lastCard;
    let inserted = "";  // a link put in for the user: on its own it is not worth a card
    const uploads = new Set(), upload = uploader(prefix);
    function attach(file) {
      const job = upload(file);
      uploads.add(job);
      job.finally(() => uploads.delete(job));
      return job;
    }
    const current = () => editor ? tidy(editor.getMarkdown()) : (fallback ? fallback.value.trim() : last);
    const touched = () => { dirty = true; onStatus(t("编辑中…")); clearTimeout(timer); timer = setTimeout(flush, 900); };

    // Blur, autosave, Finish and navigation can all request a write at the same time.
    // Waiters re-check the lock. Only Finish and navigation drain edits made during the write.
    async function flush(finish = false, leaving = false) {
      const drain = finish || leaving;
      do {
        clearTimeout(timer);
        while (saving || (drain && uploads.size)) {
          if (saving) {
            if (!(await saving).ok) return { ok: false };
          } else await Promise.all(uploads);
        }
        if (disposed) return { ok: false };
        if (!dirty && (!finish || published)) break;
        const body = current();
        // Keep a published card intact while replacing all its text.
        if (published && !finish && !body) break;
        dirty = false;
        if (!cardId && (!body || body === inserted)) return { ok: true, card: null };
        // A retry after a lost response must update the original card, not create a duplicate.
        if (!cardId) cardId = Array.from(crypto.getRandomValues(new Uint8Array(8)), n => n.toString(16).padStart(2, "0")).join("");
        saving = save({ id: cardId, body, finish: finish || published });
        const r = await saving;
        saving = null;
        if (disposed) return { ok: false };
        if (!r.ok) { dirty = true; onStatus(t("保存失败")); return { ok: false }; }
        last = body;
        lastCard = r.card || r.jot || null;
        if (!published) cardId = lastCard?.id || "";
        if (!dirty) onStatus(t("已保存 ") + new Date().toLocaleTimeString());
        onSaved && onSaved(lastCard, finish);
      } while (drain && (dirty || uploads.size || saving));
      return { ok: true, card: lastCard };
    }
    const keys = e => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") { e.preventDefault(); flush(); }
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); onFinishKey && onFinishKey(); }
    };
    const ready = loadEditor().then(() => {
      if (disposed || !host.isConnected) return;
      editor = window.PMEditor.create(host, text || "", placeholder, touched, () => flush(), attach);
      linkSuggest(editor);
      editor.view.dom.addEventListener("keydown", keys);
      editor.commands.focus("end");
    }).catch(() => {  // no editor bundle: a plain Markdown box still works
      if (disposed || !host.isConnected) return;
      fallback = document.createElement("textarea"); fallback.className = "notes note-fallback"; fallback.value = text || "";
      fallback.placeholder = placeholder; host.appendChild(fallback);
      fallback.addEventListener("input", touched); fallback.addEventListener("blur", () => flush());
      fallback.addEventListener("keydown", keys); fallback.focus();
    });
    return {
      ready,
      get id() { return cardId; },
      get pending() { return !!(dirty || saving || uploads.size); },
      flush,
      insert(textToAdd) { if (!cardId && !current()) inserted = tidy(textToAdd); ready.then(() => { if (editor) editor.chain().focus().insertContent(textToAdd + " ").run(); else if (fallback) { fallback.value += textToAdd + " "; touched(); } }); },
      empty: () => !current() || (!cardId && current() === inserted),
      text: () => current(),
      destroy() { disposed = true; clearTimeout(timer); if (editor) editor.destroy(); if (fallback) fallback.remove(); editor = fallback = null; },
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
    let writing = null, editing = null, disposed = false;

    const cardHtml = c => `<article class="note-card" data-card="${esc(c.id)}" id="${opts.anchor ? opts.anchor + esc(c.id) : ""}">
      <header class="note-card-head"><time>${esc(c.when || "")}</time>${opts.cardExtra ? opts.cardExtra(c) : ""}<span class="grow"></span>${opts.cardActions ? opts.cardActions(c) : ""}
        <button type="button" class="note-act" data-note-edit title="${t("编辑这张笔记卡片")}">${t("编辑")}</button>
        <button type="button" class="note-act danger" data-note-delete title="${t("删除这张笔记卡片")}">×</button></header>
      <div class="md note-card-body" data-note-body>${c.html || ""}</div>
      <textarea hidden data-note-src>${esc(c.body || "")}</textarea></article>`;
    const refreshEmpty = () => { const e = root.querySelector("[data-note-empty]"); if (e) e.hidden = !!list.querySelector(".note-card"); };

    // --- the composer: the card being written now
    const start = compose.querySelector("[data-compose-start]"), area = compose.querySelector("[data-compose-editor]");
    const finishBtn = compose.querySelector("[data-compose-finish]"), draftSrc = compose.querySelector("[data-compose-src]");
    const preview = compose.querySelector("[data-compose-preview]");
    async function begin(prefill) {
      if (editing && !await stopEditing()) return;
      if (disposed || editing) return;
      if (writing) { if (prefill) writing.insert(prefill); return writing.ready; }
      compose.classList.add("writing"); start.hidden = true; if (preview) preview.hidden = true; finishBtn.hidden = false;
      writing = session(area, { id: compose.dataset.id || "", text: draftSrc ? draftSrc.value : "",
        placeholder: opts.placeholder || t("写下这一条… 直接粘贴图片；输入 [[ 链接论文或学科；⌘↩ 结束这条"),
        prefix, save, onStatus: setStatus, onFinishKey: finish,
        onSaved: c => { compose.dataset.id = c?.id || ""; if (draftSrc) draftSrc.value = c?.body || ""; opts.onChange && opts.onChange(); } });
      if (prefill) writing.insert(prefill);
      return writing.ready;
    }
    async function finish() {
      if (!writing || finishBtn.disabled) return;
      finishBtn.disabled = true;
      const w = writing;
      const { ok, card } = await w.flush(true);
      finishBtn.disabled = false;
      if (!ok || disposed || writing !== w) return;
      reset();
      if (!card) return;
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
    function stopEditing() {
      const ed = editing;
      if (!ed) return true;
      if (ed.stopping) return ed.stopping;
      ed.stopping = ed.s.flush(true).then(({ ok, card }) => {
        ed.stopping = null;
        if (disposed || editing !== ed) return false;
        if (!ok) { ed.art.querySelector("[data-note-edit]").textContent = t("重试"); return false; }
        editing = null;
        ed.s.destroy();
        ed.art.classList.remove("editing");
        if (card === null) { ed.art.remove(); refreshEmpty(); return true; }
        if (card) { ed.art.querySelector("[data-note-body]").innerHTML = card.html; ed.art.querySelector("[data-note-src]").value = card.body; }
        ed.art.querySelector("[data-note-body]").hidden = false;
        ed.art.querySelector("[data-note-edit]").textContent = t("编辑");
        return true;
      });
      return ed.stopping;
    }
    async function edit(art) {
      if (editing?.art === art) { stopEditing(); return; }
      if (editing && !await stopEditing()) return;
      if (disposed || editing || art.dataset.deleting || !art.isConnected) return;
      if (writing && !writing.id && !writing.pending && writing.empty()) reset();
      const body = art.querySelector("[data-note-body]"), host = document.createElement("div");
      host.className = "note-card-editor"; body.hidden = true; body.after(host);
      art.classList.add("editing"); art.querySelector("[data-note-edit]").textContent = t("完成");
      const s = session(host, { id: art.dataset.card, text: art.querySelector("[data-note-src]").value, placeholder: "",
        // An intentionally emptied card belongs in the same trash as an explicit deletion.
        save: data => data.body ? save(data) : post(deleteUrl, { id: data.id }),
        prefix, published: true, onStatus: setStatus, onFinishKey: stopEditing, onSaved: () => opts.onChange && opts.onChange() });
      const origDestroy = s.destroy; s.destroy = () => { origDestroy(); host.remove(); };
      editing = { art, s };
    }
    list.addEventListener("click", async e => {
      const art = e.target.closest(".note-card"); if (!art) return;
      if (e.target.closest("[data-note-edit]")) { edit(art); return; }
      if (e.target.closest("[data-note-delete]")) {
        const ok = window.pmDialog ? await window.pmDialog(t("删除这张笔记卡片？") + "\n\n" + t("会移到资料目录的回收站（trash/notes），需要时可以从那里找回。"), { okText: t("删除"), danger: true })
          : confirm(t("删除这张笔记卡片？"));
        if (!ok || disposed || art.dataset.deleting) return;
        // A late autosave after deletion would recreate the card with the same id.
        art.dataset.deleting = "1";
        try {
          if (editing?.art === art && !await stopEditing()) return;
          if (!art.isConnected || disposed) return;
          const r = await post(deleteUrl, { id: art.dataset.card });
          if (r.ok) { art.remove(); refreshEmpty(); opts.onChange && opts.onChange(); } else say(t("删除失败"));
        } finally { delete art.dataset.deleting; }
      }
    });
    list.addEventListener("dblclick", e => { const art = e.target.closest(".note-card"); if (art && !art.classList.contains("editing") && !e.target.closest("a")) edit(art); });

    const api = {
      begin, finish,
      addFinished(card) {
        if (list.querySelector(`.note-card[data-card="${CSS.escape(card.id)}"]`)) return;
        list.insertAdjacentHTML("afterbegin", cardHtml(card));
        refreshEmpty();
        opts.onChange && opts.onChange();
      },
      // leaving this paper / closing the drawer: save what is there, keep the draft for later
      get pending() { return !!(writing?.pending || editing?.s.pending); },
      async leave() {
        if (editing && !await stopEditing()) return false;
        if (writing && !(await writing.flush(false, true)).ok) return false;
        return !editing && !writing?.pending;
      },
      dispose() {
        disposed = true;
        writing?.destroy(); editing?.s.destroy();
        writing = editing = null;
        delete root._pmStream;
      },
      latest() {  // the first lines of the newest card, for the card tab's "My notes" tile
        const src = (writing && !writing.empty()) ? null : list.querySelector(".note-card [data-note-src]");
        return src ? src.value : (draftSrc ? draftSrc.value : "");
      },
      count: () => list.querySelectorAll(".note-card").length,
      flush() { writing?.flush(); editing?.s.flush(); },
      composing: () => writing ? writing.text() : (draftSrc ? draftSrc.value : ""),
      card: cardHtml,
    };
    root._pmStream = api;
    return api;
  };
  window.addEventListener("pagehide", () => {
    document.querySelectorAll("[data-note-stream]").forEach(root => root._pmStream?.flush());
  });
})();

// Jots (随笔): the /notes page, and a drawer on every other page (⇧⌘J, or "随笔" on a paper).
(function () {
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const csrf = document.body.dataset.csrf;
  const links = c => (c.links || []).slice(0, 6).map(p => `<a class="note-paper${p.kind ? " note-link-" + esc(p.kind) : ""}" href="${esc(p.url)}" title="${esc(p.title || "")}">${esc(p.label)}</a>`).join("")
;
  const promote = () => `<button type="button" class="note-act" data-jot-promote title="${t("把这条随笔变成研究问题，或记为某个问题下的证据缺口")}">${t("→ 问题")}</button>`;
  const opts = { anchor: "jot-", cardExtra: links, cardActions: promote, placeholder: t("写下这一条想法… 输入 [[ 链接论文、学科或研究问题；⌘↩ 结束这条") };

  // "→ 问题": a jot becomes a research question, or a gap under an existing one; the jot links to it
  const firstLine = md => (md.split("\n").map(l => l.replace(/\[\[([^\]|]*\|)?([^\]]*)\]\]/g, "$2").replace(/!\[[^\]]*\]\([^)]*\)|<[^>]+>|^[#>\-*+\s]+|[*_`]/g, "").trim())
    .find(Boolean) || "").slice(0, 300);
  document.addEventListener("click", async e => {
    const btn = e.target.closest("[data-jot-promote]"); if (!btn) return;
    const art = btn.closest(".note-card"); if (!art || art.querySelector(".jot-promote")) return;
    const qs = await fetch("/api/jots/questions").then(r => r.json()).then(j => j.questions || []).catch(() => []);
    const form = document.createElement("form"); form.className = "jot-promote";
    form.innerHTML = `<select data-as><option value="question">${t("新建研究问题")}</option>${qs.map(q => `<option value="${q.id}">${t("证据缺口 · ")}${esc(q.title.slice(0, 60))}</option>`).join("")}</select>
      <input type="text" data-text maxlength="300" aria-label="${t("问题或缺口的描述")}">
      <button type="submit">${t("确定")}</button><button type="button" class="secondary" data-cancel>${t("取消")}</button>
      <p class="muted small" data-hint></p>`;
    art.querySelector(".note-card-head").after(form);
    const input = form.querySelector("[data-text]"), sel = form.querySelector("[data-as]"), hint = form.querySelector("[data-hint]");
    input.value = firstLine(art.querySelector("[data-note-src]").value);
    const explain = () => { hint.textContent = sel.value === "question"
      ? t("确认后它就是一个研究问题，可以在证据笔记里收集支持和相反的摘录。")
      : t("缺口会在新论文导入时自动对照全文，可能回答它时提醒你。"); };
    sel.addEventListener("change", explain); explain();
    input.focus(); input.select();
    form.querySelector("[data-cancel]").addEventListener("click", () => form.remove());
    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const body = { csrf, id: art.dataset.card, text: input.value, as: sel.value === "question" ? "question" : "gap", question: sel.value };
      const r = await fetch("/api/jots/promote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(x => x.json()).catch(() => ({ ok: false }));
      if (!r.ok) { hint.textContent = r.message || t("没有成功，请再试一次"); hint.classList.add("err-text"); return; }
      form.remove();
      if (r.jot) {
        art.querySelector("[data-note-body]").innerHTML = r.jot.html; art.querySelector("[data-note-src]").value = r.jot.body;
        const head = art.querySelector(".note-card-head");
        head.querySelectorAll(".note-paper").forEach(a => a.remove());
        head.querySelector("time").insertAdjacentHTML("afterend", (r.jot.links || []).slice(0, 6).map(p => `<a class="note-paper${p.kind ? " note-link-" + esc(p.kind) : ""}" href="${esc(p.url)}" title="${esc(p.title || "")}">${esc(p.label)}</a>`).join(""));
      }
      window.pmToast && window.pmToast(body.as === "gap" ? t("已记为证据缺口，点卡片上的问题可以打开。") : t("已建成研究问题，点卡片上的问题可以打开。"));
    });
  });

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
  let stream = null, loaded = null, intent = 0;
  const load = () => loaded = loaded || fetch("/api/jots?limit=20").then(r => r.json()).then(j => {
    if (!Array.isArray(j.jots)) throw Error();
    const compose = root.querySelector("[data-compose]");
    if (j.draft) { compose.dataset.id = j.draft.id; compose.querySelector("[data-compose-src]").value = j.draft.body; }
    root.querySelector("[data-note-list]").innerHTML = (j.jots || []).map(stream.card).join("");
    root.querySelector("[data-note-empty]").hidden = !!(j.jots || []).length;
    return true;
  }).catch(() => { loaded = null; return false; });
  async function open({ paper, link } = {}) {
    const request = ++intent;
    drawer.hidden = false; document.body.classList.add("jot-open");
    stream = stream || window.pmNoteStream(root, opts);
    if (!loaded) root.hidden = true;
    const ok = await load();
    if (request !== intent) return;
    if (!ok) { close(); window.pmToast?.(t("资料加载失败")); return; }
    root.hidden = false;
    let prefill = "";
    if (link) {  // e.g. a project page: [[projects/3|name]]
      const now = stream.composing() || "";
      if (!now.includes(link.split("|")[0])) prefill = link;
    } else if (paper) {
      const l = await fetch(`/api/jots/link/${paper}`).then(r => r.json()).catch(() => null);
      const label = l && l.insert ? l.insert.slice(l.insert.indexOf("|") + 1, -2) : "";
      const now = stream.composing() || "";
      if (l && l.insert && !now.includes(l.insert) && !(label && now.includes("|" + label + "]]"))) prefill = l.insert;
    }
    if (request === intent) stream.begin(prefill);
  }
  async function close() {
    const request = ++intent;
    if (stream && !await stream.leave()) { window.pmToast?.(t("保存失败")); return; }
    if (request !== intent) return;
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
