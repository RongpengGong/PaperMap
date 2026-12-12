// Right-click on selected text anywhere: save it to the 收藏簿; inside a paper card also highlight,
// colour, bold… the passage directly (no editor), saved as a new card version, or ask the AI about it.
(() => {
  const csrf = document.body.dataset.csrf;
  const t = s => (window.t ? window.t(s) : s);
  const say = m => (window.pmToast ? window.pmToast(m) : alert(m));
  const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ csrf, ...body }) })
    .then(r => r.json()).catch(() => ({ ok: false, message: t("网络错误") }));
  const HL = [["#fff3a3", "黄"], ["#c8f7c5", "绿"], ["#cfe8ff", "蓝"], ["#ffd6e7", "粉"], ["#e6dcff", "紫"]];
  const FC = [["#d92d20", "红"], ["#dc6803", "橙"], ["#079455", "绿"], ["#1570ef", "蓝"], ["#7a5af8", "紫"]];
  let pop = null;
  const close = () => { if (pop) { pop.remove(); pop = null; } };
  document.addEventListener("mousedown", e => { if (pop && !pop.contains(e.target)) close(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") close(); });
  document.addEventListener("scroll", close, true);

  function positionAt(element, x, y) {
    element.style.left = Math.max(6, Math.min(innerWidth - element.offsetWidth - 6, x)) + "px";
    element.style.top = Math.max(6, Math.min(innerHeight - element.offsetHeight - 6, y)) + "px";
  }

  // The text came from a rendered page. Preserve literal formulae, brackets and markup in Markdown.
  function literal(text) {
    return text.replace(/[&<>\\*_`\[\]#~=|!{}]/g, c => "&#" + c.charCodeAt(0) + ";")
      .replace(/^(\s*)([-+]|\d+\.)(?=\s)/gm, (_, spaces, marker) => spaces + "&#" + marker.charCodeAt(0) + ";" + marker.slice(1));
  }

  function writeNote(panel, text, label, url, x, y) {
    const paperId = panel.dataset.paper;
    const dialog = document.createElement("dialog");
    dialog.className = "sel-note";
    dialog.setAttribute("aria-label", t("添加到笔记"));
    dialog.innerHTML = '<form><strong></strong><blockquote></blockquote><textarea rows="3"></textarea>'
      + '<div class="sel-note-actions"><button type="button" class="ghost-btn"></button><button type="submit"></button></div></form>';
    const form = dialog.querySelector("form"), input = form.querySelector("textarea");
    const cancel = form.querySelector('[type="button"]'), save = form.querySelector('[type="submit"]');
    form.querySelector("strong").textContent = label;
    form.querySelector("blockquote").textContent = text;
    input.placeholder = t("写下你的想法（可选）");
    input.setAttribute("aria-label", input.placeholder);
    cancel.textContent = t("取消");
    save.textContent = t("保存");
    cancel.onclick = () => dialog.close();
    dialog.addEventListener("cancel", e => { if (save.disabled) e.preventDefault(); });
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    const id = Array.from(crypto.getRandomValues(new Uint8Array(8)), n => n.toString(16).padStart(2, "0")).join("");
    form.onsubmit = async e => {
      e.preventDefault();
      if (save.disabled) return;
      save.disabled = cancel.disabled = input.readOnly = true;
      const quote = literal(text).split("\n").map(line => "> " + line).join("\n");
      const body = ["[" + label + "](" + url + ")", quote, literal(input.value.trim())].filter(Boolean).join("\n\n");
      const r = await post("/paper/" + paperId + "/notes/card", { id, body, finish: true });
      if (!r.ok || !r.card) {
        save.disabled = cancel.disabled = input.readOnly = false;
        form.querySelector('[role="alert"]').textContent = r.message || t("保存失败");
        input.focus();
        return;
      }
      document.querySelector('.panel[data-paper="' + CSS.escape(paperId) + '"]')?._pmNotes?.addFinished(r.card);
      dialog.close();
      say(t("已添加到笔记"));
    };
    const error = document.createElement("span");
    error.setAttribute("role", "alert");
    error.className = "err-text";
    input.after(error);
    document.body.appendChild(dialog);
    dialog.showModal();
    positionAt(dialog, x, y);
    input.focus({ preventScroll: true });
  }

  // which occurrence of the selected text this is, counted in the rendered card
  function occurrence(root, range, text) {
    const before = document.createRange();
    before.setStart(root, 0); before.setEnd(range.startContainer, range.startOffset);
    const prior = before.toString();
    let n = 0, i = prior.indexOf(text);
    while (i !== -1) { n++; i = prior.indexOf(text, i + 1); }
    return n;
  }

  document.addEventListener("contextmenu", e => {
    const sel = window.getSelection();
    const text = sel && sel.rangeCount ? sel.toString().trim() : "";
    if (!text) return;
    if (e.target.closest("input, textarea, select, .ProseMirror, .card-editing, .pm-editor-host")) return;
    const range = sel.getRangeAt(0).cloneRange();
    const node = range.commonAncestorContainer.nodeType === 1 ? range.commonAncestorContainer : range.commonAncestorContainer.parentElement;
    if (!node || !node.closest("#main_content, .ai-drawer")) return;
    const panel = node.closest(".panel"), pid = panel ? panel.dataset.paper : null;
    // the comparison view, the card and the notes tiles quote into this paper's AI conversation;
    // only the comparison view knows PDF pages, card and notes text never carry one
    const grid = node.closest('[data-body="translation"] .bilingual');
    const card = node.closest("[data-card-body]");
    const askFrom = grid || card || node.closest("[data-note-list]");
    const canAsk = askFrom && askFrom.contains(e.target) && panel?.querySelector("[data-paper-chat-drawer]");
    const canNote = (grid || card)?.contains(e.target) && panel?._pmNotes;
    if (!canAsk && !canNote && text.length < 2) return;
    const page = grid ? Number(node.closest("[data-quote-page]")?.dataset.quotePage) || null : null;
    e.preventDefault(); e.stopPropagation();
    close();
    const inChat = node.closest(".chat-msg");
    pop = document.createElement("div");
    pop.className = "sel-pop";
    pop.innerHTML = (card ? `<div class="sel-row"><span class="sel-lbl">${t("高亮")}</span>${HL.map(([c, n]) => `<button type="button" class="pm-swatch" style="--c:${c}" data-hl="${c}" title="${t("高亮")} · ${t(n)}"></button>`).join("")}
        <label class="sel-custom" title="${t("自定义高亮颜色")}"><input type="color" value="#ffe08a" data-custom="hl"></label></div>
      <div class="sel-row"><span class="sel-lbl">${t("文字")}</span>${FC.map(([c, n]) => `<button type="button" class="sel-fc" style="color:${c}" data-fc="${c}" title="${t("文字颜色")} · ${t(n)}">A</button>`).join("")}
        <label class="sel-custom" title="${t("自定义文字颜色")}"><input type="color" value="#b42318" data-custom="fc"></label></div>
      <div class="sel-row">
        <button type="button" class="sel-fmt" data-fmt="bold" title="${t("加粗")}"><b>B</b></button>
        <button type="button" class="sel-fmt" data-fmt="italic" title="${t("斜体")}"><i>I</i></button>
        <button type="button" class="sel-fmt" data-fmt="underline" title="${t("下划线")}"><u>U</u></button></div>` : "")
      + (canAsk ? `<button type="button" class="sel-act" data-act="ask">✦ ${t("问 AI")}</button>` : "")
      + (canNote ? `<button type="button" class="sel-act" data-act="note">✎ ${t("添加到笔记")}</button>` : "")
      + `<button type="button" class="sel-act" data-act="clip">☆ ${t("收藏这句")}</button>`
      + `<button type="button" class="sel-act" data-act="copy">${t("复制")}</button>`;
    document.body.appendChild(pop);
    positionAt(pop, e.clientX, e.clientY);
    const occ = card ? occurrence(card, range, text) : 0;
    const format = async (kind, color) => {
      const r = await post(`/paper/${pid}/card/format`, { text, occurrence: occ, kind, color: color || "" });
      close();
      if (!r.ok) { say(r.message || t("操作失败")); return; }
      card.innerHTML = r.html;
      say(t("已保存到卡片（可在「历史版本」里撤销）"));
    };
    pop.addEventListener("change", ev => {
      const inp = ev.target.closest("[data-custom]"); if (!inp) return;
      format(inp.dataset.custom === "hl" ? "highlight" : "color", inp.value);
    });
    pop.addEventListener("click", async ev => {
      const b = ev.target.closest("button"); if (!b) return;
      if (b.dataset.act === "ask") { close(); window.pmChatAsk(pid, text, page); return; }
      if (b.dataset.act === "note") {
        const url = new URLSearchParams({ id: pid, tab: grid ? "translation" : "card" });
        let label = t("论文卡片");
        if (grid) {
          const paragraph = node.closest("[data-tr-anchor]");
          label = paragraph ? (paragraph.classList.contains("bi-tr") ? t("译文") : t("原文")) : t("双语对照");
          const start = range.startContainer;
          const first = paragraph || (start.nodeType === 1 ? start : start.parentElement).closest("[data-tr-anchor]");
          if (first) {
            url.set("passage", first.dataset.trAnchor);
            url.set("revision", grid.closest("[data-translation-version]").dataset.translationVersion);
          }
          if (page) label += " · " + t("第 {n} 页").replace("{n}", page);
        }
        close();
        writeNote(panel, text, label, "/?" + url, e.clientX, e.clientY);
        return;
      }
      if (b.dataset.act === "copy") { navigator.clipboard && navigator.clipboard.writeText(text); say(t("已复制")); close(); return; }
      if (b.dataset.act === "clip") {
        const r = await post("/api/clips", { text, paper_id: pid, source: card ? "card" : inChat ? "chat" : "page",
                                             url: location.pathname + location.search });
        say(r.ok ? t("已收藏到收藏簿") : (r.message || t("操作失败"))); close(); return;
      }
      format(b.dataset.hl ? "highlight" : b.dataset.fc ? "color" : b.dataset.fmt, b.dataset.hl || b.dataset.fc);
    });
  }, true);
})();
