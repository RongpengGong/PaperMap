"""Today's takeaways (今天的所得): one click on the recap page gathers what the researcher wrote
today (note cards, jots, excerpts, annotations, clippings, papers read) and lets the model list
what they got out of it. Every bullet must point back to a record; the researcher previews and
edits the text, and only their click saves it, as a jot.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from . import notecards
from .registry import Registry

PURPOSE = "today_takeaways"
PURPOSES = {"yesterday": "yesterday_takeaways", "today": "today_takeaways", "week": "week_takeaways", "month": "month_takeaways", "all": "all_takeaways"}
MIN_RECORDS = 1
MAX_RECORDS = 80
LIMITS = {"yesterday": 80, "today": 80, "week": 100, "month": 120, "all": 150}
HEADS = {  # scope -> {language: heading}
    "yesterday": {"zh": "## 昨天的所得", "zh-TW": "## 昨天的所得", "en": "## Yesterday's takeaways", "de": "## Gestrige Erkenntnisse"},
    "today": {"zh": "## 今天的所得", "zh-TW": "## 今天的所得", "en": "## Today's takeaways", "de": "## Heutige Erkenntnisse"},
    "week": {"zh": "## 本周的所得", "zh-TW": "## 本週的所得", "en": "## This week's takeaways", "de": "## Erkenntnisse dieser Woche"},
    "month": {"zh": "## 本月的所得", "zh-TW": "## 本月的所得", "en": "## This month's takeaways", "de": "## Erkenntnisse dieses Monats"},
    "all": {"zh": "## 笔记总整理", "zh-TW": "## 筆記總整理", "en": "## All my notes, summarised", "de": "## Alle Notizen zusammengefasst"},
}
HEADINGS = tuple(h for by in HEADS.values() for h in by.values())
_MARK = re.compile(r"\[R(\d+)\]")


def _who(row) -> str:
    return f"{row['first_author'] or '?'} {row['year'] or ''}".strip()


def _words(config) -> dict:
    lang = getattr(config, "content_language", "zh")
    if lang == "en":
        return {"note": "note", "jot": "jot", "clip": "clipping"}
    if lang == "de":
        return {"note": "Notiz", "jot": "Notiz", "clip": "Ausschnitt"}
    if lang == "zh-TW":
        return {"note": "筆記", "jot": "隨筆", "clip": "收藏"}
    return {"note": "笔记", "jot": "随笔", "clip": "收藏"}


def heading(config, day: date | None = None, scope: str = "today", project_name: str = "",
            key: str = "") -> str:
    lang = getattr(config, "content_language", "zh")
    by = HEADS.get(scope, HEADS["today"])
    head = by.get(lang, by["zh"])
    if not key:
        from . import recap

        key = day.isoformat() if day else recap.period_key(scope)
    return f"{head} · {key}" + (f" · {project_name}" if project_name else "")


def is_takeaways(body: str) -> bool:
    return body.lstrip().startswith(HEADINGS)


def scope_of(body: str) -> str | None:
    first = body.lstrip()
    for scope, by in HEADS.items():
        if first.startswith(tuple(by.values())):
            return scope
    return None


def records(config, registry: Registry, day: date | None = None, scope: str = "today",
            project: int | None = None) -> list[dict]:
    """What the researcher wrote or did in the period (local time), each with a label and a link.
    With ``project``, only records that belong to that research project. The newest records are kept when
    there are more than the scope's limit."""
    from . import digest, recap
    from .evidence import anchor_path
    from .library import notes_path

    if day is not None:
        start = digest._at(day)  # noqa: SLF001
        end = start + timedelta(days=1)
    else:
        start, end = recap.span(scope)
    act = digest.activity(config, registry, start, end)
    index = recap.project_index(registry)
    names = {p["id"]: p["name"] for p in index}
    lo, hi = start.isoformat(), end.isoformat()
    raw: list[dict] = []
    word = _words(config)

    def add(kind: str, label: str, url: str, text: str, at: str = "", paper=None, question=None, body: str = "") -> None:
        text = " ".join((text or "").split())
        if not text:
            return
        mine = recap.projects_for(index, paper, question, body)
        if project is not None and project not in mine:
            return
        raw.append({"kind": kind, "label": label, "url": url, "text": text[:700], "at": at or "",
                    "projects": [names[p] for p in mine if p in names]})

    # note cards written in the period, in each paper's "My notes"
    for r in registry.query("SELECT id, title, first_author, year, kb_path FROM papers WHERE kb_path IS NOT NULL "
                            "AND status!='ignored'"):
        if r["kb_path"].count("/") < 2:
            continue
        path = notes_path(config.knowledge_dir, r["kb_path"])
        try:
            if not path.exists() or path.stat().st_mtime < start.timestamp():
                continue
        except OSError:
            continue
        for c in notecards.load(path)[1]:
            if lo[:19] <= c["created"][:19] < hi[:19]:
                add("note", f"{_who(r)} · {word['note']}", f"/?id={r['id']}&tab=notes",
                    f"note on '{r['title']}': {c['body']}", c["created"], r["id"], body=c["body"])
    for j in notecards.list_jots(config.knowledge_dir):
        if j["draft"] or is_takeaways(j["body"]):
            continue
        if lo[:19] <= j["created"][:19] < hi[:19] or lo[:19] <= j["updated"][:19] < hi[:19]:
            add("jot", f"{word['jot']} {notecards.when(j['created'])[:16]}", f"/notes#jot-{j['id']}",
                f"jot: {j['body']}", j["updated"], body=j["body"])
    for x in act["excerpts"]:
        where = f"p.{x['page'] + 1}"
        add("excerpt", f"{_who(x)} {where}", anchor_path(x),
            f"excerpt for question '{x['question']}' ({x['stance']}), {_who(x)} {where}: {x['quote'] or x['region_label']}"
            + (f" | my note: {x['note']}" if x["note"] else ""), x["created_at"], x["paper_id"], x["question_id"])
    for a in act["annotations"]:
        if a["note"]:
            add("annotation", f"{_who(a)} p.{a['page'] + 1}", f"/reader/{a['paper_id']}?page={a['page'] + 1}",
                f"annotation on '{a['title']}' p.{a['page'] + 1}: {a['text'] or ''} | my note: {a['note']}",
                paper=a["paper_id"])
    for c in act["clips"]:
        add("clip", word["clip"], f"/clips#clip-{c['id']}",
            f"clipping: {c['text']}" + (f" | my note: {c['note']}" if c["note"] else ""), paper=c["paper_id"],
            body=c["note"] or "")
    for p in act["papers_read"]:
        add("read", _who(p), f"/?id={p['id']}", f"{'finished reading' if p['finished'] else 'read'}: {p['title']}",
            p["read_at"] or "", p["id"])
    limit = LIMITS.get(scope, MAX_RECORDS) if day is None else MAX_RECORDS
    if len(raw) > limit:  # keep the newest; the order of what is kept stays as written
        keep = set(sorted(range(len(raw)), key=lambda i: raw[i]["at"], reverse=True)[:limit])
        raw = [r for i, r in enumerate(raw) if i in keep]
    out = []
    for r in raw:
        if r["projects"] and project is None:
            r["text"] = f"[project: {', '.join(r['projects'])}] {r['text']}"
        out.append({"key": f"R{len(out) + 1}", **r})
    return out


