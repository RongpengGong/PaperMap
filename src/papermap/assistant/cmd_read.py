"""READ commands: look things up for the model. Nothing changes."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .core import CmdError, Ctx, as_bool, as_int, as_str, command, paper_ids, paper_line, who

LIMIT = 12000


def _cap(text: str, limit: int = LIMIT) -> str:
    return text if len(text) <= limit else text[:limit] + "\n… (cut)"


def _squad(ctx: Ctx, name: str, args: dict) -> str:
    """The squad's read tools already do this well; reuse them (they read the whole library)."""
    from ..squad import tools as st

    try:
        return st.TOOLS[name].fn(st.Ctx(ctx.pipeline, 0, member="assistant"), args)
    except st.ToolError as exc:
        raise CmdError(str(exc)) from exc


def _since(text: str) -> str | None:
    """'2026-12-01', '7d', '2w', 'today', 'this week', 'this month' → ISO cutoff."""
    t = (text or "").strip().lower()
    if not t:
        return None
    now = datetime.now(timezone.utc)
    if t in ("today", "今天"):
        return now.replace(hour=0, minute=0, second=0).isoformat(timespec="seconds")
    if t in ("week", "this week", "本周", "这周"):
        d = now - timedelta(days=now.weekday())
        return d.replace(hour=0, minute=0, second=0).isoformat(timespec="seconds")
    if t in ("month", "this month", "本月", "这个月"):
        return now.replace(day=1, hour=0, minute=0, second=0).isoformat(timespec="seconds")
    m = re.fullmatch(r"(\d+)\s*([dwm])", t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return (now - timedelta(days=n * {"d": 1, "w": 7, "m": 30}[unit])).isoformat(timespec="seconds")
    if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", t):
        return t if len(t) == 10 else t + "-01"
    raise CmdError(f"cannot read the date '{text}' (use YYYY-MM-DD, 7d, 2w, today, this week, this month)")


def find_ids(ctx: Ctx, args: dict) -> tuple[list[int], int]:
    """The filter shared by list_papers and the change commands' 'where' argument."""
    from .. import qa

    reg = ctx.registry
    where, params = [], []
    status = as_str(args, "status", required=False, limit=40)
    if status == "deleted":
        where.append("status='ignored'")
    else:
        where.append("status!='ignored'")
        if status:
            where.append("status=?")
            params.append(status)
    area = as_str(args, "area", required=False, limit=20) or "library"
    if status != "deleted":
        if area == "library":
            where.append("trial=0")
        elif area == "trial":
            where.append("trial=1")
    for key, col in (("starred", "starred"),):
        if key in args and args[key] is not None:
            where.append(f"{col}=?")
            params.append(1 if as_bool(args, key) else 0)
    rs = as_str(args, "read_status", required=False, limit=20)
    if rs:
        where.append("COALESCE(read_status,'unread')=?")
        params.append(rs)
    q = as_str(args, "q", required=False, limit=200)
    if q:
        like = f"%{q}%"
        where.append("(title LIKE ? OR first_author LIKE ? OR journal LIKE ? OR doi LIKE ? OR authors_json LIKE ?)")
        params += [like] * 5
    j = as_str(args, "journal", required=False, limit=120)
    if j:
        where.append("journal LIKE ?")
        params.append(f"%{j}%")
    if args.get("year_from"):
        where.append("year>=?")
        params.append(as_int(args, "year_from"))
    if args.get("year_to"):
        where.append("year<=?")
        params.append(as_int(args, "year_to"))
    for key, op in (("added_since", ">="), ("added_before", "<")):
        cut = _since(as_str(args, key, required=False, limit=30))
        if cut:
            where.append(f"created_at {op} ?")
            params.append(cut)
    if as_str(args, "opened", required=False, limit=5) in ("no", "false", "0"):
        where.append("COALESCE(read_status,'unread')='unread' AND reading_at IS NULL")
    for key, prefix in (("collection_id", "c:"), ("field", "f:"), ("purpose", "u:"), ("project_id", "p:")):
        v = args.get(key)
        if v not in (None, ""):
            if key == "field":
                f = reg.field_by_slug(str(v)) or reg.one("SELECT * FROM fields WHERE name_zh=? OR name_en=?", (v, v))
                if f is None:
                    raise CmdError(f"no field '{v}' (use list_labels kind=fields)")
                v = f["slug"]
            if key == "collection_id" and not str(v).isdigit():
                c = reg.one("SELECT id FROM collections WHERE name=?", (str(v),))
                if c is None:
                    raise CmdError(f"no group named '{v}'")
                v = c["id"]
            ids = qa.scope_paper_ids(reg, f"{prefix}{v}") or [-1]
            where.append(f"id IN ({','.join('?' * len(ids))})")
            params += ids
    if args.get("ids"):
        ids = paper_ids(ctx, {"paper_ids": args["ids"]}, deleted=True)
        where.append(f"id IN ({','.join('?' * len(ids))})")
        params += ids
    sort = {"added": "created_at DESC", "year": "year DESC, id DESC", "title": "title COLLATE NOCASE",
            "read": "reading_at DESC"}.get(as_str(args, "sort", required=False, limit=20) or "added", "created_at DESC")
    sql = " AND ".join(where)
    total = reg.one(f"SELECT count(*) AS n FROM papers WHERE {sql}", tuple(params))["n"]
    limit = as_int(args, "limit", 2000, 1, 5000)
    rows = reg.query(f"SELECT id FROM papers WHERE {sql} ORDER BY {sort} LIMIT ?", (*params, limit))
    return [r["id"] for r in rows], total


FILTER_DOC = ("area: library|trial|all (default library), q (title/author/journal/DOI words), status (done|new|"
              "awaiting_pdf|doi_unverified|error|deleted), starred: bool, read_status: unread|reading|read, "
              "opened: no (never opened), purpose (tag), collection_id (id or name), field (slug or name), "
              "project_id, journal, year_from, year_to, added_since / added_before (YYYY-MM-DD, 7d, 2w, today, "
              "this week, this month), sort: added|year|title|read")


@command("list_papers", "read",
         f"list_papers(<filters>, limit?=40, count_only?) — find papers. Filters: {FILTER_DOC}. "
         "Returns P# lines and the total. Use it to get the ids a change needs.")
def list_papers(ctx: Ctx, args: dict) -> str:
    ids, total = find_ids(ctx, {**args, "limit": as_int(args, "limit", 40, 1, 400)})
    if as_bool(args, "count_only", False):
        return f"{total} paper(s) match."
    rows = {r["id"]: r for r in ctx.registry.query(
        f"SELECT * FROM papers WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))} if ids else {}
    lines = [paper_line(rows[i]) for i in ids if i in rows]
    return f"{total} paper(s) match; showing {len(lines)}.\n" + "\n".join(lines)


@command("paper_info", "read",
         "paper_info(paper_id) — everything about one paper: metadata, status and why, files and versions, "
         "groups, projects, purposes, fields, reading position, notes/excerpt counts, recent log lines.")
def paper_info(ctx: Ctx, args: dict) -> str:
    from .. import projects, purposes, versions

    pid = paper_ids(ctx, args, deleted=True)[0]
    reg = ctx.registry
    p = reg.get_paper(pid)
    out = [paper_line(p), f"DOI: {p['doi'] or '—'} · status: {p['status']} {p['status_detail'] or ''}",
           f"added {p['created_at'][:10]} · read: {p['read_status'] or 'unread'} · page {p['reading_page'] or '—'}"]
    if p["trash_path"]:
        out.append("in the trash (can be restored)")
    try:
        vs = versions.versions(ctx.config.knowledge_dir, reg, pid)
        out.append("PDF versions: " + "; ".join(f"#{v['file_id']} {v['kind']} {v['doi'] or ''}".strip()
                                                for v in vs) if vs else "PDF: none")
    except Exception:  # noqa: BLE001
        pass
    out.append("groups: " + (", ".join(reg.collection_path(c["collection_id"]) for c in reg.paper_collections(pid)) or "—"))
    out.append("projects: " + (", ".join(f"{x['name']} (id {x['id']})" for x in projects.projects_of_paper(reg, pid)) or "—"))
    out.append("purposes: " + (", ".join(purposes.of_paper(reg, pid)) or "—"))
    fields = [f"{r['slug']}{'*' if r['is_primary'] else ''} ({r['status']})" for r in reg.paper_field_rows(pid)]
    out.append("fields: " + (", ".join(fields) or "—"))
    ev = reg.one("SELECT count(*) n FROM evidence_entries WHERE paper_id=?", (pid,))["n"]
    an = reg.one("SELECT count(*) n FROM annotations WHERE paper_id=?", (pid,))["n"]
    out.append(f"excerpts: {ev} · highlights: {an}")
    logs = reg.query("SELECT level, message, created_at FROM events WHERE paper_id=? ORDER BY id DESC LIMIT 8", (pid,))
    if logs:
        out.append("log:\n" + "\n".join(f"  {r['created_at'][:16]} {r['level']}: {r['message'][:200]}" for r in logs))
    return "\n".join(out)


@command("library_overview", "read", "library_overview() — counts, fields, research questions, recent jots.")
def library_overview(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "library_overview", args)


@command("search_library", "read",
         "search_library(q, limit?) — full-text search over PDF pages, cards, notes, translations; returns P# with page and snippet.")
def search_library(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "search_library", args)


@command("search_jots", "read", "search_jots(q) — the researcher's jots (随笔) matching words.")
def search_jots(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "search_jots", args)


@command("read_card", "read", "read_card(paper_id) — the paper's card (summary, methods, findings).")
def read_card(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "read_card", args)


@command("read_pages", "read", "read_pages(paper_id, start, end?) — PDF text of pages (1-based).")
def read_pages(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "read_pages", args)


@command("find_in_paper", "read", "find_in_paper(paper_id, q) — where words occur in one PDF (pages and snippets).")
def find_in_paper(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "find_in_paper", args)


@command("list_questions", "read",
         "list_questions(q?) — research questions: id, title, current judgment, supporting/opposing counts, open gaps, projects.")
def list_questions(ctx: Ctx, args: dict) -> str:
    reg = ctx.registry
    q = as_str(args, "q", required=False, limit=200)
    rows = reg.query("SELECT * FROM evidence_questions WHERE status='active'" + (" AND title LIKE ?" if q else "")
                     + " ORDER BY id DESC LIMIT 80", (f"%{q}%",) if q else ())
    out = []
    for r in rows:
        c = {x["stance"]: x["n"] for x in reg.query(
            "SELECT stance, count(*) n FROM evidence_entries WHERE question_id=? GROUP BY stance", (r["id"],))}
        try:
            g = reg.one("SELECT count(*) n FROM question_gaps WHERE question_id=? AND status='open'", (r["id"],))["n"]
        except Exception:  # noqa: BLE001
            g = 0
        out.append(f"Q{r['id']} · {r['title']} · supports {c.get('supports', 0)} / opposes {c.get('opposes', 0)} · "
                   f"open gaps {g}" + (f"\n   judgment: {r['judgment'][:300]}" if r["judgment"] else ""))
    return "\n".join(out) or "No research questions yet."


@command("question_evidence", "read", "question_evidence(question_id, stance?) — excerpts, judgment and gaps of a question.")
def question_evidence(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "question_evidence", args)


@command("find_excerpts", "read",
         "find_excerpts(q?, since?, question_id?, paper_id?) — the researcher's saved excerpts (E#) with page and stance.")
def find_excerpts(ctx: Ctx, args: dict) -> str:
    where, params = ["1=1"], []
    q = as_str(args, "q", required=False, limit=200)
    if q:
        where.append("(e.quote LIKE ? OR e.note LIKE ?)")
        params += [f"%{q}%"] * 2
    cut = _since(as_str(args, "since", required=False, limit=30))
    if cut:
        where.append("e.created_at>=?")
        params.append(cut)
    for k in ("question_id", "paper_id"):
        if args.get(k):
            where.append(f"e.{k}=?")
            params.append(as_int(args, k))
    rows = ctx.registry.query(
        "SELECT e.*, q.title qt, p.first_author, p.year FROM evidence_entries e JOIN evidence_questions q ON q.id=e.question_id "
        f"JOIN papers p ON p.id=e.paper_id WHERE {' AND '.join(where)} ORDER BY e.id DESC LIMIT 40", tuple(params))
    return "\n".join(f"E{r['id']} · P{r['paper_id']} {r['first_author'] or ''} {r['year'] or ''} p.{(r['page'] or 0) + 1} · "
                     f"{r['stance']}/{r['dimension'] or 'general'} · Q{r['question_id']} {r['qt'][:60]} · "
                     f"\"{(r['quote'] or '')[:200]}\"" for r in rows) or "No excerpts found."


@command("tracking_candidates", "read",
         "tracking_candidates(status?=new, limit?) — new-literature candidates (C#) with score and why they were recommended.")
def tracking_candidates(ctx: Ctx, args: dict) -> str:
    return _squad(ctx, "tracking_candidates", args)


@command("compare_papers", "read",
         "compare_papers(paper_ids) — a table of cohort, sample size, platform, methods, conclusion and limits from the cards.")
def compare_papers(ctx: Ctx, args: dict) -> str:
    from .. import compare

    ids = paper_ids(ctx, args, limit=40)
    rows = compare.rows(ctx.registry, ids)
    return _cap(compare.to_markdown(rows, "comparison"))


@command("data_resources", "read",
         "data_resources(paper_ids?, q?, kind?) — dataset accessions and code repositories found in papers; "
         "shared ones are marked.")
def data_resources(ctx: Ctx, args: dict) -> str:
    from .. import resources

    ids = paper_ids(ctx, args) if args.get("paper_ids") or args.get("paper_id") else None
    rows = resources.rows(ctx.registry, as_str(args, "kind", required=False, limit=40), "", ids,
                          as_str(args, "q", required=False, limit=120))
    used: dict[str, set] = {}
    for r in rows:
        used.setdefault(r["accession"].lower(), set()).add(r["paper_id"])
    lines = [f"{r['accession']} ({r['label']}, {r['role'] or 'mentioned'}) · P{r['paper_id']} p.{(r['page'] or 0) + 1}"
             + (" · shared" if len(used[r['accession'].lower()]) > 1 else "") for r in rows[:150]]
    return f"{len(rows)} item(s).\n" + "\n".join(lines) if rows else "No data resources found."


@command("citations", "read",
         "citations(paper_id?) — with paper_id: which library papers cite it and which it cites; without: well-cited "
         "papers the library keeps citing but has not collected.")
def citations(ctx: Ctx, args: dict) -> str:
    from .. import citations as ci

    reg = ctx.registry
    if args.get("paper_id"):
        pid = paper_ids(ctx, args)[0]
        edges = ci.library_edges(reg)
        cites = [b for a, b in edges if a == pid]
        cited_by = [a for a, b in edges if b == pid]
        rows = {r["id"]: r for r in reg.query("SELECT * FROM papers WHERE id IN (%s)" % ",".join(
            str(i) for i in set(cites + cited_by) | {-1}))}
        return ("cites in library:\n" + "\n".join(paper_line(rows[i]) for i in cites if i in rows) +
                "\ncited by library papers:\n" + "\n".join(paper_line(rows[i]) for i in cited_by if i in rows))
    miss = ci.missing_key_papers(reg, limit=30)
    return "\n".join(f"{m.get('title', '')[:140]} ({m.get('year') or ''}) · cited by {m.get('n') or m.get('citing') or '?'} "
                     f"library papers · doi {m.get('doi') or '—'}" for m in miss) or "Nothing missing."


@command("find_figures", "read",
         "find_figures(type?, paper_ids?, q?, refs_only?) — figures from the figure library (type: umap, spatial, heatmap, "
         "volcano, survival, staining, bar, …); refs_only = the researcher's reference figures.")
def find_figures(ctx: Ctx, args: dict) -> str:
    from .. import figures

    reg = ctx.registry
    figures.ensure_schema(reg)
    where, params = ["1=1"], []
    if args.get("paper_ids") or args.get("paper_id"):
        ids = paper_ids(ctx, args)
        where.append(f"f.paper_id IN ({','.join('?' * len(ids))})")
        params += ids
    q = as_str(args, "q", required=False, limit=120)
    if q:
        where.append("f.legend LIKE ?")
        params.append(f"%{q}%")
    rows = reg.query(f"SELECT f.*, p.first_author, p.year FROM figures f JOIN papers p ON p.id=f.paper_id "
                     f"WHERE p.status!='ignored' AND {' AND '.join(where)} ORDER BY f.paper_id DESC LIMIT 2000", tuple(params))
    kind = as_str(args, "type", required=False, limit=30).lower()
    edits = figures.type_edits(reg)
    refs = figures.refs(reg) if as_bool(args, "refs_only", False) else None
    out = []
    for r in rows:
        types = figures.effective_types(r["legend"], edits.get((r["paper_id"], r["label"])))
        if kind and kind not in types:
            continue
        if refs is not None and (r["paper_id"], r["label"]) not in refs:
            continue
        out.append(f"P{r['paper_id']} {r['first_author'] or ''} {r['year'] or ''} · {r['label']} p.{(r['page'] or 0) + 1} · "
                   f"{','.join(types)} · {(r['legend'] or '')[:120]}")
        if len(out) >= 60:
            break
    return "\n".join(out) or "No figures found."


@command("recap", "read",
         "recap(scope?=today|week|month|all, project_id?) — what the researcher did in that period and what is waiting for them.")
def recap(ctx: Ctx, args: dict) -> str:
    from .. import recap as rc

    scope = as_str(args, "scope", required=False, limit=10) or "today"
    if scope not in ("today", "week", "month", "all"):
        raise CmdError("scope must be today, week, month or all")
    pid = as_int(args, "project_id", 0) or None
    done = rc.done(ctx.config, ctx.registry, scope, pid)
    pend = rc.pending(ctx.registry)
    lines = ["WAITING:"] + [f"- {p.get('kind')}: {p.get('n', '')} {p.get('text', '')} ({p.get('url', '')})" for p in pend[:20]]
    lines.append("DONE:")
    for grp in (done.get("groups") or [])[:10]:
        lines.append(f"[{grp.get('name') or 'other'}]")
        for it in (grp.get("items") or [])[:15]:
            lines.append(f"- {it.get('kind', '')}: {(it.get('text') or '')[:160]} ({it.get('url', '')})")
    return _cap("\n".join(lines))


@command("costs", "read", "costs(month?=YYYY-MM) — model spending this month by purpose and model.")
def costs(ctx: Ctx, args: dict) -> str:
    month = as_str(args, "month", required=False, limit=7) or datetime.now().strftime("%Y-%m")
    rows = ctx.registry.query(
        "SELECT purpose, model, billing, count(*) n, sum(cost_usd) c FROM llm_calls WHERE created_at LIKE ? "
        "GROUP BY purpose, model, billing ORDER BY c DESC", (month + "%",))
    total = sum(r["c"] or 0 for r in rows)
    budget = (ctx.config.raw.get("llm") or {}).get("monthly_budget_usd")
    return (f"{month}: ${total:.3f}" + (f" of ${budget}" if budget else "") + "\n" +
            "\n".join(f"- {r['purpose']} · {r['model']} · {r['n']} calls · "
                      + ("subscription" if r["billing"] == "subscription" else f"${(r['c'] or 0):.3f}") for r in rows[:30]))


@command("job_status", "read", "job_status() — translation/card/skill jobs queued or running, agent squads running, last tracking run.")
def job_status(ctx: Ctx, args: dict) -> str:
    reg = ctx.registry
    rows = reg.query("SELECT kind, status, count(*) n FROM jobs WHERE status IN ('queued','running') GROUP BY kind, status")
    out = ["jobs: " + (", ".join(f"{r['kind']} {r['status']} {r['n']}" for r in rows) or "none")]
    try:
        sq = reg.query("SELECT id, title, status FROM squad_runs WHERE status IN ('running','queued') ORDER BY id DESC LIMIT 5")
        out.append("squads: " + (", ".join(f"#{r['id']} {r['title'][:40]} ({r['status']})" for r in sq) or "none"))
    except Exception:  # noqa: BLE001
        pass
    last = reg.one("SELECT created_at FROM events WHERE message LIKE 'Tracking%' ORDER BY id DESC LIMIT 1")
    if last:
        out.append(f"last tracking: {last['created_at'][:16]}")
    return "\n".join(out)


@command("find_duplicates", "read", "find_duplicates() — papers that look like the same work (near-identical titles).")
def find_duplicates(ctx: Ctx, args: dict) -> str:
    from rapidfuzz import fuzz

    rows = ctx.registry.query("SELECT * FROM papers WHERE status!='ignored' AND title IS NOT NULL AND length(title)>15")
    norm = [(r, re.sub(r"\W+", " ", r["title"].lower()).strip()) for r in rows]
    pairs = []
    for i in range(len(norm)):
        for j in range(i + 1, len(norm)):
            a, b = norm[i][1], norm[j][1]
            if abs(len(a) - len(b)) > 20:
                continue
            if fuzz.ratio(a, b) >= 93:
                pairs.append((norm[i][0], norm[j][0]))
    return "\n".join(f"{paper_line(a)}\n  ≈ {paper_line(b)}" for a, b in pairs[:30]) or "No likely duplicates."


@command("health", "read",
         "health() — stuck papers, PDFs waiting, unverified DOIs, extra copies, interface stalls (smoothness), disk use of the library.")
def health(ctx: Ctx, args: dict) -> str:
    from .. import perfmon, stuck

    reg, cfg = ctx.registry, ctx.config
    rep = stuck.report(reg, cfg)
    out = [f"stuck generating cards: {len(rep['processing'])}", f"marked missing PDF but have one: {len(rep['awaiting'])}",
           f"extra copies of deleted papers: {rep['copies']} ({rep['copies_mb']:.0f} MB)"]
    for st, label in (("awaiting_pdf", "missing PDF"), ("doi_unverified", "DOI to confirm"), ("error", "error")):
        out.append(f"{label}: {reg.one('SELECT count(*) n FROM papers WHERE status=?', (st,))['n']}")
    pm = perfmon.summary()
    out.append(f"stalls (last hour): {pm.get('count', 0)}, worst {pm.get('worst', 0)} ms, where: "
               + "; ".join(w for w, _ in (pm.get("top") or [])[:3]))
    papers_dir = cfg.knowledge_dir / "papers"
    sizes = []
    if papers_dir.exists():
        for d in papers_dir.iterdir():
            if d.is_dir():
                sizes.append((sum(f.stat().st_size for f in d.rglob("*") if f.is_file()), d.name))
    sizes.sort(reverse=True)
    out.append("largest paper folders: " + "; ".join(f"{n[:50]} {s / 1e6:.0f} MB" for s, n in sizes[:5]))
    return "\n".join(out)


@command("list_labels", "read",
         "list_labels(kind: groups|projects|fields|purposes|lenses|rules|saved) — the names and ids you can use in other commands.")
def list_labels(ctx: Ctx, args: dict) -> str:
    from .. import projects, purposes

    kind = as_str(args, "kind", limit=20)
    reg = ctx.registry
    if kind == "groups":
        return "\n".join(f"collection {c['id']} · {reg.collection_path(c['id'])}" for c in reg.collections()) or "No groups."
    if kind == "projects":
        return "\n".join(f"project {p['id']} · {p['name']} · {p.get('status', '')} · {p.get('goal', '')[:120]}"
                         for p in projects.all_projects(reg, include_archived=True)) or "No projects."
    if kind == "fields":
        return "\n".join(f"{f['slug']} · {f['name_zh']} / {f['name_en']} · {f['axis']} · {f['status']}"
                         for f in reg.query("SELECT * FROM fields WHERE status='active' ORDER BY axis, sort_order"))
    if kind == "purposes":
        return "\n".join(f"{t['tag']} · {t['label']} · {t.get('n', '')}" for t in purposes.all_tags(reg))
    if kind == "lenses":
        from .. import screening

        return "\n".join(f"lens {x['id']} · {x.get('name', '')}" for x in screening.lenses(reg, ctx.config)) or "No lenses."
    if kind in ("rules", "saved"):
        from . import batches

        return batches.describe_extras(ctx, kind)
    raise CmdError("kind must be groups, projects, fields, purposes, lenses, rules or saved")


@command("list_clips", "read", "list_clips(q?) — sentences saved in the clip book (收藏簿).")
def list_clips(ctx: Ctx, args: dict) -> str:
    from .. import clips

    q = as_str(args, "q", required=False, limit=120).lower()
    rows = [c for c in clips.listing(ctx.registry, 500) if not q or q in (c["text"] + (c["note"] or "")).lower()]
    return "\n".join(f"clip {c['id']} · {c['text'][:200]}" + (f" (P{c['paper_id']})" if c["paper_id"] else "")
                     for c in rows[:50]) or "No clips."


@command("recent_batches", "read",
         "recent_batches() — the operation sheets you made before (id, status, steps) so you can redo one on other papers.")
def recent_batches(ctx: Ctx, args: dict) -> str:
    from . import batches

    return batches.describe_recent(ctx)


@command("check_ids", "read",
         "check_ids(text) — DOIs / PMIDs / arXiv ids in pasted text: which are already in the library.")
def check_ids(ctx: Ctx, args: dict) -> str:
    from .. import id_import

    found = id_import.parse_ids(as_str(args, "text", limit=40000))
    out = []
    for kind, value in found[:200]:
        row = None
        if kind == "doi":
            row = ctx.registry.paper_by_doi(value)
        out.append(f"{kind} {value}: " + (f"in library as P{row['id']}" if row else "not in library (or not checked)"))
    return "\n".join(out) or "No identifiers found."


@command("guide", "read", "guide(q) — how PaperMap works: paragraphs from the user guide that answer the question.")
def guide(ctx: Ctx, args: dict) -> str:
    q = as_str(args, "q", limit=200)
    base = Path(__file__).resolve().parents[1]
    texts = []
    for p in [base / "web" / "templates" / "guide.html", base.parents[1] / "CLAUDE.md"]:
        if p.exists():
            t = re.sub(r"<[^>]+>", " ", p.read_text("utf-8"))
            t = re.sub(r"\{\{\s*_\(\"([^\"]+)\"\)\s*\}\}", r"\1", t)
            texts += [x.strip() for x in re.split(r"\n\s*\n", t) if len(x.strip()) > 30]
    terms = [w for w in re.findall(r"[\w一-鿿]{2,}", q.lower())]
    scored = sorted(((sum(x.lower().count(w) for w in terms), x) for x in texts), reverse=True)
    return _cap("\n---\n".join(x[:1200] for s, x in scored[:5] if s), 6000) or "Nothing in the guide about that."


@command("perf", "read", "perf() — recent interface stalls and where they happened.")
def perf(ctx: Ctx, args: dict) -> str:
    from .. import perfmon

    rec = perfmon.recent()[-15:]
    return "\n".join(f"{datetime.fromtimestamp(s['t']).strftime('%H:%M:%S')} {s['kind']} {s['ms']} ms · {'; '.join(s.get('where', [])[:2])}" for s in rec) \
        or "No stalls recorded."


@command("reading_position", "read", "reading_position(paper_id?) — where the researcher stopped reading (or the last papers read).")
def reading_position(ctx: Ctx, args: dict) -> str:
    if args.get("paper_id"):
        p = ctx.registry.get_paper(paper_ids(ctx, args)[0])
        return f"P{p['id']} page {p['reading_page'] or 1} (at {p['reading_at'] or 'never'})"
    rows = ctx.registry.query("SELECT * FROM papers WHERE reading_at IS NOT NULL ORDER BY reading_at DESC LIMIT 10")
    return "\n".join(paper_line(r, f" · page {r['reading_page'] or 1} · {r['reading_at'][:16]}") for r in rows) or "Nothing read yet."


def _json(v) -> str:
    return json.dumps(v, ensure_ascii=False)


@command("find_author", "read", "find_author(name) — look an author up in OpenAlex (id, institution, number of works) before follow_author.")
def find_author(ctx, args):
    q = " ".join(as_str(args, "name", limit=100).split())
    if len(q) < 3:
        raise CmdError("give at least 3 letters of the name")
    md = ctx.pipeline.metadata
    try:
        body = md._get_json("https://api.openalex.org/authors", {"search": q, "per_page": 8, **md._openalex_params()},  # noqa: SLF001
                            cache=True)
    except Exception as exc:  # noqa: BLE001
        raise CmdError(f"OpenAlex: {exc}") from exc
    rows = []
    for a in (body or {}).get("results", []):
        inst = (a.get("last_known_institutions") or [{}])[0] or {}
        rows.append(f"{(a.get('id') or '').rsplit('/', 1)[-1]} · {a.get('display_name', '')} · {inst.get('display_name', '')} · "
                    f"{a.get('works_count', 0)} works")
    return "\n".join(rows) or "No author found."
