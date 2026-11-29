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
MIN_RECORDS = 1
MAX_RECORDS = 80
HEADINGS = ("## 今天的所得", "## Today's takeaways", "## Heutige Erkenntnisse")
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


def heading(config, day: date) -> str:
    lang = getattr(config, "content_language", "zh")
    head = {"en": "## Today's takeaways", "de": "## Heutige Erkenntnisse", "zh-TW": "## 今天的所得"}.get(lang, "## 今天的所得")
    return f"{head} · {day.isoformat()}"


def is_takeaways(body: str) -> bool:
    return body.lstrip().startswith(HEADINGS)


def records(config, registry: Registry, day: date | None = None) -> list[dict]:
    """What the researcher wrote or did on ``day`` (local time), each with a label and a link."""
    from . import digest
    from .evidence import anchor_path
    from .library import notes_path

    day = day or digest._local_now().date()  # noqa: SLF001
    start = digest._at(day)  # noqa: SLF001
    act = digest.activity(config, registry, start, start + timedelta(days=1))
    out: list[dict] = []
    word = _words(config)

    def add(kind: str, label: str, url: str, text: str) -> None:
        text = " ".join((text or "").split())
        if text and len(out) < MAX_RECORDS:
            out.append({"key": f"R{len(out) + 1}", "kind": kind, "label": label, "url": url, "text": text[:700]})

    stamp = day.isoformat()
    # note cards written today, in each paper's "My notes"
    for r in registry.query("SELECT id, title, first_author, year, kb_path FROM papers WHERE kb_path IS NOT NULL "
                            "AND status!='ignored'"):
        if r["kb_path"].count("/") < 2:
            continue
        path = notes_path(config.knowledge_dir, r["kb_path"])
        try:
            if not path.exists() or datetime.fromtimestamp(path.stat().st_mtime).date() < day:
                continue
        except OSError:
            continue
        for c in notecards.load(path)[1]:
            if c["created"][:10] == stamp:
                add("note", f"{_who(r)} · {word['note']}", f"/?id={r['id']}&tab=notes", f"note on '{r['title']}': {c['body']}")
    for j in notecards.list_jots(config.knowledge_dir):
        if (j["created"][:10] == stamp or j["updated"][:10] == stamp) and not is_takeaways(j["body"]):
            add("jot", f"{word['jot']} {notecards.when(j['created'])[11:16] or stamp}", f"/notes#jot-{j['id']}",
                f"jot: {j['body']}")
    for x in act["excerpts"]:
        where = f"p.{x['page'] + 1}"
        add("excerpt", f"{_who(x)} {where}", anchor_path(x),
            f"excerpt for question '{x['question']}' ({x['stance']}), {_who(x)} {where}: {x['quote'] or x['region_label']}"
            + (f" | my note: {x['note']}" if x["note"] else ""))
    for a in act["annotations"]:
        if a["note"]:
            add("annotation", f"{_who(a)} p.{a['page'] + 1}", f"/reader/{a['paper_id']}?page={a['page'] + 1}",
                f"annotation on '{a['title']}' p.{a['page'] + 1}: {a['text'] or ''} | my note: {a['note']}")
    for c in act["clips"]:
        add("clip", word["clip"], f"/clips#clip-{c['id']}", f"clipping: {c['text']}" + (f" | my note: {c['note']}" if c["note"] else ""))
    for p in act["papers_read"]:
        add("read", _who(p), f"/?id={p['id']}", f"{'finished reading' if p['finished'] else 'read'}: {p['title']}")
    return out


def system(config) -> str:
    from .i18n import prose_language

    return "\n".join([
        "You help a researcher close their working day. Below are the records of what they wrote and read today.",
        f"Write in {prose_language(config)}, as Markdown, two short parts:",
        "1. 3-8 bullets: what they got out of today (an insight, a decision, a connection between papers, a result "
        "worth remembering).",
        "2. A heading for open questions (in the same language), then 0-4 bullets with questions their own records "
        "leave open. Leave this part out if there are none.",
        "End every bullet with the record ids it rests on, e.g. [R3][R7]. Use ONLY the records; add no outside facts "
        "and do not judge what they should have done. Keep their own wording for ideas they wrote down.",
    ])


def estimate(config, recs: list[dict]) -> dict:
    from .llm import compute_cost

    if len(recs) < MIN_RECORDS:
        return {"calls": 0, "cost": 0.0, "records": len(recs)}
    tin = (len(system(config)) + sum(len(r["text"]) + 8 for r in recs)) // 3 + 50
    try:
        cost = compute_cost(config.effective_llm(), tin, 700)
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


def generate(config, llm, recs: list[dict]) -> dict:
    if len(recs) < MIN_RECORDS:
        raise ValueError("今天还没有笔记、随笔或摘录可以整理")
    lines = [f"[{r['key']}] {r['text']}" for r in recs]
    res = llm.chat_text(system(config), "RECORDS:\n" + "\n".join(lines), purpose=PURPOSE, max_tokens=1500)
    text, dropped = clean(res.raw, recs)
    if not text:
        raise ValueError("模型的整理没有指回任何一条记录，已丢弃。可以再试一次。")
    return {"text": text, "dropped": dropped, "model": res.model, "cost": res.cost_usd}


def save(config, text: str, day: date | None = None) -> dict:
    """Only on the researcher's click: the (edited) takeaways become one finished jot."""
    from . import digest

    day = day or digest._local_now().date()  # noqa: SLF001
    text = (text or "").strip()
    if not text:
        raise ValueError("内容是空的")
    if not is_takeaways(text):
        text = heading(config, day) + "\n\n" + text
    jot = notecards.add_jot(config.knowledge_dir, text)
    return jot