SPANS = {"yesterday": "yesterday", "today": "today", "week": "this week", "month": "this month", "all": "so far, across all their notes"}


def system(config, scope: str = "today", grouped: bool = False) -> str:
    from .i18n import prose_language

    span = SPANS.get(scope, "today")
    return "\n".join([
        f"You help a researcher look back on what they did {span}. Below are the records of what they wrote and read.",
        f"Write in {prose_language(config)}, as Markdown, two short parts:",
        f"1. {'3-8' if scope == 'today' else '4-12'} bullets: what they got out of it (an insight, a decision, a connection "
        "between papers, a result worth remembering).",
        "2. A heading for open questions (in the same language), then 0-4 bullets with questions their own records "
        "leave open. Leave this part out if there are none.",
        *(["Some records start with [project: …]. Put the bullets of part 1 under one ### heading per project, then "
           "a last heading (in the same language, e.g. 'Other') for records with no project."] if grouped else []),
        "End every bullet with the record ids it rests on, e.g. [R3][R7]. Use ONLY the records; add no outside facts "
        "and do not judge what they should have done. Keep their own wording for ideas they wrote down.",
    ])


def estimate(config, recs: list[dict], scope: str = "today") -> dict:
    from .llm import compute_cost

    if len(recs) < MIN_RECORDS:
        return {"calls": 0, "cost": 0.0, "records": len(recs)}
    tin = (len(system(config, scope, True)) + sum(len(r["text"]) + 8 for r in recs)) // 3 + 50
    try:
        cost = compute_cost(config.effective_llm(), tin, 700 if scope == "today" else 1500)
    except Exception:  # noqa: BLE001
        cost = 0.0
    return {"calls": 1, "cost": cost, "records": len(recs),
            "subscription": config.effective_llm().get("billing") == "subscription"}


