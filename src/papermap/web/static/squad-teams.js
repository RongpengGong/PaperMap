// The researcher's own squads and members: the team editor, the member editor (both with a live
// preview card), and the run / chat boxes on the squads overview page.
(function () {
  const csrf = document.body.dataset.csrf;
  const $ = id => document.getElementById(id);
  const esc = s => { const d = document.createElement("div"); d.textContent = s == null ? "" : String(s); return d.innerHTML; };
  async function post(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ csrf }, body)) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.message || j.detail || t("请求失败"));
    return j;
  }
  const show = (el, msg) => { if (!el) return; el.textContent = msg || ""; el.hidden = !msg; };

  // ------------------------------------------------------------ overview page: run a team, talk to a member
  window.pmRunModels = group => Object.fromEntries([...group.querySelectorAll("[data-role-model]")]
    .filter(select => select.value).map(select => [select.dataset.roleModel, select.value]));
  document.querySelectorAll("[data-model-group]").forEach(group => {
    for (const select of group.querySelectorAll("[data-role-model]")) {
      const key = "papermap.squad.pc." + group.dataset.modelGroup + "." + select.dataset.roleModel;
      try {
        const previous = localStorage.getItem(key);
        if ([...select.options].some(option => option.value === previous)) select.value = previous;
      } catch (_) {}
      select.addEventListener("change", () => { try { localStorage.setItem(key, select.value); } catch (_) {} });
    }
  });
  document.querySelectorAll("[data-run-team], [data-chat-member]").forEach(box => {
    const team = box.dataset.runTeam, member = box.dataset.chatMember;
    const goal = box.querySelector("textarea"), cap = box.querySelector("[data-cap]"), est = box.querySelector("[data-est]");
    const scope = box.querySelector("[data-scope]"), err = box.querySelector("[data-err]"), go = box.querySelector("[data-go]");
    const url = team ? `/api/squads/teams/${team}` : `/api/squads/members/${member}/chat`;
    const body = extra => Object.assign(team ? { goal: goal.value } : { text: goal.value || "-", scope: scope ? scope.value : "" },
      { cap_usd: cap.value }, extra || {}, { run_models: window.pmRunModels(box) });
    let timer = null;
    async function estimate() {
      try {
        const r = await post(team ? `${url}/estimate` : url, body());
        est.textContent = window.pmSquadCost ? window.pmSquadCost(r) : "";
      } catch (_) { est.textContent = ""; }
    }
    box.addEventListener("toggle", () => { if (box.open) estimate(); });
    box.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(estimate, 400); });
    go.addEventListener("click", async () => {
      show(err, "");
      if (!goal.value.trim()) { show(err, team ? t("请写下这次要小队做什么。") : t("请写下要交给小队的问题（最多 2000 字）。")); return; }
      go.disabled = true;
      try { const r = await post(team ? `${url}/start` : url, body({ confirm: true, text: goal.value })); location.href = r.url; }
      catch (e) { show(err, e.message); go.disabled = false; }
    });
  });

  // ------------------------------------------------------------ editors
  const root = $("sqt");
  if (!root) return;
  const kind = root.dataset.kind, remote = root.dataset.remote === "1";
  const roster = JSON.parse($("sqs_roster").textContent);
  const byKey = Object.fromEntries(roster.map(m => [m.key, m]));
  const EFFORT = { none: t("不思考"), minimal: t("最低"), low: t("低"), medium: t("中"), high: t("高"), xhigh: t("很高"), max: t("最高"), ultra: t("极高") };
  const price = m => m.billing === "subscription" ? t("订阅额度") : `$${m.price_in.toFixed(2)}/$${m.price_out.toFixed(2)}`;

  function modelOptions(cur) {
    const groups = {};
    roster.forEach(m => (groups[m.vendor] = groups[m.vendor] || []).push(m));
    return Object.entries(groups).map(([v, list]) => `<optgroup label="${esc(v)}">` + list.map(m =>
      `<option value="${esc(m.key)}" ${m.key === cur ? "selected" : ""}>${esc(m.channel)} · ${esc(m.model)}${m.main ? " (" + esc(t("主模型")) + ")" : ""} — ${esc(price(m))}</option>`).join("") + "</optgroup>").join("");
  }
  function drawCand(li) {
    const key = byKey[li.dataset.model] ? li.dataset.model : "main";
    li.dataset.model = key;
    const m = byKey[key] || { efforts: [] };
    li.innerHTML = `<select data-model ${remote ? "disabled" : ""}>${modelOptions(key)}</select>`
      + `<select data-effort ${remote || !m.efforts.length ? "disabled" : ""}><option value="">${esc(t("默认强度"))}</option>`
      + m.efforts.map(e => `<option value="${esc(e)}" ${e === li.dataset.effort ? "selected" : ""}>${esc(EFFORT[e] || e)}</option>`).join("") + "</select>"
      + (remote ? "" : `<button type="button" class="icon-btn" data-up title="${esc(t("上移"))}">↑</button><button type="button" class="icon-btn" data-remove title="${esc(t("移除"))}">×</button>`);
  }
  document.querySelectorAll("[data-cand]").forEach(drawCand);
  const cands = which => [...document.querySelectorAll(`[data-cands="${which}"] [data-cand]`)]
    .map(li => ({ model: li.dataset.model, effort: li.dataset.effort || "" }));

  root.addEventListener("change", e => {
    const li = e.target.closest("[data-cand]");
    if (li && e.target.matches("[data-model]")) { li.dataset.model = e.target.value; li.dataset.effort = ""; drawCand(li); }
    if (li && e.target.matches("[data-effort]")) li.dataset.effort = e.target.value;
    preview();
  });
  root.addEventListener("input", preview);
  if ($("sqt_final")) $("sqt_final").addEventListener("change", e => { e.target.dataset.touched = "1"; });
  root.addEventListener("click", e => {
    const li = e.target.closest("[data-cand]");
    if (e.target.closest("[data-remove]") && li) { li.remove(); preview(); return; }
    if (e.target.closest("[data-up]") && li && li.previousElementSibling) { li.parentElement.insertBefore(li, li.previousElementSibling); return; }
    const add = e.target.closest("[data-add-cand]");
    if (add) {
      const ol = document.querySelector(`[data-cands="${add.dataset.addCand}"]`);
      if (ol.children.length >= 5) return;
      const n = document.createElement("li"); n.dataset.cand = ""; n.dataset.model = "main"; n.dataset.effort = "";
      ol.appendChild(n); drawCand(n); preview();
    }
  });

  const modelText = list => list.length ? list.map(c => {
    const m = byKey[c.model]; return (m ? `${m.vendor} · ${m.model}` : c.model) + (c.effort ? ` · ${EFFORT[c.effort] || c.effort}` : "");
  }).join(" → ") : "";

  // -- team
  const picked = () => [...document.querySelectorAll('input[name="sqt_member"]:checked')].map(x => ({
    key: x.value, name: x.closest("label").querySelector("b").textContent }));
  function finalSelect() {
    const sel = $("sqt_final");
    if (!sel) return;
    const cur = sel.dataset.touched || sel.dataset.current ? (sel.value || sel.dataset.current) : "", list = picked();
    sel.innerHTML = list.map(m => `<option value="${esc(m.key)}">${esc(m.name)}</option>`).join("")
      || `<option value="">${esc(t("先勾选成员"))}</option>`;
    const keys = list.map(m => m.key);
    sel.value = keys.includes(cur) ? cur : keys.includes("writer") ? "writer" : keys[keys.length - 1] || "";
  }

  function preview() {
    const name = $("sqt_name").value.trim();
    $("pv_name").textContent = name || (kind === "team" ? t("未命名小队") : t("未命名成员"));
    $("pv_desc").textContent = $("sqt_desc").value.trim() || t("没有简介");
    if (kind === "team") {
      finalSelect();
      const list = picked(), fin = $("sqt_final").value;
      $("pv_count").textContent = t("{n} 位成员").replace("{n}", list.length);
      $("pv_members").innerHTML = `<i>${esc(t("队长"))}</i>` + list.map(m => `<i>${esc(m.name)}${m.key === fin ? " ✎" : ""}</i>`).join("");
      const scope = $("sqt_scope"), lead = modelText(cands("lead"));
      $("pv_env").textContent = `${t("范围")}：${scope.options[scope.selectedIndex].text.trim()}　${t("队长模型")}：${lead || t("按小队设置")}`;
    } else {
      const tools = [...document.querySelectorAll('input[name="sqt_tool"]:checked')].map(x => x.closest("label").textContent.trim());
      $("pv_tools").innerHTML = tools.map(x => `<i>${esc(x)}</i>`).join("") || `<span class="muted">${esc(t("还没有工具"))}</span>`;
      const ms = $("sqt_steps") ? $("sqt_steps").value : "";
      const models = document.querySelector('[data-cands="member"]') ? modelText(cands("member")) : "";
      $("pv_env").textContent = `${t("模型")}：${models || (root.dataset.builtin === "1" ? t("按小队设置") : t("默认"))}　${t("最多 {n} 步").replace("{n}", ms)}`;
    }
  }
  preview();

  function formBody() {
    const common = { name: $("sqt_name").value.trim(), description: $("sqt_desc").value.trim() };
    if (kind === "team") return Object.assign(common, {
      id: root.dataset.id, members: picked().map(m => m.key), final_member: $("sqt_final").value,
      scope: $("sqt_scope").value, lead_models: cands("lead"), lead_brief: $("sqt_lead").value,
      template: JSON.parse($("sqt_template").textContent) });
    return Object.assign(common, {
      key: root.dataset.key, brief: $("sqt_brief").value, max_steps: $("sqt_steps").value,
      tools: [...document.querySelectorAll('input[name="sqt_tool"]:checked')].map(x => x.value),
      models: cands("member"), base: JSON.parse($("sqt_base").textContent) });
  }

  if ($("sqt_describe")) $("sqt_describe").addEventListener("click", async () => {
    const b = formBody(), btn = $("sqt_describe");
    show($("sqt_name_err"), b.name ? "" : t("名字不能为空"));
    if (!b.name) return;
    const text = kind === "team"
      ? `Members: ${picked().map(m => m.name).join(", ")}\nScope: ${$("sqt_scope").options[$("sqt_scope").selectedIndex].text}\n${b.lead_brief}`
      : b.brief;
    btn.disabled = true;
    try { const r = await post("/api/squads/describe", { name: b.name, text, kind }); $("sqt_desc").value = r.description; preview(); }
    catch (e) { show($("sqt_err"), e.message); }
    btn.disabled = false;
  });

  if ($("sqt_save")) $("sqt_save").addEventListener("click", async () => {
    const b = formBody();
    show($("sqt_err"), "");
    show($("sqt_name_err"), b.name ? "" : t("名字不能为空"));
    if (!b.name) { $("sqt_name").focus(); return; }
    $("sqt_save").disabled = true;
    try {
      const r = await post(kind === "team" ? "/api/squads/teams" : "/api/squads/members", b);
      location.href = r.url;
    } catch (e) { show($("sqt_err"), e.message); $("sqt_save").disabled = false; }
  });

  if ($("sqt_delete")) $("sqt_delete").addEventListener("click", async () => {
    if (!await window.pmConfirm(kind === "team" ? t("删除这个小队？运行记录会保留。") : t("删除这个成员？"))) return;
    try {
      const r = await post(kind === "team" ? `/api/squads/teams/${root.dataset.id}/delete` : `/api/squads/members/${root.dataset.key}/delete`, {});
      location.href = r.url;
    } catch (e) { show($("sqt_err"), e.message); }
  });

  // -- run box on the editor page (team: run it; member: start a chat)
  if ($("sqt_run")) {
    const team = kind === "team";
    const url = team ? `/api/squads/teams/${root.dataset.id}` : `/api/squads/members/${root.dataset.key}/chat`;
    const body = extra => Object.assign(team ? { goal: $("sqt_goal").value } : { text: $("sqt_goal").value || "-", scope: $("sqt_chat_scope").value },
      { cap_usd: $("sqt_cap").value }, extra || {});
    let timer = null;
    const estimate = async () => {
      try { const r = await post(team ? `${url}/estimate` : url, body()); $("sqt_estimate").textContent = window.pmSquadCost ? window.pmSquadCost(r) : ""; }
      catch (_) { $("sqt_estimate").textContent = ""; }
    };
    document.querySelector(".sqt-runbox").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(estimate, 400); });
    estimate();
    $("sqt_run").addEventListener("click", async () => {
      show($("sqt_run_err"), "");
      if (!$("sqt_goal").value.trim()) { show($("sqt_run_err"), team ? t("请写下这次要小队做什么。") : t("请写下要交给小队的问题（最多 2000 字）。")); return; }
      $("sqt_run").disabled = true;
      try { const r = await post(team ? `${url}/start` : url, body({ confirm: true, text: $("sqt_goal").value })); location.href = r.url; }
      catch (e) { show($("sqt_run_err"), e.message); $("sqt_run").disabled = false; }
    });
  }
})();
