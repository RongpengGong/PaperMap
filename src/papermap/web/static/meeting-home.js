// One message starts a group chat (the AI host gathers the members, meeting_talk.Talk.gather) or a squad run.
(() => {
  const form = document.querySelector("#mr-start");
  if (!form) return;
  const t = window.t || (s => s), { post } = window.pmMeeting;
  const state = document.querySelector("#mr-start-state"), send = form.querySelector("[type=submit]");
  const { title, chair } = form.elements, kept = "pm_meeting_chair";
  let paper = form.querySelector(".mr-material");
  const say = text => { state.textContent = text; };
  paper?.querySelector("button").addEventListener("click", () => { paper.remove(); paper = null; });
  const pics = window.pmMeetingPictures(document.querySelector("#mr-tray"), title, form, document.querySelector("#mr-attach"));
  const draft = "pm-meeting-topic";
  try { title.value = title.dataset.topic || sessionStorage.getItem(draft) || ""; } catch (e) { /* private mode */ }
  title.addEventListener("input", () => { try { sessionStorage.setItem(draft, title.value); } catch (e) { /* private mode */ } });
  title.addEventListener("keydown", e => {
    if (e.key !== "Enter" || e.isComposing || e.keyCode === 229 || e.shiftKey || e.altKey) return;
    let mode = "enter"; try { mode = localStorage.getItem("pm_chat_enter") || "enter"; } catch (_) { /* default */ }
    if (mode === "cmd" && !e.metaKey && !e.ctrlKey) return;
    e.preventDefault(); form.requestSubmit();
  });
  // ---- a squad instead of a meeting: which one, what it may cost
  const ways = [...document.querySelectorAll('input[name="way"]')], pick = form.elements.squad, questions = form.querySelector(".mr-questions");
  const squad = () => ways.some(w => w.checked && w.value === "squad"), meetHint = title.placeholder;
  const asked = () => [...form.querySelectorAll('[name="question"]:checked')].map(x => +x.value);
  const team = () => /^\d+$/.test(pick.value);
  const order = () => ({ csrf: document.body.dataset.csrf, goal: title.value.trim(), cap_usd: form.elements.cap.value,
    ...(team() ? {} : { template: pick.value, question_ids: asked() }) });
  const call = async what => {
    const r = await fetch(team() ? `/api/squads/teams/${pick.value}/${what}` : `/api/squads/${what}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(order()) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(j.message || j.detail || t("请求失败"));
    return j;
  };
  let timer = null, turn = 0;
  const needsText = () => team() || pick.value === "review";
  async function estimate() {
    const mine = ++turn;
    if (pick.value === "check" && !asked().length) { say(t("请至少选择一个研究问题。")); return; }
    if (needsText() && !title.value.trim()) { say(""); return; }
    try { const j = await call("estimate"); if (mine === turn && squad()) say(window.pmSquadCost(j)); }
    catch (e) { if (mine === turn && squad()) say(e.message); }
  }
  const soon = () => { if (!squad()) return; clearTimeout(timer); timer = setTimeout(estimate, 500); };
  function draw() {
    const on = squad();
    document.querySelectorAll("[data-way]").forEach(x => { x.hidden = (x.dataset.way === "squad") !== on; });
    if (questions) questions.hidden = !on || pick.value !== "check";
    title.required = !on || needsText();
    title.placeholder = on ? title.dataset.squadHint : meetHint;
    document.querySelector("#mr-attach").hidden = on;  // a squad reads the library, not pictures
    document.querySelector("#mr-tray").hidden = on || !pics.list.length;
    const material = form.querySelector(".mr-material"); if (material) material.hidden = on;
    send.textContent = on ? t("交给小队") : t("开始会议");
    turn++; say(""); soon();
  }
  ways.forEach(w => w.addEventListener("change", draw));
  form.addEventListener("input", soon);
  pick.addEventListener("change", draw);
  if (new URLSearchParams(location.search).get("way") === "squad") { ways[1].checked = true; }
  draw();
  fetch("/api/meetings/models").then(r => { if (!r.ok) throw new Error(); return r.json(); }).then(rows => {
    chair.replaceChildren(...rows.map(m => new Option(m.label, m.key)));
    let last = ""; try { last = localStorage.getItem(kept); } catch (e) { /* default */ }
    if (rows.some(m => m.key === last)) chair.value = last;
    chair.disabled = send.disabled = !rows.length;
    if (squad()) { estimate(); return; }
    say(rows.length ? "" : t("请先在电脑配置一个可用模型。"));
  }).catch(() => say(t("模型列表加载失败。")));
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const text = title.value.trim();
    if (send.disabled) return;
    if (squad()) {
      if (needsText() && !text) return;
      if (pick.value === "check" && !asked().length) { say(t("请至少选择一个研究问题。")); return; }
      clearTimeout(timer); turn++; send.disabled = true; say(t("正在交给小队…"));
      try { const j = await call("start"); try { sessionStorage.removeItem(draft); } catch (_) { /* private mode */ } location.assign(j.url); }
      catch (error) { say(error.message); send.disabled = false; }
      return;
    }
    if (!text) return;
    send.disabled = true; say(t("正在建立会议…"));
    try {
      const made = await post("/api/meetings", { title: text, space: paper ? "seminar" : "general", chair: chair.value, members: {}, flow: "chat", images: pics.list,
        policy: {}, materials: paper ? [{ kind: "paper", id: paper.dataset.id }] : [] });
      try { localStorage.setItem(kept, chair.value); sessionStorage.removeItem(draft); } catch (_) { /* private mode */ }
      location.assign(made.url);
    } catch (error) { say(error.message); send.disabled = false; }
  });
})();
