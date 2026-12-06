"""The recap's four views (today / this week / this month / everything) shared by the desktop recap page and
the phone's first screen: what is waiting for the researcher (only things PaperMap knows about), what they
did in the period (grouped by research project), and summaries of their own notes. No model calls here;
the summary itself is ``takeaways.generate``.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .i18n import L
from .registry import Registry

SCOPES = ("today", "yesterday", "week", "month", "all")
MAX_DONE = 60


def span(scope: str, now: datetime | None = None) -> tuple[datetime, datetime]:
    """Local [start, end) of a scope; the current week and month run up to tomorrow."""
    from . import digest

    if scope not in SCOPES:
        raise ValueError("unknown scope")
    now = now or digest._local_now()  # noqa: SLF001
    today = now.date()
    end = digest._at(today + timedelta(days=1))  # noqa: SLF001
    if scope == "yesterday":
        return digest._at(today - timedelta(days=1)), digest._at(today)
    if scope == "today":
        return digest._at(today), end  # noqa: SLF001
    if scope == "week":
        return digest._at(today - timedelta(days=today.weekday())), end  # noqa: SLF001
    if scope == "month":
        return digest._at(today.replace(day=1)), end  # noqa: SLF001
    return digest._at(today.replace(year=2000, month=1, day=1)), end  # noqa: SLF001


def period_key(scope: str, now: datetime | None = None) -> str:
    """The label a saved summary carries: 2026-12-04, 2026-W49, 2026-12 (everything: the day it was written)."""
    from . import digest

    now = now or digest._local_now()  # noqa: SLF001
    if scope == "week":
        return digest.week_key(now.date())
    if scope == "month":
        return now.strftime("%Y-%m")
    return (now.date() - timedelta(days=1) if scope == "yesterday" else now.date()).isoformat()


# ------------------------------------------------------------------ projects
def project_index(registry: Registry) -> list[dict]:
    """Active projects with what makes a record belong to them: their papers, their questions, and the
    [[link]] targets (the project, its questions, its papers) a jot may carry."""
    from . import projects

    projects.ensure_schema(registry)
    out = []
    for p in projects.all_projects(registry):
        papers = set(projects.paper_ids(registry, p["id"]))
        questions = {int(q) for q in projects.links(registry, p["id"])["question"] if str(q).isdigit()}
        targets = {f"projects/{p['id']}"} | {f"questions/{q}" for q in questions}
        if papers:
            rows = registry.query(f"SELECT kb_path FROM papers WHERE id IN ({','.join('?' * len(papers))}) "
                                  "AND kb_path IS NOT NULL", tuple(papers))
            targets |= {r["kb_path"][:-3] for r in rows if r["kb_path"].endswith(".md")}
        out.append({"id": p["id"], "name": p["name"], "papers": papers, "questions": questions, "targets": targets})
    return out


def projects_for(index: list[dict], paper_id=None, question_id=None, text: str = "") -> list[int]:
    from .notelinks import _targets

    links = _targets(text) if text and "[[" in text else set()
    return [p["id"] for p in index
            if (paper_id is not None and paper_id in p["papers"])
            or (question_id is not None and question_id in p["questions"])
            or (links and links & p["targets"])]


def project_name(index: list[dict], pid) -> str:
    return next((p["name"] for p in index if p["id"] == pid), "")


# ------------------------------------------------------------------ waiting
def pending(registry: Registry) -> list[dict]:
    """Things PaperMap knows are waiting for the researcher; each opens where it is handled."""
    from . import gaps as gapmod, tracking, trial, updates as upd, versions
    from .mobile_inbox import review_total

    gapmod.ensure_schema(registry)
    versions.ensure_schema(registry)
    try:
        new = int(tracking.badge(registry))  # the same "worth reading" count as the sidebar badge
    except Exception:  # noqa: BLE001 - tracking tables may not exist yet
        new = 0
    cards, hits = upd.pending_count(registry), gapmod.new_count(registry)
    stale, checks = len(trial.stale(registry)), versions.open_count(registry)
    rest = max(0, review_total(registry) - cards - hits - stale - checks)
    row = registry.one("SELECT count(*) AS n FROM papers WHERE status='awaiting_pdf'")
    awaiting = int(row["n"]) if row else 0
    items = [
        ("new", new, L("{n} 篇值得一读的新文献"), "/tracking"),
        ("updates", cards, L("{n} 张更新卡待核对"), "/review"),
        ("gaps", hits, L("{n} 篇新论文可能回答了你的缺口"), "/review"),
        ("versions", checks, L("{n} 篇出了新版本，有摘录要核对"), "/review"),
        ("trial", stale, L("{n} 篇试读论文放了两周以上，收录还是丢掉"), "/?c=trial"),
        ("review", rest, L("{n} 项其他待审核"), "/review"),
        ("awaiting_pdf", awaiting, L("{n} 篇论文还缺 PDF"), "/?status=awaiting_pdf"),
    ]
    return [{"kind": k, "n": n, "text": t, "url": u} for k, n, t, u in items if n]


# ------------------------------------------------------------------ done
def done(config, registry: Registry, scope: str, project: int | None = None, now: datetime | None = None) -> dict:
    """What the researcher did in the period, one line per thing, grouped by project (a thing in two
    projects shows in both; things in none go to the last group)."""
    from . import digest
    from .evidence import anchor_path

    start, end = span(scope, now)
    act = digest.activity(config, registry, start, end)
    index = project_index(registry)
    items: list[dict] = []
    seen: set = set()

    def add(kind, text, url, extra="", paper=None, question=None, body="", at=""):
        key = (kind, url)
        if key in seen or not (text or "").strip():
            return
        seen.add(key)
        items.append({"kind": kind, "text": " ".join(str(text).split())[:160], "url": url, "extra": extra, "at": at or "",
                      "projects": projects_for(index, paper, question, body)})

    for x in act["excerpts"]:
        add("excerpt", x["quote"] or x["region_label"] or "", anchor_path(x),
            f"{digest._paper_label(x)} · p.{x['page'] + 1} · {x['question']}", x["paper_id"], x["question_id"],  # noqa: SLF001
            at=x["created_at"])
    for p in act["papers_read"]:
        add("finished" if p["finished"] else "read", p["title"] or "", f"/?id={p['id']}", digest._paper_label(p), p["id"])  # noqa: SLF001
    for n in act["notes"]:
        add("note", n["title"] or "", f"/?id={n['paper_id']}&tab=notes", n["label"], n["paper_id"])
    from . import notecards

    bodies = {j["id"]: j["body"] for j in notecards.list_jots(config.knowledge_dir)}
    from .takeaways import is_takeaways

    for j in act["jots"]:
        if is_takeaways(bodies.get(j["id"], "")):
            continue
        add("jot", j["title"] or "", f"/notes#jot-{j['id']}", j["created"][:10], body=bodies.get(j["id"], ""),
            at=j["created"])
    for a in act["annotations"]:
        if a["note"]:
            add("annotation", a["note"], f"/reader/{a['paper_id']}?page={a['page'] + 1}",
                f"{digest._paper_label(a)} · p.{a['page'] + 1}", a["paper_id"])  # noqa: SLF001
    for c in act["clips"]:
        add("clip", c["text"], f"/clips#clip-{c['id']}", "", c["paper_id"], body=c["note"] or "")
    for u in act["updates"]:
        add("update", u["user_text"] or u["headline"] or "", f"/evidence?question={u['question_id']}",
            f"{digest._paper_label(u)} · {u['question']}", u["paper_id"], u["question_id"], at=u["decided_at"])  # noqa: SLF001
    for g in act["gaps_closed"]:
        add("gap_closed", g["text"], f"/evidence?question={g['question_id']}", g["question"], question=g["question_id"])
    for q in act["judgments"]:
        add("judgment", q["title"], f"/evidence?question={q['id']}", "", question=q["id"], at=q["judgment_at"])
    for p in act["papers_added"]:
        add("added", p["title"] or "", f"/?id={p['id']}", digest._paper_label(p), p["id"])  # noqa: SLF001

    if project is not None:
        items = [i for i in items if project in i["projects"]]
    counts: dict[str, int] = {}
    for i in items:
        counts[i["kind"]] = counts.get(i["kind"], 0) + 1
    total = len(items)
    items = items[:MAX_DONE]
    groups = []
    if project is not None:
        groups = [{"project": project, "name": project_name(index, project), "items": items}] if items else []
    else:
        for p in index:
            mine = [i for i in items if p["id"] in i["projects"]]
            if mine:
                groups.append({"project": p["id"], "name": p["name"], "items": mine})
        other = [i for i in items if not i["projects"]]
        if other:
            groups.append({"project": None, "name": "", "items": other})
    return {"scope": scope, "counts": counts, "total": total, "groups": groups,
            "projects": [{"id": p["id"], "name": p["name"]} for p in index]}
