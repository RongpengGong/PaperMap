// Start a group chat from one message: the AI host gathers the members (meeting_talk.Talk.gather).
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
  try { title.value = sessionStorage.getItem(draft) || ""; } catch (e) { /* private mode */ }
  title.addEventListener("input", () => { try { sessionStorage.setItem(draft, title.value); } catch (e) { /* private mode */ } });
  title.addEventListener("keydown", e => {
    if (e.key !== "Enter" || e.isComposing || e.keyCode === 229 || e.shiftKey || e.altKey) return;
    let mode = "enter"; try { mode = localStorage.getItem("pm_chat_enter") || "enter"; } catch (_) { /* default */ }
    if (mode === "cmd" && !e.metaKey && !e.ctrlKey) return;
    e.preventDefault(); form.requestSubmit();
  });
  fetch("/api/meetings/models").then(r => { if (!r.ok) throw new Error(); return r.json(); }).then(rows => {
    chair.replaceChildren(...rows.map(m => new Option(m.label, m.key)));
    let last = ""; try { last = localStorage.getItem(kept); } catch (e) { /* default */ }
    if (rows.some(m => m.key === last)) chair.value = last;
    chair.disabled = send.disabled = !rows.length;
    say(rows.length ? "" : t("请先在电脑配置一个可用模型。"));
  }).catch(() => say(t("模型列表加载失败。")));
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const text = title.value.trim();
    if (!text || send.disabled) return;
    send.disabled = true; say(t("正在建立会议…"));
    try {
      const made = await post("/api/meetings", { title: text, space: paper ? "seminar" : "general", chair: chair.value, members: {}, flow: "chat", images: pics.list,
        policy: {}, materials: paper ? [{ kind: "paper", id: paper.dataset.id }] : [] });
      try { localStorage.setItem(kept, chair.value); sessionStorage.removeItem(draft); } catch (_) { /* private mode */ }
      location.assign(made.url);
    } catch (error) { say(error.message); send.disabled = false; }
  });
})();
