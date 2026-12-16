// A meeting as a group chat: bubbles, who is writing, the composer. The researcher only writes; which
// members answer is decided by the AI host on the computer (meeting_talk.py).
(() => {
  const root = document.querySelector("#meeting.mr");
  if (!root) return;
  const t = window.t || (s => s);
  const $ = s => root.querySelector(s);
  const { post, localTime } = window.pmMeeting;
  const api = "/api/meetings/" + root.dataset.id;
  const log = $("#meeting-log"), live = $("#mr-live"), status = $("#meeting-status");
  const input = $("#host-note"), form = $("#mr-form"), send = $("#mr-send"), compose = $(".mr-compose");
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  let after = Number(root.dataset.after) || 0, members = [], active = false, timer = 0, busy = false;

  const pill = el("button", "follow-pill", "↓ " + t("最新")); pill.type = "button"; pill.hidden = true;
  compose.prepend(pill);
  const follow = window.pmFollow($("#mr-scroll"), pill);

  /* ---------------------------------------------------------------- bubbles */
  const sources = [...root.querySelectorAll("#meeting-sources a[data-source-index]")];
  // 〔资料N〕 in an answer opens that source
  function linkSources(box) {
    if (!sources.length || !box) return;
    const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), nodes = [];
    while (walk.nextNode()) if (/〔资料\d+〕/.test(walk.currentNode.data) && !walk.currentNode.parentElement.closest("a")) nodes.push(walk.currentNode);
    for (const node of nodes) node.replaceWith(...node.data.split(/(〔资料\d+〕)/).map((text, i) => {
      const ref = i % 2 && sources[Number(text.slice(3, -1)) - 1];
      if (!ref) return text;
      const a = el("a", "", text); a.href = ref.href; a.title = ref.textContent;
      return a;
    }));
  }
  function message(turn) {
    const row = el("article", "mr-msg " + turn.look);
    row.dataset.id = turn.id || ""; row.dataset.who = turn.speaker; row.dataset.at = turn.created;
    const body = el("div", "mr-body"), text = el("div", "mr-text" + (turn.html ? " md" : ""));
    if (turn.look === "them" || turn.look === "host") {
      const face = el("span", "mr-ava", turn.look === "host" ? "✦" : turn.initial);
      face.style.setProperty("--hue", turn.hue); face.setAttribute("aria-hidden", "true");
      const who = el("div", "mr-who"), name = el("b", "", turn.speaker);
      name.style.setProperty("--hue", turn.hue); who.append(name);
      who.append(el("small", "", turn.model || ""));
      row.append(face); body.append(who);
    }
    if (turn.html) text.innerHTML = turn.html; else text.textContent = turn.text;
    body.append(text); row.append(body);
    return row;
  }
  // consecutive messages of one speaker form a block; a pause of five minutes shows the time
  function arrange(row) {
    let prev = row.previousElementSibling;
    if (prev?.classList.contains("mr-time")) prev = prev.previousElementSibling;
    const at = Date.parse(row.dataset.at), gap = prev ? at - Date.parse(prev.dataset.at) : Infinity;
    if (at && !(gap < 300000)) { row.before(el("div", "mr-time", localTime(row.dataset.at))); prev = null; }
    row.classList.toggle("cont", !!prev && !row.matches(".sys") && prev.className.split(" ")[1] === row.className.split(" ")[1] && prev.dataset.who === row.dataset.who);
    row.title = localTime(row.dataset.at);
  }
  for (const row of [...log.querySelectorAll(".mr-msg")]) { arrange(row); linkSources(row.querySelector(".mr-text")); }
  linkSources($("#summary-text"));

  /* ---------------------------------------------------------------- minutes */
  const saved = new Map();
  function minutes(turn, fresh) {
    saved.set(turn.id, turn);
    const versions = $("#summary-history");
    if (saved.size > 1) {
      versions.hidden = false;
      versions.querySelector("div").replaceChildren(...[...saved.values()].map(v => {
        const b = el("button", "ghost-btn", localTime(v.created) + " · " + v.text.slice(0, 60)); b.type = "button";
        b.onclick = () => { $("#manual-summary").value = v.text; $("#summary-editor").open = true; };
        return b;
      }));
    }
    if (!fresh) return;
    $("#summary-text").innerHTML = turn.html; linkSources($("#summary-text"));
    $("#mr-pin-state").textContent = t("已更新");
    if (!$("#summary-editor").open) $("#manual-summary").value = turn.text;
    $("#mr-pin").open = true;
  }
  $("#save-summary").onclick = async e => {
    e.target.disabled = true;
    try {
      const r = await post(api + "/turn", { action: "summary", text: $("#manual-summary").value, after });
      $("#summary-editor").open = false; say(""); if (r.turns) await refresh();
    } catch (error) { say(error.message); }
    finally { e.target.disabled = false; }
  };

  /* ---------------------------------------------------------------- live state */
  function say(text) { status.textContent = text; }
  function drawNow(now) {
    if (!now) { live.replaceChildren(); return; }
    let row = live.querySelector(".mr-msg");
    if (!row || row.dataset.who !== now.who || row.dataset.since !== now.since) {
      const look = now.key ? "them" : "host";
      row = message({ look, speaker: now.who, hue: now.hue, initial: now.who.slice(0, 1), model: "", created: now.since, html: " ", text: "" });
      row.dataset.since = now.since; row.classList.add("writing");
      row.querySelector(".mr-text").replaceChildren();
      row.querySelector(".mr-body").append(el("span", "mr-typing"));
      row.querySelector(".mr-typing").append(el("i"), el("i"), el("i"));
      live.replaceChildren(row);
    }
    row.querySelector(".mr-who small").textContent = now.html ? "" : now.key ? t("正在思考…") : t("正在判断接下来谁来回应…");
    window.pmPatchHtml(row.querySelector(".mr-text"), now.html || "");
  }
  function setActive(on) {
    active = on;
    const go = $("[data-talk=nudge]"), stop = $("[data-talk=pause]");
    if (go) go.classList.toggle("off", on);
    if (stop) stop.hidden = !on;
  }
  function showMembers(rows, pairs) {
    members = pairs.map(([key, name]) => ({ key, name }));
    $("#attendees").textContent = members.map(m => m.name).join("、");
    $("#mr-count").textContent = t("{n} 位成员").replace("{n}", members.length);
    const list = $("#room-assignments"), sig = JSON.stringify(rows || []);
    if (!rows || list.dataset.sig === sig) return;
    list.dataset.sig = sig;
    list.replaceChildren(...rows.map(m => { const li = el("li"); li.append(el("strong", "", m.name), el("p", "", m.task)); return li; }));
    const pick = $("#speaker");
    if (pick) { const was = pick.value; pick.replaceChildren(...members.map(m => new Option(m.name, m.key))); if (members.some(m => m.key === was)) pick.value = was; }
  }
  function showBranches(rows) {
    const tree = $("#meeting-branches"), sig = JSON.stringify(rows || []);
    if (!tree || !rows || tree.dataset.version === sig) return;
    tree.dataset.version = sig;
    tree.replaceChildren(...rows.map(child => {
      const p = el("p"), a = el("a", "", child.title);
      a.href = "/meetings/" + child.id; p.style.paddingLeft = (child.depth - 1) * 12 + "px";
      p.append(a, " · " + t(child.closed ? "已结束" : "进行中")); return p;
    }));
  }

  let cursor = 0;  // from 0 once, to collect the earlier versions of the minutes
  async function refresh() {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch(api + "/updates?after=" + cursor);
      if (!response.ok) return;
      const data = await response.json();
      if (data.closed && root.dataset.closed === "0" && !$("#summary-editor").open && !input?.value.trim()) { location.reload(); return; }
      for (const turn of data.turns) {
        cursor = turn.id;
        const fresh = turn.id > after;
        if (fresh) after = turn.id;
        if (turn.kind === "summary") { minutes(turn, fresh); continue; }
        if (!fresh) continue;
        const row = message(turn);
        // the finished message takes the place of the one being written, without a second entrance
        const writing = live.querySelector(".mr-msg");
        if (writing && writing.dataset.who === turn.speaker) live.replaceChildren(); else if (turn.look !== "me") row.classList.add("pm-enter");
        log.append(row); arrange(row); linkSources(row.querySelector(".mr-text"));
        const listed = root.querySelector(".mr-chat.on small");
        if (listed && turn.look !== "sys") listed.textContent = (turn.look === "me" ? "" : turn.speaker + "：") + row.querySelector(".mr-text").textContent.replace(/\s+/g, " ").trim().slice(0, 60);
      }
      showMembers(data.assignments, data.members); showBranches(data.branches);
      setActive(data.active); drawNow(data.now);
      if (data.processing || status.dataset.phone) { say(t(data.processing || "")); status.dataset.phone = data.processing ? "1" : ""; }
      follow.grew();
    } finally { busy = false; }
  }
  function loop() {
    clearTimeout(timer);
    timer = setTimeout(async () => { if (!document.hidden) await refresh().catch(() => {}); loop(); }, active ? 700 : 3000);
  }
  follow.bottom();
  refresh().catch(() => {}).finally(() => { follow.grew(); loop(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh().catch(() => {}); });

  /* ---------------------------------------------------------------- writing */
  async function act(action, body = {}) {
    await post(api + "/turn", { action, after, ...body });
    say(""); active = action !== "pause";
    await refresh(); loop();
  }
  const grow = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight + 2, 180) + "px"; };
  const draftKey = "pm-meeting-say:" + root.dataset.id;
  if (form) {
    try { input.value = sessionStorage.getItem(draftKey) || ""; } catch (e) { /* private mode */ }
    grow();
    form.addEventListener("submit", async e => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text || send.disabled) return;
      send.disabled = true; menu.hidden = true;
      try {
        await post(api + "/turn", { action: "say", text, after });
        if (input.value.trim() === text) { input.value = ""; grow(); }
        try { sessionStorage.removeItem(draftKey); } catch (_) { /* private mode */ }
        say(""); follow.bottom(); active = true;
        await refresh(); follow.bottom(); loop();
      } catch (error) { say(error.message); }
      finally { send.disabled = false; input.focus(); }
    });
    input.addEventListener("input", () => { grow(); suggest(); try { sessionStorage.setItem(draftKey, input.value); } catch (e) { /* private mode */ } });
    input.addEventListener("keydown", e => {
      if (e.isComposing || e.keyCode === 229) return;
      if (!menu.hidden) {
        const rows = [...menu.children], i = rows.findIndex(r => r.classList.contains("on"));
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); rows[i].classList.remove("on"); rows[(i + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length].classList.add("on"); return; }
        if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); rows[i].click(); return; }
        if (e.key === "Escape") { e.preventDefault(); menu.hidden = true; return; }
      }
      if (e.key !== "Enter") return;
      let mode = "enter"; try { mode = localStorage.getItem("pm_chat_enter") || "enter"; } catch (_) { /* default */ }
      const cmd = e.metaKey || e.ctrlKey;
      if (cmd || mode !== "cmd" && !e.shiftKey && !e.altKey) { e.preventDefault(); form.requestSubmit(); }
    });
  }
  // "@" offers the members
  const menu = $("#mr-at");
  function suggest() {
    const upto = input.value.slice(0, input.selectionStart), hit = /@([^\s@]*)$/.exec(upto);
    const rows = hit ? [...members, { name: t("所有人") }].filter(m => m.name.toLowerCase().includes(hit[1].toLowerCase())) : [];
    menu.hidden = !rows.length;
    menu.replaceChildren(...rows.map((m, i) => {
      const b = el("button", i ? "" : "on", m.name); b.type = "button"; b.setAttribute("role", "option");
      b.onmousedown = e => e.preventDefault();
      b.onclick = () => {
        const start = upto.length - hit[0].length, name = "@" + m.name + " ";
        input.setRangeText(name, start, input.selectionStart, "end"); menu.hidden = true; input.focus(); grow();
      };
      return b;
    }));
  }
  input?.addEventListener("blur", () => setTimeout(() => { if (menu) menu.hidden = true; }, 150));

  for (const btn of root.querySelectorAll("[data-talk]")) btn.addEventListener("click", async () => {
    const action = btn.dataset.talk;
    if (action === "conclude" && !await window.pmConfirm(t("让主持写好会议纪要并结束会议？全部发言会保留。"))) return;
    btn.disabled = true;
    try { await act(action); } catch (error) { say(error.message); } finally { btn.disabled = false; }
  });

  /* ---------------------------------------------------------------- a meeting run by a phone */
  for (const btn of root.querySelectorAll("[data-op]")) btn.addEventListener("click", async () => {
    const action = btn.dataset.op;
    if (action === "close" && !await window.pmConfirm(t("结束本次会议并保留全部发言？"))) return;
    btn.disabled = true;
    try {
      const r = await post(api + "/turn", { action, key: $("#speaker").value, after });
      if (r.closed) { location.reload(); return; }
      if (r.queued) say(t("等待承办手机打开会议室处理"));
      await refresh();
    } catch (error) { say(error.message); } finally { btn.disabled = false; }
  });

  /* ---------------------------------------------------------------- info panel */
  const info = $("#mr-info"), infoBtn = $("#mr-info-btn");
  window.pmMeetingInfo = on => {
    info.hidden = !on; infoBtn.setAttribute("aria-expanded", String(on));
    try { sessionStorage.setItem("pm_meeting_info", on ? "1" : ""); } catch (e) { /* private mode */ }
  };
  infoBtn.onclick = () => window.pmMeetingInfo(info.hidden);
  $("#mr-info-close").onclick = () => window.pmMeetingInfo(false);
  try { if (sessionStorage.getItem("pm_meeting_info") === "1" && innerWidth > 1000) window.pmMeetingInfo(true); } catch (e) { /* closed */ }
})();
