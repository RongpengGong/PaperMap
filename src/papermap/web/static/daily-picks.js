// "Today's new papers" on the home page: take in, keep for later or pass, without leaving the list.
(function () {
  const box = document.getElementById("daily_picks"); if (!box) return;
  const say = m => window.pmToast && window.pmToast(m);
  async function follow(id) {
    for (let i = 0; i < 100; i++) {
      await new Promise(r => setTimeout(r, i < 10 ? 1000 : 2500));
      let st; try { st = await (await fetch(`/api/tracking/candidates/${id}/take`)).json(); } catch (_) { continue; }
      if (st.running) continue;
      if (!st.ok) say(st.message || t("操作失败"));
      else if (st.downloaded) say(t("已收进试读区，正在生成卡片"));
      else if (st.awaiting) say(t("已收进试读区；没有公开免费的 PDF，需要手动添加"));
      window.pmStartPolling && window.pmStartPolling();
      return;
    }
  }
  box.addEventListener("click", async e => {
    const b = e.target.closest("[data-pick-act]"); if (!b) return;
    const li = b.closest("[data-pick]"), id = li.dataset.pick, action = b.dataset.pickAct;
    const buttons = li.querySelectorAll("button");
    buttons.forEach(x => { x.disabled = true; });
    const j = await window.pmApi(`/api/tracking/candidates/${id}`, { action, dest: action === "take" ? "trial" : "" }).catch(() => null);
    if (!j || !j.ok) { say((j && j.message) || t("操作失败")); buttons.forEach(x => { x.disabled = false; }); return; }
    const gone = () => {
      li.remove();
      const n = document.querySelector("#today_box [data-pick-n]"); if (n) n.textContent = box.querySelectorAll("[data-pick]").length || "✓";
      if (!box.querySelector("[data-pick]")) box.querySelector("[data-pick-done]").hidden = false; };
    if (window.pmMotion && window.pmMotion.leave) { await Promise.resolve(window.pmMotion.leave(li)); }
    gone();
    if (action === "take" && !j.already) { say(t("正在找公开免费的 PDF…")); follow(id); }
  });
})();
