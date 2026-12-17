// "Keep as evidence" in answers (chat, a paper's members, meetings): every cited page gets a small button,
// and each answer one for all of them. The computer looks up the PDF's own sentences behind the citation;
// the researcher ticks what to keep and under which question (evidence_capture.py).
(() => {
  const t = window.t || (s => s);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const csrf = () => document.body.dataset.csrf || "";
  const post = (what, body) => fetch("/api/evidence/" + what, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ csrf: csrf(), ...body }) })
    .then(r => r.json()).then(j => ({ ok: false, message: j.detail, ...j })).catch(() => ({ ok: false, message: t("网络错误") }));
  const LAST = "pm_keep_question", STANCES = [["pending", t("待核对")], ["supports", t("支持")], ["opposes", t("相反")]];

  /* ------------------------------------------------ which claim cites which page */
  function cited(a, paper) {
    if (a.matches(".chat-page")) {
      if (!paper) return null;
      const n = a.textContent.match(/\d+/g) || [], from = Number(a.dataset.page), to = Number(n[1]) || from;
      return { paper, pages: from ? [from, ...(to > from ? [from + 1, to] : [])] : [] };
    }
    const url = new URL(a.href, location.href), m = url.pathname.match(/^\/reader\/(\d+)$/), page = Number(url.searchParams.get("page"));
    return m && page && !url.searchParams.get("evidence") ? { paper: Number(m[1]), pages: [page] } : null;
  }
  // the sentence a citation belongs to: what stands before it, or the rest when it opens the sentence
  function claim(a) {
    const block = a.closest("li,p,td,blockquote,h1,h2,h3,h4") || a.parentElement, range = document.createRange();
    range.selectNodeContents(block); range.setEndBefore(a);
    const clean = s => s.replace(/[（(\[]\s*$/, "").replace(/\s+/g, " ").trim();
    const before = range.cloneContents();
    for (const x of before.querySelectorAll('a.chat-page, a[href*="/reader/"], button')) x.remove();  // earlier citations are not part of the sentence
    const parts = clean(before.textContent).match(/[^。！？!?.]+(?:[.](?=\S)[^。！？!?.]*)*[。！？!?.]*/g) || [];
    let text = "";
    while (parts.length && text.replace(/[^\p{L}\p{N}]/gu, "").length < 6) text = parts.pop() + text;
    if (text.trim().length < 6) text = block.textContent;
    return text.replace(/\s+/g, " ").trim().slice(-1200);
  }
  function items(md, paper) {
    const found = [];
    for (const a of md.querySelectorAll('a.chat-page, a[href*="/reader/"]')) {
      const c = cited(a, paper);
      if (!c || !c.pages.length) continue;
      const it = { ...c, claim: claim(a), link: a }, same = found.find(x => x.paper === it.paper && x.claim === it.claim);
      if (same) { same.pages = [...new Set([...same.pages, ...it.pages])].slice(0, 3); it.same = same; }
      else found.push(it);
      a._keep = same || it;
    }
    return found;
  }
  function dress(node, paper) {
    const md = node?.matches?.(".md") ? node : node?.querySelector(".md");
    if (!md || md.dataset.keep || document.body.classList.contains("remote-touch")) return;
    const found = items(md, Number(paper) || 0);
    if (!found.length) return;
    md.dataset.keep = "1";
    const bar = el("div", "keep-bar"), done = el("a", "keep-done");
    done.hidden = true;
    const saved = r => { done.hidden = false; done.href = "/evidence?question=" + r.question_id; done.textContent = t("已存为证据 · 查看"); };
    for (const a of md.querySelectorAll("a")) if (a._keep) {
      const b = el("button", "keep-one"); b.type = "button"; b.title = t("把这一页的原句存为证据"); b.setAttribute("aria-label", b.title);
      b.onclick = e => { e.preventDefault(); e.stopPropagation(); open([a._keep], saved); };
      a.after(b);
    }
    const all = el("button", "keep-all", t("存为证据…")); all.type = "button";
    all.title = t("在 PDF 里找到这些引用对应的原句，由你挑选后存进研究问题");
    all.onclick = () => open(found, saved);
    bar.append(all, done); md.after(bar);
  }

  // questions to choose from; picking one only fills the field
  async function suggest(box, about, use, fail) {
    const r = await post("suggest", about);
    if (!r.ok) { fail(r.message || t("没有成功，请再试一次")); return false; }
    box.replaceChildren(...r.questions.map(q => {
      const b = el("button", "keep-idea"); b.type = "button"; b.append(el("b", "", q.title), el("span", "", q.why));
      b.onclick = () => { for (const x of box.children) x.classList.toggle("on", x === b); use(q.title); };
      return b;
    }));
    return true;
  }

  /* ------------------------------------------------ the dialog */
  async function open(list, saved) {
    const box = el("dialog", "modal-box keep-dialog"), rows = el("div", "keep-rows"), foot = el("div", "modal-actions"), state = el("p", "keep-state");
    const cancel = el("button", "ghost-btn", t("取消")), save = el("button", "", t("保存")), count = () => rows.querySelectorAll(".keep-quote input:checked").length;
    cancel.type = save.type = "button"; save.disabled = true; state.setAttribute("role", "status");
    cancel.onclick = () => box.close();
    let closed = false, busy = false;
    box.onclose = () => { closed = true; box.remove(); };

    // under which question
    const ask = el("div", "keep-question"), label = el("label", "", t("存到哪个研究问题")), pick = el("select"), title = el("input"), ideas = el("div", "keep-ideas"), think = el("button", "keep-think", t("帮我提议几个"));
    title.type = "text"; title.maxLength = 300; title.placeholder = t("你想用这些论文回答什么问题？"); title.setAttribute("aria-label", t("新的研究问题"));
    think.type = "button"; label.append(pick); ask.append(label, title, think, ideas);
    const fresh = () => { const on = pick.value === "0"; title.hidden = think.hidden = ideas.hidden = !on; ready(); };
    const ready = () => { const n = count(); save.disabled = busy || !n || pick.value === "0" && !title.value.trim(); save.textContent = n ? t("保存 {n} 条").replace("{n}", n) : t("保存"); };
    pick.onchange = fresh; title.oninput = ready;
    think.onclick = async () => {
      think.disabled = true; think.textContent = t("正在想…");
      state.textContent = "";
      const ok = await suggest(ideas, { passage: list.map(x => x.claim).join("\n").slice(0, 1200), papers: [...new Set(list.map(x => x.paper))] },
        chosen => { title.value = chosen; ready(); }, message => { state.textContent = message; });
      think.disabled = false; think.textContent = ok ? t("换几个") : t("帮我提议几个");
    };

    box.append(el("h3", "", t("存为证据")), el("p", "muted small", t("下面是 PDF 里的原句，不是 AI 的转述。勾选要留的，保存后可以随时点回原文。")), ask, rows, state, foot);
    foot.append(cancel, save); document.body.append(box); box.showModal();

    const shown = list.map(it => {
      const row = el("section", "keep-row"), head = el("div", "keep-head"), body = el("div", "keep-body", t("正在 PDF 里找原句…"));
      head.append(el("p", "keep-claim", it.claim)); row.append(head, body); rows.append(row);
      return { it, row, head, body };
    });
    function fill({ it, head, body, row }, got) {
      const open = el("a", "", t("打开原文 ↗")); open.href = `/reader/${it.paper}?page=${it.pages[0]}`;
      body.replaceChildren();
      if (!got) { body.append(el("p", "keep-none", t("没有查成，请稍后再试。")), open); return; }
      head.append(el("p", "muted small", [got.label, "p." + got.pages.join("、")].join(" · ")));
      if (!got.quotes.length) {
        body.append(el("p", "keep-none", got.problem || t("这一页没有找到支持这句话的原文。这个引用可能不准，可以打开原文核对，或自己框选。")), open);
        return;
      }
      if (got.contradicts) body.append(el("p", "keep-none", t("原文的说法和回答不一致，请核对。")));
      if (got.by === "words") body.append(el("p", "muted small", t("没有用模型，按相同的词找到这些句子，请核对是不是这句。")));
      got.quotes.forEach((q, i) => {
        const l = el("label", "keep-quote"), c = el("input"); c.type = "checkbox"; c._item = { paper: it.paper, page: q.page, quote: q.quote, dimension: got.dimension, row };
        c.checked = !i && !q.saved && got.by !== "words"; c.onchange = ready;
        const text = el("span", "", q.quote); if (q.saved) text.append(el("em", "", t("已存在「{q}」").replace("{q}", q.saved)));
        l.append(c, text); body.append(l);
      });
      const stance = el("div", "keep-stance"), name = "keep" + Math.random().toString(36).slice(2);
      stance.setAttribute("role", "radiogroup"); stance.setAttribute("aria-label", t("与问题的关系"));
      for (const [v, text] of STANCES) { const l = el("label"), r = el("input"); r.type = "radio"; r.name = name; r.value = v; r.checked = v === "pending"; l.append(r, el("span", "", text)); stance.append(l); }
      const line = el("div", "keep-line"); line.append(stance, open); body.append(line);
    }
    save.onclick = async () => {
      busy = true; ready(); state.textContent = "";
      const chosen = [...rows.querySelectorAll(".keep-quote input:checked")].map(c => { const { row, ...it } = c._item; return { ...it, stance: row.querySelector(".keep-stance input:checked").value }; });
      const r = await post("keep", { question_id: Number(pick.value), question_title: title.value.trim(), items: chosen });
      busy = false; ready();
      if (!r.ok) { state.textContent = r.message || t("没有成功，请再试一次"); return; }
      try { localStorage.setItem(LAST, r.question_id); } catch (e) { /* private mode */ }
      saved(r); box.close();
      window.pmToast?.((r.added ? t("已存 {n} 条证据").replace("{n}", r.added) : t("这些原句之前已经存过了")) + " · " + r.question);
    };

    const questions = await fetch("/api/evidence/questions").then(r => r.json()).catch(() => ({ questions: [] }));
    pick.append(...(questions.questions || []).map(q => new Option(`${q.title}（${q.total}）`, q.id)), new Option(t("＋ 新的研究问题…"), 0));
    let last = ""; try { last = localStorage.getItem(LAST) || ""; } catch (e) { /* private mode */ }
    if ([...pick.options].some(o => o.value === last)) pick.value = last;
    label.hidden = pick.options.length < 2; if (label.hidden) ask.prepend(el("p", "keep-first", t("先写一个研究问题，证据会按问题归在一起")));
    fresh();
    for (let i = 0; i < shown.length && !closed; i += 4) {
      const part = shown.slice(i, i + 4), r = await post("find", { items: part.map(x => ({ paper: x.it.paper, pages: x.it.pages, claim: x.it.claim })) });
      if (closed) return;
      part.forEach((x, k) => fill(x, r.ok ? r.items[k] : null)); ready();
      if (!r.ok) state.textContent = r.message || "";
    }
  }
  window.pmKeep = { dress, ideas: suggest };
})();
