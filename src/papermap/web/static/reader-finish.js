// Near the end of a paper: offer to mark it read, with one sentence for the notes; a trial paper is settled here.
// "Near the end" = at least 70% in, after having been on half of the pages before that (not a jump to the references).
(function () {
  const bar = document.getElementById("reader_finish"), root = document.getElementById("reader");
  if (!bar || !root) return;
  const pid = root.dataset.paper, pages = document.getElementById("pages"), no = document.getElementById("page_no");
  const seenKey = "papermap.seen." + pid, laterKey = "papermap.finish-later." + pid;
  const get = k => { try { return localStorage.getItem(k); } catch (_) { return null; } };
  const set = (k, v) => { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (_) { /* private window */ } };
  if (Number(get(laterKey)) > Date.now()) return;
  let seen; try { seen = new Set(JSON.parse(get(seenKey) || "[]")); } catch (_) { seen = new Set(); }
  const timer = setInterval(() => {
    const total = parseInt(document.getElementById("page_total").textContent, 10), page = parseInt(no.value, 10);
    if (document.hidden || !pages.clientHeight || !total || !page || document.activeElement === no) return;
    if (!seen.has(page)) { seen.add(page); set(seenKey, JSON.stringify([...seen])); }
    const end = Math.max(1, Math.ceil(total * 0.7));
    const bottom = pages.scrollTop + pages.clientHeight >= pages.scrollHeight - 40;
    if ((page >= end || bottom) && [...seen].filter(p => p <= end).length >= Math.ceil(end / 2)) {
      clearInterval(timer);
      bar.hidden = false;
    }
  }, 1500);

  function tellPanel(action, noted) {
    const host = window.parent !== window ? window.parent : null;
    if (!host) { if (action !== "read") location.href = action === "drop" ? "/?c=trial" : "/?id=" + pid; return; }
    if (action !== "read") { host.location.href = action === "drop" ? "/?c=trial" : "/?id=" + pid; return; }
    host.document.querySelectorAll(`.panel[data-paper="${pid}"] [data-rs-val]`).forEach(b => {
      b.classList.toggle("on", b.dataset.rsVal === "read"); b.setAttribute("aria-pressed", String(b.dataset.rsVal === "read"));
    });
    host.document.dispatchEvent(new host.Event("papermap:read-status"));
    if (noted && host.pmOpenPaper) setTimeout(() => host.pmOpenPaper(pid, false), 900);  // the new note card
  }
  bar.addEventListener("click", async e => {
    const b = e.target.closest("[data-rf]"); if (!b) return;
    const action = b.dataset.rf;
    if (action === "later") { set(laterKey, String(Date.now() + 7 * 864e5)); bar.hidden = true; return; }
    const note = bar.querySelector("[data-rf-note]").value.trim();
    const send = extra => window.pmApi(`/api/reader/${pid}/finish`, { action, note, ...extra }).catch(() => null);
    const buttons = bar.querySelectorAll("button"); buttons.forEach(x => { x.disabled = true; });
    let j = await send({});
    if (j && j.confirm) {
      if (await window.pmConfirm(t("这篇有证据摘录，丢掉后会一起进回收站（恢复论文时一起回来）。仍然丢掉吗？"))) j = await send({ confirm: true });
      else { buttons.forEach(x => { x.disabled = false; }); return; }
    }
    if (!j || !j.ok) { window.pmToast((j && j.message) || t("操作失败")); buttons.forEach(x => { x.disabled = false; }); return; }
    set(seenKey, null);
    bar.hidden = true;
    window.pmToast(action === "keep" ? t("已收录到文献库") : action === "drop" ? t("已丢掉，可以在「已删除」里恢复")
      : j.noted ? t("已标为已读，这句话存进了我的笔记") : t("已标为已读"));
    setTimeout(() => tellPanel(action, j.noted), action === "read" ? 0 : 900);
  });
  bar.querySelector("[data-rf-note]").addEventListener("keydown", e => {
    e.stopPropagation();  // the reader's own shortcuts
    if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) bar.querySelector(".rf-acts button").click();
  });
})();