def clean(text: str, recs: list[dict]) -> tuple[str, int]:
    """Drop markers that point at no record, then bullets left with none; markers become links."""
    by = {r["key"]: r for r in recs}
    text = _MARK.sub(lambda m: m.group(0) if f"R{m.group(1)}" in by else "", text or "")
    out, dropped = [], 0
    for line in text.splitlines():
        if re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", line) and not _MARK.search(line):
            dropped += 1
            continue
        out.append(line)
    body = "\n".join(out).strip()

    def link(m: re.Match) -> str:
        r = by[f"R{m.group(1)}"]
        return f"[{r['label']}]({r['url']})"

    body = re.sub(r"(?:\s*\[R\d+\])+", lambda g: " (" + "; ".join(link(m) for m in _MARK.finditer(g.group(0))) + ")", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip(), dropped


EMPTY = {"today": "今天还没有笔记、随笔或摘录可以整理", "week": "这周还没有笔记、随笔或摘录可以整理",
         "month": "这个月还没有笔记、随笔或摘录可以整理", "all": "还没有笔记、随笔或摘录可以整理"}


def generate(config, llm, recs: list[dict], scope: str = "today") -> dict:
    if len(recs) < MIN_RECORDS:
        raise ValueError(EMPTY.get(scope, EMPTY["today"]))
    lines = [f"[{r['key']}] {r['text']}" for r in recs]
    grouped = any(r.get("projects") for r in recs) and any(r["text"].startswith("[project: ") for r in recs)
    res = llm.chat_text(system(config, scope, grouped), "RECORDS:\n" + "\n".join(lines),
                        purpose=PURPOSES.get(scope, PURPOSE), max_tokens=1500 if scope == "today" else 3000)
    text, dropped = clean(res.raw, recs)
    if not text:
        raise ValueError("模型的整理没有指回任何一条记录，已丢弃。可以再试一次。")
    return {"text": text, "dropped": dropped, "model": res.model, "cost": res.cost_usd}


def save(config, text: str, day: date | None = None, scope: str = "today", project_name: str = "") -> dict:
    """Only on the researcher's click: the (edited) takeaways become one finished jot."""
    text = (text or "").strip()
    if not text:
        raise ValueError("内容是空的")
    if not is_takeaways(text):
        text = heading(config, day, scope, project_name) + "\n\n" + text
    jot = notecards.add_jot(config.knowledge_dir, text)
    return jot


def latest(config, scope: str, project_name: str = "") -> dict | None:
    """The newest saved summary of this scope (and project, when given) — what the phone's first screen shows."""
    for j in notecards.list_jots(config.knowledge_dir):  # newest first
        if j["draft"] or scope_of(j["body"]) != scope:
            continue
        first = j["body"].lstrip().split("\n", 1)[0]
        parts = [x.strip() for x in first.split(" · ")]
        name = " · ".join(parts[2:]) if len(parts) > 2 else ""
        if name != project_name:
            continue
        body = j["body"].lstrip().split("\n", 1)[1].strip() if "\n" in j["body"].lstrip() else ""
        return {"id": j["id"], "period": parts[1] if len(parts) > 1 else "", "project": name, "text": body,
                "created": j["created"], "url": f"/notes#jot-{j['id']}"}
    return None
