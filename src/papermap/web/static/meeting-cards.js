// Cards in the group chat: who takes part and with which model (the researcher confirms before anybody
// speaks), and a member who could not answer. Drawn again whenever the computer's record changes.
(() => {
  const t = window.t || (s => s);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const button = (text, run, cls) => { const b = el("button", cls || "ghost-btn", text); b.type = "button"; b.onclick = run; return b; };

  // room: { change(turn, op, data), options(), modelName(m), effortName(x), avatar(n), openModel(key), editable }
  function roster(id, card, room) {
    const box = el("section", "mr-card mr-roster"), open = card.status === "pending" && room.editable;
    const act = async (op, data, node) => { if (node) node.disabled = true; box.classList.add("busy"); await room.change(id, op, data); box.classList.remove("busy"); if (node) node.disabled = false; };
    const state = { confirmed: t("已确认"), replaced: t("已更新，见下方新名单"), declined: t("没有邀请"), pending: t("等你确认") }[card.status];
    const head = el("header"); head.append(el("b", "", card.opening ? (room.title || t("参会名单")) : t("想请一位新成员")), el("span", "mr-card-state", state)); box.append(head);
    if (card.status === "replaced") { box.classList.add("old"); return box; }
    const list = el("ul"), options = room.options();
    for (const m of card.members) {
      const li = el("li"), text = el("div"), name = el("strong", "", m.name);
      name.title = m.task; text.append(name);
      if (m.why) text.append(el("p", "", m.why));
      if (open && options) {
        const row = el("div", "mr-pick"), model = el("select"), effort = el("select");
        model.setAttribute("aria-label", m.name + " · " + t("模型")); effort.setAttribute("aria-label", m.name + " · " + t("推理强度"));
        model.append(...options.map(o => new Option(o.label, o.key))); model.value = m.model;
        const levels = options.find(o => o.key === m.model)?.efforts || [];
        effort.append(new Option(t("默认强度"), ""), ...levels.map(x => new Option(room.effortName(x), x))); effort.value = m.effort || ""; effort.hidden = !levels.length;
        model.onchange = () => act("model", { key: m.key, model: model.value, effort: "" }, model);
        effort.onchange = () => act("model", { key: m.key, model: m.model, effort: effort.value }, effort);
        row.append(model, effort); text.append(row);
      } else text.append(el("span", "mr-model", room.modelName(m)));
      li.append(room.avatar(m.face), text);
      if (open && card.opening && card.members.length > 1) { const x = button("×", () => act("remove", { key: m.key }, x), "icon-btn"); x.title = t("不请这一位"); x.setAttribute("aria-label", x.title + " · " + m.name); li.append(x); }
      list.append(li);
    }
    box.append(list);
    if (!open) return box;
    const foot = el("footer");
    if (card.opening) {
      const add = el("select", "mr-add"); add.setAttribute("aria-label", t("再请一位")); add.append(new Option("＋ " + t("再请一位"), ""));
      for (const p of room.people()) if (!card.members.some(m => m.key === p.key)) { const o = new Option(p.name, p.key); o.title = p.about; add.append(o); }
      add.onchange = () => add.value && act("add", { key: add.value }, add);
      const go = button(room.goText || t("开始会议"), () => act("start", {}, go), "mr-go"); go.type = "submit";
      foot.append(add, el("span", "grow"));
      if (room.canDecline) { const no = button(t("不用了"), () => act("decline", {}, no)); foot.append(no); }
      foot.append(go);
      box.append(foot, el("p", "mr-card-hint", room.hint || t("也可以直接打字调整，例如「再加一位做统计的」。确认前没有人发言。")));
    } else {
      const yes = button(t("请他加入"), () => act("start", {}, yes), "mr-go"), no = button(t("不用了"), () => act("decline", {}, no));
      yes.type = "submit"; foot.append(el("span", "grow"), no, yes); box.append(foot);
    }
    return box;
  }

  function failed(id, f, room) {
    const box = el("div", "mr-failed");
    if (f.detail) box.title = f.detail;
    if (f.done || !room.editable) return box;
    const again = button(t("重试"), async () => { again.disabled = true; await room.change(id, "retry", {}); again.disabled = false; }, "mr-chip");
    box.append(again, button(t("更换模型…"), () => room.openModel(f.key), "mr-chip"));
    return box;
  }

  // what a speech rests on: each source, how it was read, and the searches behind it
  const READ = { own: "正在读的这篇", pages: "看过原文", snippet: "看过原文片段", card: "只看了论文卡片", material: "会议资料", abstract: "仅依据摘要", title: "仅依据题目" };
  const WHERE = { library: "文献库", outside: "库外", paper: "论文" };
  const label = s => [t("正在读的这篇"), t("看过原文"), t("看过原文片段"), t("只看了论文卡片"), t("会议资料"), t("仅依据摘要"), t("仅依据题目"), t("文献库"), t("库外"), t("论文")] && t(s);
  window.pmMeetingLooking = l => l.where === "paper" ? t("正在读 {q}…").replace("{q}", l.query)
    : (l.where === "outside" ? t("正在查库外文献：{q}") : t("正在查文献库：{q}")).replace("{q}", l.query || "…");
  window.pmMeetingSources = (turn, room) => {
    const found = turn.sources || [], looked = turn.searched || [];
    if (!found.length && !looked.length) return null;
    const box = el("details", "mr-sources"), head = el("summary", "", found.length ? t("依据 {n} 篇文献").replace("{n}", found.length)
      : t("查过文献，没有找到可引用的支持"));
    if (!found.length) box.classList.add("none");
    box.append(head);
    const list = el("ul");
    for (const s of found) {
      const li = el("li"), text = el("div"), name = el(s.href ? "a" : "span", "", s.title || s.label);
      if (s.href) { name.href = s.href; if (/^https:/.test(s.href)) { name.target = "_blank"; name.rel = "noopener"; } }
      const pages = s.pages.length && !s.outside ? " p." + [...s.pages].sort((a, b) => a - b).join("、") : "";
      text.append(name, el("p", "", [s.label, s.journal].filter(Boolean).join(" · ")));
      const tags = el("p", "mr-tags");
      tags.append(el("span", s.outside ? "out" : "in", s.outside ? t("库外") : t("文献库")), el("span", "", label(READ[s.read] || READ.card) + pages));
      text.append(tags); li.append(text);
      if (s.outside && s.paper) { const a = el("a", "mr-have", t("已在库里")); a.href = "/paper/" + s.paper; li.append(a); }
      else if (s.outside && room.canCollect) {
        const b = button(t("收进试读区"), async () => {
          b.disabled = true;
          const r = await room.collect(Number(s.mark.slice(1)));
          if (!r) { b.disabled = false; return; }
          b.textContent = r.already ? t("已在库里") : t("已收进，正在找 PDF");
        }, "mr-chip");
        li.append(b);
      }
      list.append(li);
    }
    if (found.length) box.append(list);
    if (looked.length) box.append(el("p", "mr-looked", t("检索记录：") + looked.map(l => label(WHERE[l.where]) + "「" + (l.query || "…") + "」"
      + (l.failed ? t("没查成") : t("{n} 条").replace("{n}", l.found) + (l.missed?.length ? "，" + t("{s} 没连上").replace("{s}", l.missed.join("、")) : ""))).join("；")));
    return box;
  };

  window.pmMeetingCard = (id, card, room) => {
    const node = card.roster ? roster(id, card.roster, room) : failed(id, card.failed, room);
    node.dataset.card = id; node.dataset.sig = JSON.stringify([card.roster, card.failed]);
    return node;
  };
})();
