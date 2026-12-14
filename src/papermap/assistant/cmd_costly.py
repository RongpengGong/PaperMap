"""COSTLY commands (money, downloads, large effects) and PROPOSE commands (knowledge the user confirms)."""
from __future__ import annotations

import threading

from ..registry import now_iso
from .cmd_change import WHERE_DOC, _locate, ids_of, sheet
from .core import HOOKS, CmdError, Ctx, as_bool, as_int, as_str, command, estimate, paper_ids


def _bg(name: str, fn, *a, **kw) -> None:
    def go():
        try:
            fn(*a, **kw)
        except Exception as exc:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception("assistant %s failed", name)
            try:
                a[0].registry.log("error", f"AI operation '{name}' failed: {exc}")
            except Exception:  # noqa: BLE001
                pass
    threading.Thread(target=go, daemon=True, name=f"assistant-{name}").start()


def _done_ids(ctx, ids):
    rows = ctx.registry.query(f"SELECT id, status FROM papers WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))
    return [r["id"] for r in rows if r["status"] == "done"]


# ------------------------------------------------------------------ translation, cards, skills
def _tr_preview(ctx, args):
    ids = _done_ids(ctx, ids_of(ctx, args))
    if not ids:
        raise CmdError("none of these papers has a card and PDF yet")
    tr = ctx.config.raw.get("translation") or {}
    svc = as_str(args, "service", required=False, limit=60) or tr.get("default") or "bilibili"
    warn = ""
    if svc == "bilibili":
        warn = ctx.tr("原文会发送到 bilibili 的免费翻译服务")
        if not tr.get("privacy_ack"):
            warn += "；" + ctx.tr("第一次使用前请先在论文页确认隐私提示")
    cost = ctx.tr("免费服务") if svc == "bilibili" else estimate(ctx, len(ids) * 12, 3000, 3000)
    return sheet(ctx, ctx.tr("翻译全文") + f" · {svc}", ids, warn=warn, cost=cost)


@command("translate_papers", "costly", f"translate_papers({WHERE_DOC}, service?) — queue full-text translations.",
         preview=_tr_preview)
def translate_papers(ctx, args):
    from ..translate import TranslationError

    ids = _done_ids(ctx, ids_of(ctx, args))
    tr = ctx.config.raw.get("translation") or {}
    if (as_str(args, "service", required=False, limit=60) or tr.get("default")) == "bilibili" and not tr.get("privacy_ack"):
        raise CmdError("bilibili privacy notice not confirmed yet: translate one paper from its page first")
    ok, failed = 0, 0
    for i in ids:
        try:
            ctx.pipeline.submit_translation(i, as_str(args, "service", required=False, limit=60))
            ok += 1
        except TranslationError:
            failed += 1
    return {"done": ok, "failed": failed}


def _rc_preview(ctx, args):
    ids = _done_ids(ctx, ids_of(ctx, args))
    if not ids:
        raise CmdError("none of these papers has a card yet")
    return sheet(ctx, ctx.tr("重新生成卡片（失败时保留原卡片）"), ids, cost=estimate(ctx, len(ids), 15000, 2500))


@command("regenerate_cards", "costly", f"regenerate_cards({WHERE_DOC}) — rebuild the cards from the PDF (keeps the old card if it fails).",
         preview=_rc_preview)
def regenerate_cards(ctx, args):
    ids = _done_ids(ctx, ids_of(ctx, args))
    batch = f"assistant-{now_iso()}"
    for i in ids:
        ctx.pipeline.jobs.submit("recard_meta", i, batch)
    return {"done": len(ids)}


def _skill_id(ctx, args):
    from .. import skills_runtime as sr

    found = sr.discover(ctx.config)
    sid = as_str(args, "skill", required=False, limit=120) or sr.default_skill_id(ctx.config, found)
    if not sid or sid not in found or not found[sid].supported:
        raise CmdError("no such skill (see the skills page)")
    return sid


def _sk_preview(ctx, args):
    ids, sid = _done_ids(ctx, ids_of(ctx, args)), _skill_id(ctx, args)
    return sheet(ctx, ctx.tr("用技能解读") + f"「{sid}」", ids, cost=estimate(ctx, len(ids), 40000, 4000))


@command("run_skill", "costly", f"run_skill({WHERE_DOC}, skill?) — interpret papers with a prompt skill (default: close reading).",
         preview=_sk_preview)
def run_skill(ctx, args):
    ids, sid = _done_ids(ctx, ids_of(ctx, args)), _skill_id(ctx, args)
    for i in ids:
        ctx.pipeline.submit_skill(i, sid)
    return {"done": len(ids)}


def _cls_preview(ctx, args):
    ids = [i for i in _done_ids(ctx, ids_of(ctx, args)) if not ctx.registry.get_paper(i)["trial"]]
    return sheet(ctx, ctx.tr("重新分类"), ids, cost=estimate(ctx, len(ids), 4000, 600))


@command("reclassify", "costly", f"reclassify({WHERE_DOC}) — classify papers again with the current taxonomy (user decisions stay).",
         preview=_cls_preview)
def reclassify(ctx, args):
    ids = [i for i in _done_ids(ctx, ids_of(ctx, args)) if not ctx.registry.get_paper(i)["trial"]]
    _bg("reclassify", lambda p, ids: p.classify_papers("all", ids), ctx.pipeline, ids)
    return {"done": len(ids)}


def _upd_preview(ctx, args):
    pid = paper_ids(ctx, args)[0]
    q = ctx.registry.one("SELECT * FROM evidence_questions WHERE id=? AND status='active'", (as_int(args, "question_id"),))
    if q is None:
        raise CmdError("no such research question")
    return sheet(ctx, ctx.tr("生成更新卡：这篇改变了什么") + f"「{q['title'][:60]}」", [pid], cost=estimate(ctx, 1, 30000, 2000))


@command("update_card", "costly", "update_card(paper_id, question_id) — what this paper changes for a research question (stays 'to check' until confirmed).",
         preview=_upd_preview)
def update_card(ctx, args):
    pid = paper_ids(ctx, args)[0]
    ctx.pipeline.submit_update(pid, as_int(args, "question_id"))
    return {"done": 1, "url": f"/?id={pid}&tab=updates"}


# ------------------------------------------------------------------ the trash, duplicates
def _del_preview(ctx, args):
    ids = ids_of(ctx, args)
    ev = {r["paper_id"]: r["n"] for r in ctx.registry.query(
        f"SELECT paper_id, count(*) n FROM evidence_entries WHERE paper_id IN ({','.join('?' * len(ids))}) GROUP BY paper_id", tuple(ids))}
    warn = (f"{len(ev)} " + ctx.tr("篇有证据摘录")) if ev else ""
    return sheet(ctx, ctx.tr("删除论文（移到回收站，可恢复）"), ids, warn=warn, confirm=True)


def _restore(ctx, d):
    from .. import trash

    for i in d["ids"]:
        try:
            trash.restore_paper(ctx.pipeline, i)
        except Exception:  # noqa: BLE001
            pass
    return ""


@command("delete_papers", "costly", f"delete_papers({WHERE_DOC}) — move papers to the trash (restorable; excerpts stay with them).",
         preview=_del_preview, undo=_restore)
def delete_papers(ctx, args):
    from .. import trash

    done = []
    for i in ids_of(ctx, args):
        try:
            trash.delete_paper(ctx.pipeline, i)
            done.append(i)
        except Exception:  # noqa: BLE001
            pass
    return {"done": len(done), "undo": {"ids": done}}


def _merge_preview(ctx, args):
    keep, drop = paper_ids(ctx, {"paper_ids": [args.get("keep_id")]})[0], paper_ids(ctx, {"paper_ids": [args.get("drop_id")]})[0]
    if keep == drop:
        raise CmdError("two different papers are needed")
    return sheet(ctx, ctx.tr("合并重复论文：保留第一篇，第二篇的分组、用途、项目、摘录和高亮移过去，第二篇进回收站"), [keep, drop],
                 warn=ctx.tr("第二篇的笔记留在回收站里那份文件夹中"), confirm=True)


@command("merge_papers", "costly", "merge_papers(keep_id, drop_id) — two records of one work: move groups, purposes, projects, excerpts "
         "and highlights to the kept one and put the other in the trash.", preview=_merge_preview, undo=_restore)
def merge_papers(ctx, args):
    from .. import trash

    keep, drop = int(args["keep_id"]), int(args["drop_id"])
    reg = ctx.registry
    with reg.transaction() as db:
        db.execute("INSERT OR IGNORE INTO paper_collections(paper_id, collection_id, added_at) "
                   "SELECT ?, collection_id, added_at FROM paper_collections WHERE paper_id=?", (keep, drop))
        for sql in ("UPDATE OR IGNORE evidence_entries SET paper_id=? WHERE paper_id=?",
                    "UPDATE annotations SET paper_id=? WHERE paper_id=?"):
            db.execute(sql, (keep, drop))
    try:
        reg.execute("INSERT OR IGNORE INTO paper_purposes(paper_id, tag, created_at) SELECT ?, tag, created_at FROM paper_purposes "
                    "WHERE paper_id=?", (keep, drop))
    except Exception:  # noqa: BLE001
        pass
    from .. import projects

    for p in projects.projects_of_paper(reg, drop):
        projects.link(reg, p["id"], "paper", keep, True)
    trash.delete_paper(ctx.pipeline, drop)
    return {"done": 1, "undo": {"ids": [drop]}}


# ------------------------------------------------------------------ new literature, imports
def _take_preview(ctx, args):
    from .cmd_change import _cands

    rows = _cands(ctx, args)
    dest = as_str(args, "dest", required=False, limit=10) or "trial"
    if dest not in ("trial", "library"):
        raise CmdError("dest must be trial or library")
    return {"title": (ctx.tr("收进试读区") if dest == "trial" else ctx.tr("直接收录")) + f" · {len(rows)}",
            "count": len(rows), "papers": [{"id": 0, "label": f"C{r['id']} · {(r['title'] or '')[:90]}"} for r in rows],
            "detail": ctx.tr("会找合法的开放获取 PDF 下载并生成卡片；找不到的建成缺 PDF 论文"), "cost": estimate(ctx, len(rows), 15000, 2500)}


@command("take_in", "costly", "take_in(candidate_ids, dest?: trial|library) — take new-literature candidates in (download legal OA PDFs, make cards).",
         preview=_take_preview)
def take_in(ctx, args):
    from .. import tracking
    from .cmd_change import _cands

    dest = as_str(args, "dest", required=False, limit=10) or "trial"
    n = 0
    for r in _cands(ctx, args):
        try:
            tracking.take_in_background(ctx.pipeline, r["id"], dest)
            n += 1
        except ValueError:
            pass
    return {"done": n, "url": "/tracking"}


def _imp_preview(ctx, args):
    from .. import id_import

    found = id_import.parse_ids(as_str(args, "text", limit=40000))
    if not found:
        raise CmdError("no DOI, PMID, PMCID or arXiv id in the text")
    return {"title": ctx.tr("按编号添加论文") + f" · {len(found)}", "count": len(found),
            "papers": [{"id": 0, "label": f"{k} {v}"} for k, v in found[:200]],
            "detail": ctx.tr("进文献库；有免费全文的下载并生成卡片，没有的建成缺 PDF 论文"), "cost": estimate(ctx, len(found), 15000, 2500)}


@command("import_ids", "costly", "import_ids(text) — add papers by DOI / PMID / PMCID / arXiv id (into the library).", preview=_imp_preview)
def import_ids(ctx, args):
    from .. import id_import

    job = id_import.start(ctx.pipeline, as_str(args, "text", limit=40000))
    return {"done": job.get("total", 0), "url": "/?c=recent"}


def _run_tracking_preview(ctx, args):
    return sheet(ctx, ctx.tr("立即运行一次新文献追踪"), cost=estimate(ctx, 2, 20000, 3000))


@command("run_tracking", "costly", "run_tracking() — check every new-literature source now.", preview=_run_tracking_preview)
def run_tracking(ctx, args):
    from .. import tracking

    _bg("tracking", tracking.run, ctx.pipeline, True)
    return {"done": 1, "url": "/tracking"}


def _scr_preview(ctx, args):
    from .. import screening

    lens = screening.get(ctx.registry, as_int(args, "lens_id"))
    if lens is None:
        raise CmdError("no such lens")
    n = as_int(args, "n", 300, 1, 2000)
    est = screening.estimate(ctx.pipeline, n)
    cost = (ctx.tr("约 {n} 次订阅调用").replace("{n}", str(est["calls"])) if est.get("subscription")
            else f"{est['calls']} × · ${est['cost']:.3f}")
    return sheet(ctx, ctx.tr("AI 筛选视角打分") + f"「{lens['name']}」· {n}", cost=cost)


@command("screen_lens", "costly", "screen_lens(lens_id, n?=300) — score new-literature candidates with an AI screening lens.",
         preview=_scr_preview)
def screen_lens(ctx, args):
    from .. import screening

    screening.start(ctx.pipeline, as_int(args, "lens_id"), as_int(args, "n", 300, 1, 2000))
    return {"done": 1, "url": "/tracking"}


# ------------------------------------------------------------------ writing, asking, summaries
def _ask_preview(ctx, args):
    return sheet(ctx, ctx.tr("向文献库提问，答案存进问答") + f"：{as_str(args, 'question', limit=300)[:80]}",
                 cost=estimate(ctx, 2, 25000, 2500))


@command("ask_library", "costly", "ask_library(question, scope?: p:<project>|c:<group>|f:<field>|star|u:<tag>) — an answer from the library with sources, saved on the Q&A page.",
         preview=_ask_preview)
def ask_library(ctx, args):
    from .. import qa

    r = qa.ask(ctx.config, ctx.registry, ctx.pipeline.llm, as_str(args, "question", limit=2000),
               as_str(args, "scope", required=False, limit=40))
    try:
        qa.write_md(ctx.config.knowledge_dir, ctx.registry, r)
    except Exception:  # noqa: BLE001
        pass
    return {"done": 1, "url": f"/qa?id={r.get('id', '')}".rstrip("="), "text": (r.get("answer") or "")[:3000]}


def _write_preview(ctx, args):
    ids = paper_ids(ctx, args) if args.get("paper_ids") or args.get("paper_id") else []
    scope = as_str(args, "scope", required=False, limit=40)
    if not ids and not scope:
        raise CmdError("give paper_ids or a scope")
    return sheet(ctx, ctx.tr("用卡片写一段（带引用）") + f"：{as_str(args, 'topic', limit=300)[:80]}", ids,
                 cost=estimate(ctx, 1, 30000, 3000))


@command("write_paragraph", "costly", "write_paragraph(topic, paper_ids? or scope?, style?: author_year|numbered) — a paragraph from the cards, with citations; opens on the writing page.",
         preview=_write_preview)
def write_paragraph(ctx, args):
    from .. import writing

    ids = paper_ids(ctx, args) if args.get("paper_ids") or args.get("paper_id") else None
    d = writing.write(ctx.config, ctx.registry, ctx.pipeline.llm, as_str(args, "topic", limit=2000),
                      as_str(args, "scope", required=False, limit=40), ids,
                      **({"style": args["style"]} if args.get("style") in ("author_year", "numbered") else {}))
    did = d.get("id") if isinstance(d, dict) else None
    return {"done": 1, "url": f"/write?id={did}" if did else "/write"}


def _sum_preview(ctx, args):
    from .. import takeaways

    scope = as_str(args, "scope", required=False, limit=10) or "today"
    if scope not in ("today", "week", "month", "all"):
        raise CmdError("scope must be today, week, month or all")
    recs = takeaways.records(ctx.config, ctx.registry, scope=scope, project=as_int(args, "project_id", 0) or None)
    if not recs:
        raise CmdError("nothing recorded in this period")
    est = takeaways.estimate(ctx.config, recs, scope)
    return sheet(ctx, ctx.tr("整理笔记并存成随笔") + f" · {scope} · {len(recs)}", cost=f"${est['cost']:.3f}" if est.get("cost") else estimate(ctx, 1))


@command("summarize_notes", "costly", "summarize_notes(scope?: today|week|month|all, project_id?) — what was learned and what is still open, saved as a jot.",
         preview=_sum_preview, undo=lambda ctx, d: d.get("id") and __import__("papermap.notecards", fromlist=["x"]).delete_jot(
             ctx.config.knowledge_dir, d["id"], ctx.config.data_dir / "trash" / "notes") and "")
def summarize_notes(ctx, args):
    from .. import projects, takeaways

    scope = as_str(args, "scope", required=False, limit=10) or "today"
    pid = as_int(args, "project_id", 0) or None
    recs = takeaways.records(ctx.config, ctx.registry, scope=scope, project=pid)
    r = takeaways.generate(ctx.config, ctx.pipeline.llm, recs, scope)
    name = (projects.get(ctx.registry, pid) or {"name": ""})["name"] if pid else ""
    saved = takeaways.save(ctx.config, r["text"], scope=scope, project_name=name)
    return {"done": 1, "url": "/notes", "undo": {"id": (saved or {}).get("id")}}


def _consol_preview(ctx, args):
    f = ctx.registry.field_by_slug(as_str(args, "field", limit=80))
    if f is None:
        raise CmdError("no such field")
    return sheet(ctx, ctx.tr("学科整合：重写概述与进展（旧版本保留）") + f"「{f['name_zh']}」", cost=estimate(ctx, 1, 40000, 4000))


@command("consolidate_field", "costly", "consolidate_field(field: slug) — rewrite a field page's overview and progress summary.",
         preview=_consol_preview)
def consolidate_field(ctx, args):
    from .. import consolidate

    slug = as_str(args, "field", limit=80)
    _bg("consolidate", lambda p, s: consolidate.run(p.llm, p.config, p.registry, s), ctx.pipeline, slug)
    return {"done": 1, "url": f"/field/{slug}"}


def _hb_preview(ctx, args):
    f = ctx.registry.field_by_slug(as_str(args, "field", limit=80))
    if f is None:
        raise CmdError("no such field")
    return sheet(ctx, ctx.tr("生成学习手册") + f"「{f['name_zh']}」", cost=estimate(ctx, 2, 30000, 6000))


@command("generate_handbook", "costly", "generate_handbook(field: slug) — write (or rewrite) the field's handbook.", preview=_hb_preview)
def generate_handbook(ctx, args):
    slug = as_str(args, "field", limit=80)
    _bg("handbook", lambda p, s: p.generate_handbook(s), ctx.pipeline, slug)
    return {"done": 1, "url": f"/handbook/{slug}"}


def _doi_preview(ctx, args):
    pid = paper_ids(ctx, args)[0]
    if ctx.registry.get_paper(pid)["status"] != "doi_unverified":
        raise CmdError("this paper's DOI is not waiting for confirmation")
    doi = as_str(args, "doi", required=False, limit=200)
    return sheet(ctx, (ctx.tr("确认 DOI") + f" {doi}") if doi else ctx.tr("按无 DOI 处理"), [pid],
                 ctx.tr("之后生成卡片"), cost=estimate(ctx, 1, 15000, 2500))


@command("resolve_doi", "costly", "resolve_doi(paper_id, doi? — omit for 'no DOI') — settle a paper whose DOI was not verified, then make its card.",
         preview=_doi_preview)
def resolve_doi(ctx, args):
    pid = paper_ids(ctx, args)[0]
    _bg("doi", ctx.pipeline.resolve_unverified, pid, as_str(args, "doi", required=False, limit=200) or None)
    return {"done": 1}


def _squad_preview(ctx, args):
    if "squad_estimate" not in HOOKS:
        raise CmdError("agent squads are not available here")
    est = HOOKS["squad_estimate"](_squad_body(ctx, args))
    return sheet(ctx, ctx.tr("运行智能体小队") + f" · {args.get('template', 'review')}", detail=as_str(args, "goal", required=False, limit=300),
                 cost=est)


def _squad_body(ctx, args):
    body = {"template": as_str(args, "template", required=False, limit=20) or "review",
            "goal": as_str(args, "goal", required=False, limit=2000)}
    if args.get("question_ids"):
        body["question_ids"] = args["question_ids"]
    if args.get("paper_id"):
        body["paper_id"] = paper_ids(ctx, args)[0]
    if args.get("cap_usd") is not None:
        body["cap_usd"] = args["cap_usd"]
    return body


@command("run_squad", "costly",
         "run_squad(template: review|check|triage|deep, goal?, question_ids? (check), paper_id? (deep), cap_usd?) — start an agent squad.",
         preview=_squad_preview)
def run_squad(ctx, args):
    if "squad" not in HOOKS:
        raise CmdError("agent squads are not available here")
    rid = HOOKS["squad"](_squad_body(ctx, args))
    return {"done": 1, "url": f"/squad/{rid}"}


# ------------------------------------------------------------------ PROPOSE: knowledge the user confirms by running the sheet
def _question(ctx, args):
    q = ctx.registry.one("SELECT * FROM evidence_questions WHERE id=? AND status='active'", (as_int(args, "question_id"),))
    if q is None:
        raise CmdError("no such research question (list_questions)")
    return q


def _ex_preview(ctx, args):
    from .. import evidence

    q = _question(ctx, args)
    pid = paper_ids(ctx, args)[0]
    quote = as_str(args, "quote", limit=1500)
    stance = as_str(args, "stance", limit=10)
    if stance not in ("supports", "opposes", "pending"):
        raise CmdError("stance must be supports, opposes or pending")
    evidence.valid_dimension(args.get("dimension") or "general")
    _, p, _ = _locate(ctx, pid, quote, as_int(args, "page", 0))
    return sheet(ctx, ctx.tr("记一条证据摘录") + f"「{q['title'][:50]}」· {stance} · p.{p + 1}", [pid],
                 f"“{quote[:300]}”\n{as_str(args, 'note', required=False, limit=400)}")


@command("add_excerpt", "propose",
         "add_excerpt(question_id, paper_id, quote, stance: supports|opposes|pending, dimension?, note?, page?) — an evidence "
         "excerpt; the quote must be VERBATIM from the PDF (checked).", preview=_ex_preview,
         undo=lambda ctx, d: ctx.registry.execute("DELETE FROM evidence_entries WHERE id=?", (d["id"],)) and "")
def add_excerpt(ctx, args):
    from .. import evidence

    q = _question(ctx, args)
    pid = paper_ids(ctx, args)[0]
    quote = as_str(args, "quote", limit=1500)
    pdf, p, rects = _locate(ctx, pid, quote, as_int(args, "page", 0))
    r = evidence.add_entry(ctx.registry, q["id"], "", pid, p, evidence.document_revision(pdf), rects, quote, "native",
                           as_str(args, "stance", limit=10), as_str(args, "note", required=False, limit=600),
                           args.get("dimension") or "general")
    return {"done": 1 if r.get("created") else 0, "skipped": 0 if r.get("created") else 1,
            "undo": {"id": r["id"]} if r.get("created") else None}


def _jd_preview(ctx, args):
    q = _question(ctx, args)
    return sheet(ctx, ctx.tr("改写当前判断") + f"「{q['title'][:60]}」",
                 detail=(ctx.tr("原来：") + (q["judgment"] or "—")[:300] + "\n" + ctx.tr("改为：") + as_str(args, "text", limit=3000)[:600]))


@command("set_judgment", "propose", "set_judgment(question_id, text) — rewrite the current judgment of a research question (cite [E#]/[P#]).",
         preview=_jd_preview,
         undo=lambda ctx, d: ctx.registry.execute("UPDATE evidence_questions SET judgment=?, judgment_at=? WHERE id=?",
                                                  (d["text"], d["at"], d["id"])) and "")
def set_judgment(ctx, args):
    q = _question(ctx, args)
    ctx.registry.execute("UPDATE evidence_questions SET judgment=?, judgment_at=? WHERE id=?",
                         (as_str(args, "text", limit=3000), now_iso(), q["id"]))
    return {"done": 1, "undo": {"id": q["id"], "text": q["judgment"], "at": q["judgment_at"]}}


def _gap_preview(ctx, args):
    q = _question(ctx, args)
    return sheet(ctx, ctx.tr("记一个证据缺口") + f"「{q['title'][:60]}」", detail=as_str(args, "text", limit=300))


@command("add_gap", "propose", "add_gap(question_id, text, terms?: [str]) — what evidence is still missing for a question.",
         preview=_gap_preview, undo=lambda ctx, d: __import__("papermap.gaps", fromlist=["x"]).delete_gap(ctx.registry, d["id"]) or "")
def add_gap(ctx, args):
    from .. import gaps

    gaps.ensure_schema(ctx.registry)
    q = _question(ctx, args)
    gid = gaps.add_gap(ctx.registry, q["id"], as_str(args, "text", limit=300), args.get("terms") or None)
    try:
        gaps.scan_library(ctx.registry, gid)
    except Exception:  # noqa: BLE001
        pass
    return {"done": 1, "undo": {"id": gid}}


def _q_preview(ctx, args):
    title = as_str(args, "title", limit=300)
    if ctx.registry.one("SELECT 1 FROM evidence_questions WHERE title=? AND status='active'", (title,)):
        raise CmdError("this question exists already")
    return sheet(ctx, ctx.tr("新建研究问题") + f"「{title}」", detail=as_str(args, "rationale", required=False, limit=400))


def _q_undo(ctx, d):
    if not ctx.registry.one("SELECT 1 FROM evidence_entries WHERE question_id=?", (d["id"],)):
        ctx.registry.execute("UPDATE evidence_questions SET status='rejected' WHERE id=?", (d["id"],))
    return ""


@command("create_question", "propose",
         "create_question(title, rationale?, fields?: [slug], project_id?) — a new research question, attached to fields or a project.",
         preview=_q_preview, undo=_q_undo)
def create_question(ctx, args):
    from .. import evidence, projects, questions

    qid = evidence.create_question(ctx.registry, as_str(args, "title", limit=300))
    for slug in args.get("fields") or []:
        f = ctx.registry.field_by_slug(str(slug))
        if f:
            questions.link_field(ctx.registry, qid, f["id"], True)
    if args.get("project_id"):
        projects.link(ctx.registry, as_int(args, "project_id"), "question", qid, True)
    return {"done": 1, "undo": {"id": qid}, "url": f"/evidence?question={qid}"}


def _ov_preview(ctx, args):
    q = _question(ctx, args)
    v = as_str(args, "verdict", limit=20)
    if v not in ("same", "partial", "distinct", "citation", "uncertain"):
        raise CmdError("verdict must be same, partial, distinct, citation or uncertain")
    a, b = paper_ids(ctx, {"paper_ids": [args.get("paper_a"), args.get("paper_b")]})
    return sheet(ctx, ctx.tr("记录数据重叠判断") + f" · {v}", [a, b], detail=q["title"][:80])


@command("record_overlap", "propose",
         "record_overlap(question_id, paper_a, paper_b, verdict: same|partial|distinct|citation|uncertain, kind: geo|sra|ega|arrayexpress|cngb|gsa|dbgap|pride|tcga, accession, note?) — whether two papers use the same samples.",
         preview=_ov_preview)
def record_overlap(ctx, args):
    from .. import evidence_links

    q = _question(ctx, args)
    try:
        evidence_links.save_overlap(ctx.registry, q["id"], {
            "paper_a": int(args["paper_a"]), "paper_b": int(args["paper_b"]), "decision": args["verdict"],
            "kind": args.get("kind") or "", "accession": args.get("accession") or "",
            "note": as_str(args, "note", required=False, limit=600)})
    except (ValueError, LookupError, KeyError) as exc:
        raise CmdError(str(exc)) from exc
    return {"done": 1}
