"""Native mobile controls for the new-literature screening lenses on a paired computer."""
import math

from . import i18n, projects, screening, tracking

PAGE_SIZE = 30


def _text(body, key, limit, required=True):
    value = body.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError("请检查主题名称与描述的长度。")
    return value.strip()


def _draft(pipeline, description):
    def validate(data):
        if not isinstance(data, dict):
            return ["Return an object containing name, description and keywords."]
        for key, limit in (("name", 80), ("description", 3000), ("keywords", 500)):
            value = data.get(key)
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                return [f"{key} must be a non-empty string of at most {limit} characters"]
        return []

    response = pipeline.llm.chat_json(
        "从用户对阅读需求的描述中提炼文献筛选主题。保留研究对象、关注点、明确的纳入或排除条件；"
        "保留用户的不确定之处，勿添加未提及的限制。返回 JSON 对象 name（简短主题名），"
        "description（便于按相关度打分的范围），keywords（关键词字符串）。"
        f"Write all user-facing text in {i18n.prose_language(pipeline.config)}.",
        description, validate, purpose="tracking_topic", max_tokens=900, eff=screening._eff(pipeline),
    )
    return {k: response.data[k].strip() for k in ("name", "description", "keywords")}


def _save(db, body):
    kind = body.get("kind")
    if kind == "project":
        project_id = body.get("project")
        if type(project_id) is not int or not 0 < project_id < 2**63:
            raise ValueError("请选择研究项目。")
        data = {"kind": kind, "project_id": project_id}
        where, args = "kind='project' AND project_id=?", (project_id,)
    elif kind == "custom":
        name = " ".join(_text(body, "name", 80).split())
        description = _text(body, "description", 3000)
        keywords = " ".join(_text(body, "keywords", 500, False).split())
        data = dict(kind=kind, name=name, description=description, keywords=keywords)
        where, args = "kind='custom' AND name=? AND description=? AND keywords=?", (name, description, keywords)
    else:
        raise ValueError("无效的主题类型。")
    with db._lock:
        row = db.one(f"SELECT id FROM track_lenses WHERE {where} ORDER BY id LIMIT 1", args)
        return (row["id"], False) if row else (screening.save_lens(db, data), True)


def _results(config, db, lens, body):
    minimum, offset = body.get("minimum", 0), body.get("offset", 0)
    if type(minimum) not in (int, float) or not math.isfinite(minimum) or not 0 <= minimum <= 10:
        raise ValueError("最低分应在 0 至 10 之间。")
    if type(offset) is not int or not 0 <= offset < 2**31:
        raise ValueError("无效的分页位置。")
    sig = screening.signature(db, lens, config)
    args = (lens["id"], sig, minimum)
    join = """FROM track_candidates c JOIN track_lens_scores s ON c.id=s.candidate_id
              WHERE c.status='new' AND s.lens_id=? AND s.sig=? AND s.score>=?"""
    total = db.one("SELECT count(*) AS n " + join, args)["n"]
    records = db.query("""SELECT c.id, c.title, c.title_tr, c.journal, c.doi, c.landing, s.score, s.reason, s.matched """ +
                       join + " ORDER BY s.score DESC, c.score DESC, c.id DESC LIMIT ? OFFSET ?", (*args, PAGE_SIZE, offset))
    rows = []
    for r in records:
        url = "https://doi.org/" + r["doi"] if r["doi"] else r["landing"]
        rows.append(dict(id=r["id"], title=r["title_tr"] or r["title"], journal=r["journal"], score=r["score"],
                         reason=r["reason"], matched=r["matched"], url=url if url.startswith("https://") else ""))
    pending = db.one("""SELECT count(*) AS n FROM track_candidates c WHERE c.status='new' AND NOT EXISTS
        (SELECT 1 FROM track_lens_scores s WHERE s.candidate_id=c.id AND s.lens_id=? AND s.sig=?)""", args[:2])["n"]
    if body.get("cards") is True:
        from .mobile_inbox import new_papers
        page = tracking.candidates(db, "new", PAGE_SIZE, {**lens, "sig": sig}, minimum, offset)
        scores = screening.scores(db, {**lens, "sig": sig}, [c["id"] for c in page])
        mapped = {cid: [{"lens": lens["id"], "score": sc["score"], "reason": sc["reason"]}] for cid, sc in scores.items()}
        cards = new_papers(db, lens_rows=mapped, rows=page)
    else:
        cards = []
    state = screening.status(lens["id"])
    return dict(rows=rows, cards=cards, total=total, pending=pending, running=bool(state.get("running")),
                done=state.get("done", 0), batch=state.get("total", 0), error=state.get("error") or "")


def request(config, db, pipeline, body):
    op = body.get("op")
    screening.ensure_schema(db)
    settings = screening.settings(config)
    if op == "catalog":
        return dict(topics=[dict(id=r["id"], name=r["name"]) for r in screening.lenses(db, config) if not r["broken"]],
                    projects=[dict(id=p["id"], name=p["name"]) for p in projects.all_projects(db)],
                    enabled=settings["enabled"], canRun=pipeline is not None)
    if op == "low-scores":
        return screening.low_scores(db, config, body.get("lens"), body.get("threshold"), body.get("preview"))
    if op in ("results", "score"):
        lid = body.get("lens")
        if type(lid) is not int or not 0 < lid < 2**63 or not (lens := screening.get(db, lid)):
            raise ValueError("请重新选择筛选主题。")
        if lens["kind"] == "project" and not projects.get(db, lens["project_id"]):
            raise ValueError("这个主题的研究项目已删除。")
        if op == "results":
            tracking.sync_library(db)
            return _results(config, db, lens, body)
    if pipeline is None:
        raise PermissionError("请在电脑的手机配对中允许生成。")
    if op == "save":
        lid, created = _save(db, body)
        if created and settings["enabled"] and settings["auto"]:
            screening.start_round(pipeline, lid)
        return {"lens": lid}
    if op == "enable":
        if not settings["enabled"]:
            screening.apply_settings(pipeline, {**settings, "enabled": True, "auto": True, "lens": body.get("lens")})
        return {"enabled": True}
    if not settings["enabled"]:
        raise ValueError("请先启用电脑 AI 评分。")
    if op == "draft":
        return _draft(pipeline, _text(body, "description", 3000))
    if op == "score":
        tracking.sync_library(db)
        return screening.start(pipeline, lid, screening.BATCH, statuses=("new",), newest=True)
    raise ValueError("无效的主题操作。")
