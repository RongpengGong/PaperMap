"""Research projects (研究项目): a view over the library, created by the researcher.

A project moves nothing. It has a name and a goal, and gathers research questions, groups,
fields and individual papers; its papers are the union of those. Jots and notes join it by
linking ``[[projects/<id>|name]]``. A paper can belong to any number of projects, the same way it
can serve several research questions. Elsewhere a project is a scope ``p:<id>`` (Q&A, squads).
"""
from __future__ import annotations

from .registry import Registry, now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    goal TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',      -- active / archived
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS project_links (
    project_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                          -- question / collection / field / paper
    ref TEXT NOT NULL,                           -- question id, collection id, field slug, paper id
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, kind, ref)
);
"""
KINDS = ("question", "collection", "field", "paper")


def ensure_schema(registry: Registry) -> None:
    with registry._lock:  # noqa: SLF001
        registry.conn.executescript(SCHEMA)
        registry.conn.commit()


def _name(value) -> str:
    name = " ".join(str(value or "").split())
    if not name or len(name) > 120:
        raise ValueError("项目名称需要 1–120 个字符。")
    return name


def create(registry: Registry, name, goal="") -> int:
    ensure_schema(registry)
    name = _name(name)
    if registry.one("SELECT 1 FROM research_projects WHERE name=?", (name,)):
        raise ValueError("已经有同名的项目。")
    t = now_iso()
    cur = registry.execute("INSERT INTO research_projects(name, goal, created_at, updated_at) VALUES (?,?,?,?)",
                           (name, str(goal or "").strip()[:4000], t, t))
    return int(cur.lastrowid)


def get(registry: Registry, pid: int):
    ensure_schema(registry)
    return registry.one("SELECT * FROM research_projects WHERE id=?", (pid,))


def all_projects(registry: Registry, include_archived: bool = False) -> list[dict]:
    ensure_schema(registry)
    rows = registry.query("SELECT * FROM research_projects " + ("" if include_archived else "WHERE status='active' ")
                          + "ORDER BY status, updated_at DESC")
    out = []
    for r in rows:
        d = dict(r)
        d["papers"] = len(paper_ids(registry, r["id"]))
        d["questions"] = registry.one("SELECT count(*) AS n FROM project_links WHERE project_id=? AND kind='question'",
                                      (r["id"],))["n"]
        out.append(d)
    return out


def update(registry: Registry, pid: int, *, name=None, goal=None, status=None) -> None:
    p = get(registry, pid)
    if p is None:
        raise ValueError("这个项目不存在。")
    sets, params = [], []
    if name is not None:
        name = _name(name)
        if registry.one("SELECT 1 FROM research_projects WHERE name=? AND id!=?", (name, pid)):
            raise ValueError("已经有同名的项目。")
        sets.append("name=?"); params.append(name)  # noqa: E702
    if goal is not None:
        sets.append("goal=?"); params.append(str(goal).strip()[:4000])  # noqa: E702
    if status is not None:
        if status not in ("active", "archived"):
            raise ValueError("无效的状态。")
        sets.append("status=?"); params.append(status)  # noqa: E702
    if sets:
        registry.execute(f"UPDATE research_projects SET {', '.join(sets)}, updated_at=? WHERE id=?",
                         (*params, now_iso(), pid))


def delete(registry: Registry, pid: int) -> None:
    """Removes the project and its links only; questions, papers and jots stay as they are."""
    ensure_schema(registry)
    with registry._lock, registry.conn:  # noqa: SLF001
        registry.conn.execute("DELETE FROM project_links WHERE project_id=?", (pid,))
        registry.conn.execute("DELETE FROM research_projects WHERE id=?", (pid,))


def _valid_ref(registry: Registry, kind: str, ref: str) -> bool:
    if kind == "field":
        return registry.field_by_slug(ref) is not None
    if not ref.isdigit():
        return False
    n = int(ref)
    if kind == "question":
        return registry.one("SELECT 1 FROM evidence_questions WHERE id=? AND status='active'", (n,)) is not None
    if kind == "collection":
        return registry.one("SELECT 1 FROM collections WHERE id=?", (n,)) is not None
    return registry.one("SELECT 1 FROM papers WHERE id=? AND status!='ignored'", (n,)) is not None


def link(registry: Registry, pid: int, kind: str, ref, on: bool = True) -> None:
    if get(registry, pid) is None:
        raise ValueError("这个项目不存在。")
    if kind not in KINDS:
        raise ValueError("无效的类型。")
    ref = str(ref or "").strip()
    if on:
        if not _valid_ref(registry, kind, ref):
            raise ValueError("要加入的对象不存在。")
        registry.execute("INSERT OR IGNORE INTO project_links(project_id, kind, ref, created_at) VALUES (?,?,?,?)",
                         (pid, kind, ref, now_iso()))
    else:
        registry.execute("DELETE FROM project_links WHERE project_id=? AND kind=? AND ref=?", (pid, kind, ref))
    registry.execute("UPDATE research_projects SET updated_at=? WHERE id=?", (now_iso(), pid))


def links(registry: Registry, pid: int) -> dict[str, list[str]]:
    ensure_schema(registry)
    out: dict[str, list[str]] = {k: [] for k in KINDS}
    for r in registry.query("SELECT kind, ref FROM project_links WHERE project_id=? ORDER BY created_at", (pid,)):
        if r["kind"] in out:
            out[r["kind"]].append(r["ref"])
    return out


def paper_ids(registry: Registry, pid: int) -> list[int]:
    """Papers of a project: its own papers, those in its groups and fields, and those excerpted
    for its questions. Trial and deleted papers are left out."""
    lk = links(registry, pid)
    ids: set[int] = {int(x) for x in lk["paper"]}
    for c in lk["collection"]:
        sub = registry.collection_descendants(int(c))
        ids |= {r["paper_id"] for r in registry.query(
            f"SELECT DISTINCT paper_id FROM paper_collections WHERE collection_id IN ({','.join('?' * len(sub))})",
            tuple(sub))}
    for slug in lk["field"]:
        f = registry.field_by_slug(slug)
        if f is not None:
            ids |= {r["paper_id"] for r in registry.field_paper_rows(f["id"])}
    for q in lk["question"]:
        ids |= {r["paper_id"] for r in registry.query(
            "SELECT DISTINCT paper_id FROM evidence_entries WHERE question_id=? AND paper_id IS NOT NULL", (int(q),))}
    if not ids:
        return []
    rows = registry.query(f"SELECT id FROM papers WHERE id IN ({','.join('?' * len(ids))}) AND status!='ignored' "
                          "AND COALESCE(trial,0)=0", tuple(ids))
    return sorted(r["id"] for r in rows)


def projects_of_paper(registry: Registry, paper_id: int) -> list[dict]:
    ensure_schema(registry)
    return [{"id": p["id"], "name": p["name"]} for p in all_projects(registry)
            if paper_id in paper_ids(registry, p["id"])]


def overview(config, registry: Registry, pid: int) -> dict | None:
    """Everything the project page shows. No model calls."""
    from . import evidence, notelinks
    from . import gaps as gapmod

    p = get(registry, pid)
    if p is None:
        return None
    lk = links(registry, pid)
    questions = []
    for q in lk["question"]:
        row = registry.one("SELECT id, title, judgment, judgment_at FROM evidence_questions WHERE id=?", (int(q),))
        if row is None:
            continue
        counts = {r["stance"]: r["n"] for r in registry.query(
            "SELECT stance, count(*) AS n FROM evidence_entries WHERE question_id=? GROUP BY stance", (row["id"],))}
        open_gaps = [g for g in gapmod.for_question(registry, row["id"]) if g["status"] == "open"]
        questions.append({**dict(row), "supports": counts.get("supports", 0), "opposes": counts.get("opposes", 0),
                          "pending": sum(v for k, v in counts.items() if k not in ("supports", "opposes")),
                          "gaps": open_gaps})
    pids = paper_ids(registry, pid)
    papers = []
    if pids:
        papers = [dict(r) for r in registry.query(
            f"SELECT id, title, first_author, year, journal, read_status, starred FROM papers WHERE id IN "
            f"({','.join('?' * len(pids))}) ORDER BY COALESCE(year, 0) DESC, id DESC", tuple(pids))]
    recent = []
    if lk["question"]:
        recent = [dict(r) for r in registry.query(
            "SELECT e.id, e.question_id, e.paper_id, e.page, e.quote, e.region_label, e.stance, e.revision, e.rects_json, "
            "e.source, e.created_at, p.first_author, p.year, q.title AS question FROM evidence_entries e "
            "JOIN papers p ON p.id=e.paper_id JOIN evidence_questions q ON q.id=e.question_id "
            f"WHERE e.question_id IN ({','.join('?' * len(lk['question']))}) ORDER BY e.id DESC LIMIT 10",
            tuple(int(q) for q in lk["question"]))]
        for r in recent:
            r["url"] = evidence.anchor_path(r)
    targets = {f"projects/{pid}"} | {f"questions/{q}" for q in lk["question"]}
    groups = []
    for c in lk["collection"]:
        g = registry.one("SELECT id, name FROM collections WHERE id=?", (int(c),))
        if g:
            groups.append(dict(g))
    fields = [f for f in (registry.field_by_slug(s) for s in lk["field"]) if f is not None]
    own = []
    if lk["paper"]:
        own = [dict(r) for r in registry.query(
            f"SELECT id, title, first_author, year FROM papers WHERE id IN ({','.join('?' * len(lk['paper']))})",
            tuple(int(x) for x in lk["paper"]))]
    return {"project": dict(p), "questions": questions, "papers": papers, "recent": recent,
            "jots": notelinks.jots_linking(config.knowledge_dir, targets), "groups": groups, "fields": fields,
            "own_papers": own, "link_text": f"[[projects/{pid}|{p['name'].replace(']', '').replace('|', '/')}]]"}
