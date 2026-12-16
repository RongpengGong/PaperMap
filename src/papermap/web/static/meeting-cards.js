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
    const head = el("header"); head.append(el("b", "", card.opening ? t("参会名单") : t("想请一位新成员")), el("span", "mr-card-state", state)); box.append(head);
    if (card.status === "replaced") { box.classList.add("old"); return box; }
    const list = el("ul"), options = room.options();
    for (const m of card.members) {
      const li = el("li"), text = el("div"), name = el("strong", "", m.name);
      name.title = m.task; text.append(name);
      if (m.why) text.append(el("p", "", m.why));
      if (m.limited) text.append(el("p", "mr-limited", t("目前只能讨论，不能检索文献")));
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
      const go = button(t("开始会议"), () => act("start", {}, go), "mr-go"); go.type = "submit";
      foot.append(add, el("span", "grow"), go);
      box.append(foot, el("p", "mr-card-hint", t("也可以直接打字调整，例如「再加一位做统计的」。确认前没有人发言。")));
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

  window.pmMeetingCard = (id, card, room) => {
    const node = card.roster ? roster(id, card.roster, room) : failed(id, card.failed, room);
    node.dataset.card = id; node.dataset.sig = JSON.stringify([card.roster, card.failed]);
    return node;
  };
})();
