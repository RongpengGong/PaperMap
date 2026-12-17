"""Turn one instruction into reads, a navigation and/or an operation sheet (CLAUDE.md §21)."""
from __future__ import annotations

import json
import re
from datetime import datetime

from .. import i18n
from . import batches
from .core import COMMANDS, CmdError, Ctx, catalog

MAX_ROUNDS = 6
OBS_BUDGET = 45000

# Words that make a message an instruction to the software rather than a question about a paper.
COMMAND_WORDS = re.compile(
    r"(^|[，,。.\s])(把|将|给|帮我|请把|标|标成|标为|设为|加星|星标|取消|去掉|加入|加到|加进|放进|移到|移出|挪到|"
    r"移回|打开|跳到|切换|列出|统计|找出|找到|搜|筛选|筛出|只看|整理|清理|收录|丢掉|删除|删掉|恢复|导出|新建|创建|"
    r"建一个|改成|改为|改名|重命名|合并|翻译|重新生成|重新分类|关注|订阅|运行|启动|停止|撤销|记一条|存成|存进|"
    r"高亮|收藏|提醒|备份|下载|多少篇|几篇|哪些.*(论文|文献)|有没有.*(论文|文献))|"
    r"^\s*(open|show|list|find|count|mark|star|unstar|add|move|remove|delete|restore|export|create|rename|merge|"
    r"translate|regenerate|follow|run|stop|undo|tag|untag|highlight|save|clean up|tidy)\b", re.I)


