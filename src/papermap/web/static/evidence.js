// Capture an anchored quotation from either reader, or manage a question notebook.
(function () {
  function problem(element, text) {
    element.textContent = text;
    element.hidden = !text;
  }
  async function api(path, data) {
    const res = await fetch(path, data === undefined ? {} : {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({csrf: document.body.dataset.csrf, ...data})
    });
    const value = await res.json();
    if (!res.ok || !value.ok) throw Error(value.message || value.detail || t("操作未完成，请重试。"));
    return value;
  }
  const dialog = document.getElementById("evidence-dialog");
  if (dialog) {
    const form = document.getElementById("capture-evidence");
    const picker = document.getElementById("capture-question"), title = document.getElementById("capture-title");
    const save = document.getElementById("capture-save"), error = document.getElementById("capture-error");
    let selected = null, saving = false;
    function questionChanged() {
      const creating = picker.value === "";
      title.hidden = !creating; title.required = creating;
      form.querySelector(".ev-new-label").hidden = !creating;
    }
    window.pmEvidence = {async capture(item) {
      if (dialog.open) return;
      form.reset(); selected = item; save.disabled = true; problem(error, "");
      picker.replaceChildren(); title.hidden = true; form.querySelector(".ev-new-label").hidden = true;
      const region = item.source === "region";
      const regionLabel = document.getElementById("capture-region-label");
      regionLabel.required = region;
      document.getElementById("capture-region-fields").hidden = !region;
      document.getElementById("capture-quote").hidden = region;
      if (region) {
        const preview = document.getElementById("capture-preview");
        preview.width = item.preview.width; preview.height = item.preview.height;
        preview.getContext("2d").drawImage(item.preview, 0, 0);
      }
      document.getElementById("capture-page").textContent = t("第 ") + (item.page + 1) + t(" 页 · ") + (region ? t("图表局部") : item.source === "ocr" ? t("本机 OCR") : t("PDF 原文"));
      document.getElementById("capture-quote").textContent = item.quote;
      dialog.showModal();
      try {
        const {questions, dimensions} = await api("/api/evidence/questions");
        if (!dialog.open || selected !== item) return;
        for (const q of questions) picker.add(new Option(q.title, q.id));
        const dimension = document.getElementById("capture-dimension");
        dimension.replaceChildren(...Object.entries(dimensions).map(([key, label]) => new Option(label, key)));
        dimension.value = "general";
        picker.add(new Option(t("新建研究问题…"), ""));
        let last;
        try { last = localStorage.getItem("papermap.evidenceQuestion"); } catch (_) {}
        if (questions.some(q => String(q.id) === last)) picker.value = last;
        questionChanged(); save.disabled = false; (region ? regionLabel : title.hidden ? picker : title).focus();
      } catch (err) { if (dialog.open && selected === item) problem(error, err.message); }
    }};
    picker.addEventListener("change", questionChanged);
    document.getElementById("capture-cancel").addEventListener("click", () => { if (!saving) dialog.close(); });
    dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
    dialog.addEventListener("close", () => { selected = null; });
    form.addEventListener("submit", async event => {
      event.preventDefault(); if (!selected || saving || save.disabled) return;
      save.disabled = true; saving = true; problem(error, "");
      try {
        const {paper, page, quote, rects, revision, source} = selected;
        const result = await api("/api/reader/" + paper + "/evidence", {
          page, quote, rects, revision, source, region_label: document.getElementById("capture-region-label").value,
          question_id: Number(picker.value),
          question_title: title.value, stance: document.getElementById("capture-stance").value,
          note: document.getElementById("capture-note").value, dimension: document.getElementById("capture-dimension").value
        });
        try { localStorage.setItem("papermap.evidenceQuestion", String(result.question_id)); } catch (_) {}
        dialog.close(); window.getSelection()?.removeAllRanges();
        window.pmToast(result.created ? t("已加入证据笔记") : t("该摘录已在这个问题中"));
      } catch (err) { problem(error, err.message); }
      finally { saving = false; save.disabled = false; }
    });
  }

  const notebook = document.getElementById("evidence-notebook");
  if (!notebook) return;
  const newForm = document.getElementById("new-question-form");
  const error = document.getElementById("notebook-error");
  document.getElementById("new-question").addEventListener("click", () => {
    newForm.hidden = false; document.getElementById("new-question-title").focus();
  });
  const think = document.getElementById("question-think");
  think?.addEventListener("click", async () => {
    think.disabled = true; think.textContent = t("正在想…");
    const ok = await window.pmKeep.ideas(document.getElementById("question-ideas"), {}, title => { document.getElementById("new-question-title").value = title; },
      message => problem(error, message));
    think.disabled = false; think.textContent = ok ? t("换几个") : t("帮我提议几个");
  });
  document.getElementById("cancel-question").addEventListener("click", () => { newForm.hidden = true; });
  newForm.addEventListener("submit", async e => {
    e.preventDefault(); const button = newForm.querySelector("button[type=submit]");
    if (button.disabled) return; button.disabled = true;
    try {
      const r = await api("/api/evidence/questions", {title: document.getElementById("new-question-title").value});
      location.href = "/evidence?question=" + r.id;
    } catch (err) { problem(error, err.message); } finally { button.disabled = false; }
  });
  notebook.addEventListener("change", e => {
    if (e.target.id !== "question-filter") return;
    const dest = new URL(location.href);
    dest.searchParams.set("question", e.target.value);
    dest.hash = "";
    location.href = dest.href;
  });
  const judgment = document.getElementById("ev-judgment");
  if (judgment) judgment.addEventListener("submit", async event => {
    event.preventDefault();
    const field = judgment.elements.judgment, button = judgment.querySelector("[type=submit]");
    const feedback = judgment.querySelector("[data-judgment-error]");
    if (button.disabled) return;
    const value = field.value;
    button.disabled = true;
    problem(feedback, "");
    try {
      const result = await api("/api/evidence/questions/" + judgment.dataset.question + "/judgment",
                               {judgment: value, previous: field.defaultValue});
      field.defaultValue = result.judgment;
      if (field.value === value) field.value = result.judgment;
      window.pmToast(t("已保存当前判断"));
    } catch (err) { problem(feedback, err.message); } finally { button.disabled = false; }
  });
  document.getElementById("evidence-export")?.addEventListener("click", async e => {
    if (!window.pywebview?.api?.save_text) return;
    e.preventDefault();
    const link = e.currentTarget;
    try {
      const response = await fetch(link.href);
      if (!response.ok) throw Error(t("未能导出证据笔记。"));
      if (await window.pywebview.api.save_text(link.download, await response.text())) window.pmToast(t("笔记已导出"));
    } catch (err) { problem(error, err.message); }
  });
  // entries and the field links: delegated, so blocks swapped in by a soft refresh keep working
  function editing(row, open) {
    const form = row.querySelector("[data-entry-form]");
    form.hidden = !open; row.querySelector(".ev-entry-actions").hidden = open;
    if (open) form.elements.note.focus();
  }
  notebook.addEventListener("click", async e => {
    const row = e.target.closest("[data-entry]");
    if (row && e.target.closest("[data-edit]")) { editing(row, true); return; }
    if (row && e.target.closest("[data-cancel]")) { row.querySelector("[data-entry-form]").reset(); editing(row, false); return; }
    if (row && e.target.closest("[data-delete]")) {
      if (!await pmDialog(t("从这个研究问题中删除这条摘录及笔记？"), {okText:t("删除"), danger:true})) return;
      try { await api("/api/evidence/entries/" + row.dataset.entry + "/delete", {}); window.pmSoftReload(); }
      catch (err) { problem(error, err.message); }
      return;
    }
    const unlink = e.target.closest("[data-unlink-field]");
    if (unlink) link(unlink.dataset.unlinkField, false);
  });
  notebook.addEventListener("submit", async event => {
    const form = event.target.closest("[data-entry-form]"); if (!form) return;
    event.preventDefault();
    const row = form.closest("[data-entry]");
    const save = form.querySelector("button[type=submit]"); if (save.disabled) return; save.disabled = true;
    try {
      await api("/api/evidence/entries/" + row.dataset.entry + "/update", {stance: form.elements.stance.value,
        note: form.elements.note.value, dimension: form.elements.dimension.value});
      await window.pmSoftReload();
    } catch (err) { problem(error, err.message); } finally { save.disabled = false; }
  });

  // link the selected question to fields (shown on the knowledge map)
  async function link(fieldId, on) {
    const bar = document.querySelector(".ev-fields"); if (!bar) return;
    try { await api(`/api/evidence/questions/${bar.dataset.question}/fields`, {field_id: Number(fieldId), on}); window.pmSoftReload(); }
    catch (e) { problem(error, e.message); }
  }
  notebook.addEventListener("change", e => {
    const sel = e.target.closest("[data-link-field]");
    if (sel && sel.value) link(sel.value, true);
  });
})();
