"""OPEN commands: move the user's window somewhere. Nothing changes."""
from __future__ import annotations

from urllib.parse import quote, urlencode

from .core import CmdError, Ctx, as_int, as_str, command, paper_ids

TABS = ("card", "notes", "translation", "updates", "figures", "info")
PAGES = {
    "review": "/review", "tracking": "/tracking", "notes": "/notes", "evidence": "/evidence", "map": "/map",
    "fields": "/fields", "handbooks": "/handbooks", "concepts": "/concepts", "figures": "/figures",
    "resources": "/resources", "citations": "/citations", "qa": "/qa", "clips": "/clips", "squads": "/squads",
    "status": "/status", "costs": "/costs", "trial_tidy": "/trial/tidy", "guide": "/guide", "write": "/write",
    "citecheck": "/citecheck", "projects": "/projects", "digest": "/digest", "search": "/search",
    "reading_marks": "/reading-marks", "meetings": "/meetings", "workbench": "/workbench", "zotero": "/zotero",
    "taxonomy": "/taxonomy", "skills": "/skills", "events": "/events", "settings": "/settings", "compare": "/compare",
}


# Names the sidebar already shows (translated with the interface).
PAGE_LABELS = {
    "review": "待审核", "tracking": "新文献", "notes": "随笔", "evidence": "证据笔记", "map": "知识地图", "fields": "学科",
    "handbooks": "手册", "concepts": "工具", "figures": "图片库", "resources": "数据资源", "citations": "引用", "qa": "问答",
    "clips": "收藏簿", "squads": "成员与小队", "status": "状态检查", "costs": "费用", "trial_tidy": "整理试读区",
    "guide": "使用指南", "write": "写作", "citecheck": "引用核对", "projects": "研究项目", "digest": "回顾",
    "search": "全文搜索", "reading_marks": "阅读标记", "meetings": "会议室", "workbench": "工作台", "taxonomy": "分类表",
    "skills": "技能", "events": "活动日志", "settings": "设置", "compare": "对比表",
}


def _out(url: str, label: str) -> dict:
    return {"url": url, "label": label}


@command("open_paper", "open",
         "open_paper(paper_id, tab?: card|notes|translation|updates|figures|info) — show a paper in the library.")
def open_paper(ctx: Ctx, args: dict) -> dict:
    pid = paper_ids(ctx, args, deleted=True)[0]
    tab = as_str(args, "tab", required=False, limit=20)
    if tab and tab not in TABS:
        raise CmdError(f"tab must be one of {', '.join(TABS)}")
    row = ctx.registry.get_paper(pid)
    q = {"id": pid}
    if row["trial"]:
        q["c"] = "trial"
    if tab:
        q["tab"] = tab
    return _out("/?" + urlencode(q), (row["title"] or "")[:80])


@command("open_reader", "open",
         "open_reader(paper_id, page?, q?) — open the PDF reader at a page (1-based), optionally searching words.")
def open_reader(ctx: Ctx, args: dict) -> dict:
    pid = paper_ids(ctx, args)[0]
    q = {}
    if args.get("page"):
        q["page"] = as_int(args, "page", 1, 1, 100000)
    text = as_str(args, "q", required=False, limit=200)
    if text:
        q["q"] = text
    row = ctx.registry.get_paper(pid)
    return _out(f"/reader/{pid}" + ("?" + urlencode(q) if q else ""), f"{(row['title'] or '')[:60]} p.{q.get('page', 1)}")


@command("open_list", "open",
         "open_list(c?: ''|trial|recent|star|none|u:<tag>|<collection id>, q?, status?) — show the paper list filtered.")
def open_list(ctx: Ctx, args: dict) -> dict:
    q = {}
    for k in ("c", "q", "status"):
        v = as_str(args, k, required=False, limit=200)
        if v:
            q[k] = v
    return _out("/" + ("?" + urlencode(q) if q else ""), " ".join(q.values()) or "all papers")