def looks_like_command(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 1500:
        return False
    if re.search(r"(为什么|怎么理解|是什么意思|解释|意味着|结论是|作者|这篇.*(说|讲|发现)|why|what does|explain|meaning)", t, re.I) \
            and not re.search(r"(打开|跳到|标|加入|列出|找出|open|list|mark)", t, re.I):
        return False
    return bool(COMMAND_WORDS.search(t))


def system(ctx: Ctx) -> str:
    lang = i18n.prose_language(ctx.config)
    return f"""You operate PaperMap, a researcher's local literature app, on the researcher's instruction.
You never change anything yourself: you look things up with READ commands, and anything that changes the
library goes into an operation sheet ("plan") that the researcher runs with one click (and can undo).

Reply with ONE JSON object:
{{"read": [{{"cmd": "...", "args": {{...}}}}],      // look-ups to run now; their results come back to you
  "open": {{"cmd": "...", "args": {{...}}}} | null,  // one navigation (open_* / export_* / ui)
  "plan": [{{"cmd": "...", "args": {{...}}}}],       // changes for the sheet (CHANGE / COSTLY / PROPOSE)
  "summary": "one short line naming what the sheet does",
  "reply": "Markdown for the researcher",
  "ask": "a clarifying question, when the instruction is ambiguous",
  "question": false,                              // true = not an instruction: a question about content
  "preview_only": false}}                         // true when they say: only show me, don't change yet

Rules:
- Ids come only from command results or the context below. Never invent a paper, group, project or question id.
- First READ what you need (e.g. list_papers to get the P# ids), then answer in a later round. Put "read" alone
  when you still need results; give reply/plan/open/ask when you are done. At most {MAX_ROUNDS} rounds.
- Change commands accept where:{{filters}} instead of paper_ids; prefer it for "all papers that …".
- When the instruction is a question about science or a paper's content (not about using the app), return
  {{"question": true}} and nothing else: the normal chat will answer it.
- When two things match a name (two projects called X), ask instead of guessing.
- Turn time words (last week, this month, since March) into dates and say which dates you used in "reply".
- One sheet may hold several steps (up to 20) to do a whole workflow. Never claim a change is done: say what
  the sheet will do. The reply is short: what you found, what the sheet does, anything skipped and why.
- Excerpts and highlights need the sentence copied verbatim from read_pages / find_in_paper.
- Never touch: API keys or accounts, settings other than appearance, backups, emptying the trash, plugins,
  MCP tokens, phone pairing, the researcher's own notes (only add new jots or note cards), the workbench.
  Say so if asked.
- Write "reply" and "ask" in {lang}. Command names and arguments stay in English.

Whole workflows in one sentence (read first, then one sheet with several steps):
- "tidy up this week's imports": list_papers added_since=week → suggest a group or project per topic (list_labels),
  set_purpose toread for the ones never opened.
- "clean up the trial area": list_papers area=trial with opened / notes / excerpts info (paper_info for a few) →
  trial_keep for papers with excerpts, notes or reading; trial_drop only for never-opened ones, and say which.
- "prepare next week's group meeting": recap scope=week → open_page digest (the meeting outline is made there) and
  list the update cards and excerpts still to check.
- "what is this question still missing": question_evidence → search_library with the gap terms → add_gap proposals
  and the passages worth reading first.
- "read this paper thoroughly": open_reader → run_skill (costly) → find_in_paper for the claims that touch
  list_questions → add_excerpt proposals with verbatim sentences.
- "save this as a button" → save_command; "from now on, whenever …" → create_rule.

Commands:
{catalog(ctx.remote)}"""


def context(ctx: Ctx, history: list[dict], pending: dict | None) -> str:
    reg = ctx.registry
    page = ctx.page
    lines = [f"Today: {datetime.now().strftime('%Y-%m-%d %A')}",
             f"Window: {page.get('path') or '/'} — {page.get('title') or ''}"]
    if page.get("paper_id"):
        p = reg.get_paper(int(page["paper_id"]))
        if p:
            lines.append(f"Open paper: P{p['id']} · {p['first_author'] or ''} {p['year'] or ''} · {(p['title'] or '')[:160]}"
                         + (" (trial area)" if p["trial"] else ""))
    sel = [int(x) for x in page.get("selected") or [] if str(x).isdigit()][:200]
    if sel:
        rows = {r["id"]: r for r in reg.query(f"SELECT id, first_author, year, title FROM papers WHERE id IN ({','.join('?' * len(sel))})", tuple(sel))}
        lines.append(f"Selected in the list ({len(sel)}): " + "; ".join(
            f"P{i} {rows[i]['first_author'] or ''} {rows[i]['year'] or ''} {(rows[i]['title'] or '')[:60]}" for i in sel[:30] if i in rows))
    if page.get("list_c"):
        lines.append(f"List shown: c={page['list_c']}")
    if pending:
        lines.append(f"The researcher has an unrun sheet #{pending['id']} from before: " + "; ".join(
            f"{i + 1}. {s['cmd']} {json.dumps(s['args'], ensure_ascii=False)[:200]}" for i, s in enumerate(pending["steps"]))
            + " — if they ask to change it, make a new plan (the old one is withdrawn).")
    if history:
        lines.append("Recent conversation:\n" + "\n".join(f"{m['role']}: {str(m.get('content') or '')[:400]}" for m in history[-6:]))
    try:
        lines.append("Recent sheets:\n" + batches.describe_recent(ctx, 3))
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(lines)


def _valid(data: dict) -> list[str]:
    bad = []
    for key in ("read", "plan"):
        v = data.get(key)
        if v is not None and not isinstance(v, list):
            bad.append(f"'{key}' must be a list")
        for st in v or []:
            if not isinstance(st, dict) or not isinstance(st.get("cmd"), str):
                bad.append(f"each '{key}' item needs a 'cmd'")
            elif st["cmd"] not in COMMANDS:
                bad.append(f"unknown command '{st['cmd']}'")
    o = data.get("open")
    if o and (not isinstance(o, dict) or COMMANDS.get(o.get("cmd", ""), None) is None
              or COMMANDS[o["cmd"]].level != "open"):
        bad.append("'open' must be one open_* / export_* / ui command")
    if not any(data.get(k) for k in ("read", "plan", "open", "reply", "ask", "question")):
        bad.append("the answer is empty")
    return bad


def plan(ctx: Ctx, llm, text: str, *, eff: dict | None = None, history: list[dict] | None = None,
         pending: dict | None = None, store: str = "", force: bool = False, background: str = "",
         only: set[str] | None = None) -> dict:
    """Run the read/plan loop. Returns {question} | {reply, ask?, open?, sheet?, reads, cost}."""
    sys_prompt = system(ctx)

    def check(data: dict) -> list[str]:
        outside = {st["cmd"] for st in data.get("plan") or [] if isinstance(st, dict) and isinstance(st.get("cmd"), str)} - only if only and isinstance(data.get("plan"), list) else ()
        return _valid(data) + [f"'{c}' may not be used here; allowed in 'plan': {', '.join(sorted(only))}" for c in sorted(outside)]

    convo = context(ctx, history or [], pending) + (f"\n\n{background}" if background else "") + f"\n\nInstruction: {text}"
    reads: list[str] = []
    cost = 0.0
    budget = OBS_BUDGET
    for rnd in range(MAX_ROUNDS):
        last = rnd == MAX_ROUNDS - 1
        prompt = convo + ("\n\n(Last round: answer now, no more reads.)" if last else "")
        res = llm.chat_json(sys_prompt, prompt, check, "assistant", eff=eff, max_tokens=4096)
        cost += res.cost_usd if hasattr(res, "cost_usd") else 0
        data = res.data
        if data.get("question") and not force and not data.get("plan") and not data.get("open"):
            return {"question": True, "cost": cost}
        if data.get("read") and not last and not (data.get("plan") or data.get("reply") or data.get("ask")):
            obs = []
            for st in data["read"][:8]:
                cmd = COMMANDS[st["cmd"]]
                if cmd.level != "read":
                    obs.append(f"{st['cmd']}: ERROR — not a READ command; put it in 'plan' or 'open'")
                    continue
                try:
                    out = cmd.run(ctx, dict(st.get("args") or {}))
                except CmdError as exc:
                    out = f"ERROR: {exc}"
                except Exception as exc:  # noqa: BLE001
                    out = f"ERROR: {type(exc).__name__}: {str(exc)[:200]}"
                reads.append(st["cmd"])
                out = str(out)
                take = out[:max(1500, min(len(out), budget // 2))]
                budget -= len(take)
                obs.append(f"### {st['cmd']}({json.dumps(st.get('args') or {}, ensure_ascii=False)[:300]})\n{take}")
            convo += f"\n\nRound {rnd + 1} results:\n" + "\n\n".join(obs)
            continue
        result: dict = {"reply": str(data.get("reply") or ""), "reads": reads, "cost": cost}
        if data.get("ask"):
            result["ask"] = str(data["ask"])
            result["reply"] = (result["reply"] + "\n\n" if result["reply"] else "") + result["ask"]
        if data.get("open"):
            o = data["open"]
            try:
                result["open"] = COMMANDS[o["cmd"]].run(ctx, dict(o.get("args") or {}))
            except CmdError as exc:
                if not last:
                    convo += f"\n\nThe open command failed: {exc}. Correct it."
                    continue
                result["reply"] += f"\n\n({exc})"
        if data.get("plan") and not data.get("ask"):
            sheet, problems = batches.make(ctx, text, data["plan"], str(data.get("summary") or ""), store=store,
                                           preview_only=bool(data.get("preview_only")))
            if problems:
                if not last:
                    convo += "\n\nThe plan was refused:\n- " + "\n- ".join(problems) + "\nFix the steps (read more if needed) and answer again."
                    continue
                result["reply"] += "\n\n" + "\n".join(f"- {p}" for p in problems)
            else:
                result["sheet"] = sheet
                if pending and pending.get("id") != sheet["id"]:
                    batches.cancel(ctx.registry, pending["id"])
        return result
    return {"reply": ctx.tr("这个指令我没能在几轮查找内完成，请说得更具体一些。"), "reads": reads, "cost": cost}