@command("open_page", "open",
         "open_page(name, id?, slug?, scope?) — open a page. name: " + ", ".join(sorted(PAGES))
         + ", field (slug), handbook (slug), concept (slug), project (id), question (id), squad_run (id), "
         "digest (scope today|week|month|all).")
def open_page(ctx: Ctx, args: dict) -> dict:
    name = as_str(args, "name", limit=30)
    slug = as_str(args, "slug", required=False, limit=120)
    if name in ("field", "handbook", "concept"):
        if not slug:
            raise CmdError("slug is required")
        return _out(f"/{name}/{quote(slug)}", slug)
    if name == "project":
        pid = as_int(args, "id")
        row = ctx.registry.one("SELECT name FROM research_projects WHERE id=?", (pid,))
        if row is None:
            raise CmdError("no such project")
        return _out(f"/project/{pid}", row["name"])
    if name == "question":
        qid = as_int(args, "id")
        row = ctx.registry.one("SELECT title FROM evidence_questions WHERE id=?", (qid,))
        if row is None:
            raise CmdError("no such research question")
        return _out(f"/evidence?question={qid}", row["title"][:60])
    if name == "squad_run":
        return _out(f"/squad/{as_int(args, 'id')}", ctx.tr("智能体小队") + f" #{as_int(args, 'id')}")
    if name == "digest" and args.get("scope"):
        return _out("/digest?scope=" + quote(as_str(args, "scope", limit=10)), ctx.tr("回顾"))
    if name not in PAGES:
        raise CmdError(f"unknown page '{name}'")
    return _out(PAGES[name], ctx.tr(PAGE_LABELS.get(name, name)))


@command("open_excerpt", "open", "open_excerpt(entry_id) — open the PDF at a saved excerpt (E#), highlighted.")
def open_excerpt(ctx: Ctx, args: dict) -> dict:
    from .. import evidence

    e = ctx.registry.one("SELECT * FROM evidence_entries WHERE id=?", (as_int(args, "entry_id"),))
    if e is None:
        raise CmdError("no such excerpt")
    return _out(evidence.anchor_path(e), (e["quote"] or "")[:60])


@command("open_search", "open", "open_search(q) — the full-text search page with these words.")
def open_search(ctx: Ctx, args: dict) -> dict:
    q = as_str(args, "q", limit=200)
    return _out("/search?" + urlencode({"q": q}), q)


@command("export_refs", "open",
         "export_refs(paper_ids, format: bib|ris) — a download of BibTeX / RIS for these papers (the user picks where to save).")
def export_refs(ctx: Ctx, args: dict) -> dict:
    ids = paper_ids(ctx, args)
    fmt = as_str(args, "format", required=False, limit=5) or "bib"
    if fmt not in ("bib", "ris"):
        raise CmdError("format must be bib or ris")
    return _out(f"/export.{fmt}?ids={','.join(map(str, ids))}", f"{len(ids)} × {fmt.upper()}") | {"download": True}


@command("export_table", "open",
         "export_table(kind: compare|resources, paper_ids?, format?: csv|md) — a download of a comparison table or the data-resource list.")
def export_table(ctx: Ctx, args: dict) -> dict:
    kind = as_str(args, "kind", limit=20)
    ids = paper_ids(ctx, args) if args.get("paper_ids") or args.get("paper_id") else []
    if kind == "compare":
        if not ids:
            raise CmdError("paper_ids are required")
        fmt = as_str(args, "format", required=False, limit=5) or "csv"
        return _out(f"/compare.{fmt}?ids={','.join(map(str, ids))}", "compare") | {"download": True}
    if kind == "resources":
        return _out("/resources.csv", "resources.csv") | {"download": True}
    raise CmdError("kind must be compare or resources")


@command("ui", "open",
         "ui(action: sidebar_collapse|sidebar_expand|reload) — change the window layout; nothing is saved.")
def ui(ctx: Ctx, args: dict) -> dict:
    action = as_str(args, "action", limit=30)
    if action not in ("sidebar_collapse", "sidebar_expand", "reload"):
        raise CmdError("unknown ui action")
    return {"url": "", "label": action, "client": action}
