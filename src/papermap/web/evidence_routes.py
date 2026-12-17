"""Question-oriented evidence notebooks and revision-checked reader anchors."""
from __future__ import annotations

import json
import logging
import secrets

import pymupdf
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from .. import evidence, evidence_capture, evidence_links, i18n, notelinks, versions
from ..llm import BudgetExceeded, LLMNotConfigured
from ..registry import now_iso
from .. import gaps as gapmod
from .. import questions as qmod
from .. import updates as upd

log = logging.getLogger(__name__)


def mount_evidence(app, config, registry, render, csrf_token, reader_pdf, llm):
    def check(body):
        csrf = body.get("csrf")
        if not isinstance(csrf, str) or not secrets.compare_digest(csrf.encode(), csrf_token.encode()):
            raise HTTPException(403, "请刷新页面后重试。")

    def problem(message, status=400):
        message = i18n.translate(i18n.config_language(config), str(message))
        return JSONResponse({"ok": False, "message": message}, status_code=status)

    def get_question(qid):
        row = registry.one("SELECT * FROM evidence_questions WHERE id=?", (qid,)) if 0 < qid < 2**63 else None
        if not row:
            raise HTTPException(404, "未找到这个研究问题。")
        return row

    @app.get("/evidence", response_class=HTMLResponse)
    def notebook(request: Request, question: int = 0, view: str = ""):
        topics = evidence.questions(registry)
        selected = get_question(question) if question else (topics[0] if topics else None)
        comparing = view == "compare" and selected is not None
        comparison = evidence.question_comparison(registry, selected["id"]) if comparing else None
        if comparing and comparison is None:
            raise HTTPException(404, "未找到这个研究问题。")
        items = evidence.get_entries(registry, selected["id"]) if selected and not comparing else []
        linked = qmod.question_fields(registry, selected["id"]) if selected else []
        all_fields = registry.query("SELECT id, slug, name_zh, axis FROM fields WHERE status='active' "
                                    "ORDER BY axis, sort_order, name_zh")
        return render(request, "evidence.html", questions=topics, selected=selected, entries=items,
                      comparison=comparison, dimensions=evidence.DIMENSIONS,
                      overlaps=evidence_links.overlap_groups(registry, selected["id"]) if comparing else [],
                      linked_fields=linked, all_fields=all_fields,
                      update_cards=upd.for_question(registry, selected["id"]) if selected and not comparing else [],
                      update_outcomes=upd.OUTCOMES,
                      gaps=gapmod.for_question(registry, selected["id"]) if selected else [],
                      jot_links=notelinks.jots_linking(config.knowledge_dir, {f"questions/{selected['id']}"})
                      if selected and not comparing else [],
                      stances=evidence.STANCES, sources=evidence.SOURCES, anchor_path=evidence.anchor_path)

    @app.get("/evidence/{qid}.md")
    def export(request: Request, qid: int):
        topic = get_question(qid)
        text = evidence.export_markdown(topic["title"], evidence.get_entries(registry, qid), str(request.base_url))
        return Response(text, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="papermap-evidence-{qid}.md"'})

    @app.get("/api/evidence/questions")
    def question_list():
        labels = {key: i18n.translate(i18n.config_language(config), label) for key, label in evidence.DIMENSIONS.items()}
        return {"ok": True, "questions": [dict(q) for q in evidence.questions(registry)], "dimensions": labels}

    @app.post("/api/evidence/questions/{qid}/judgment")
    def save_judgment(qid: int, body: dict):
        check(body)
        get_question(qid)
        value, previous = body.get("judgment"), body.get("previous")
        if not isinstance(value, str) or len(value) > 12000 or not isinstance(previous, str):
            return problem("当前判断最多可输入 12000 个字符。")
        value = value.strip()
        saved = registry.execute(
            "UPDATE evidence_questions SET judgment_at=CASE WHEN judgment=? THEN judgment_at ELSE ? END, judgment=? "
            "WHERE id=? AND status='active' AND judgment IN (?,?)",
            (value, now_iso(), value, qid, previous, value))
        if not saved.rowcount:
            return problem("这个问题已在别处更新，请保留你的草稿，刷新后再保存。", 409)
        return {"ok": True, "judgment": value}

    @app.post("/api/evidence/questions")
    def new_question(body: dict):
        check(body)
        try:
            return {"ok": True, "id": evidence.create_question(registry, body.get("title"))}
        except ValueError as exc:
            return problem(exc)

    def pdf_of(pid):
        try:
            return reader_pdf(pid)
        except HTTPException:
            return None

    @app.post("/api/evidence/find")
    def find_passages(body: dict):
        """The PDF's own sentences behind the pages an answer cites (evidence_capture.py)."""
        check(body)
        try:
            items = evidence_capture.find(registry, llm, pdf_of, body.get("items"))
        except ValueError as exc:
            return problem(exc)
        lang = i18n.config_language(config)
        return {"ok": True, "items": [dict(it, problem=i18n.translate(lang, it["problem"])) for it in items]}

    @app.post("/api/evidence/keep")
    def keep_passages(body: dict):
        check(body)
        try:
            return {"ok": True, **evidence_capture.keep(registry, pdf_of, body.get("question_id", 0), body.get("question_title"), body.get("items"))}
        except ValueError as exc:
            return problem(exc)

    @app.post("/api/evidence/suggest")
    def suggest_questions(body: dict):
        check(body)
        papers = body.get("papers")
        try:
            return {"ok": True, "questions": evidence_capture.suggest(config, registry, llm, str(body.get("passage") or ""),
                                                                      papers if isinstance(papers, list) else ())}
        except LLMNotConfigured:
            return problem("还没有连接模型，请先在「设置 → AI 服务」里配置。")
        except (ValueError, BudgetExceeded) as exc:
            return problem(exc)
        except Exception:  # noqa: BLE001 - invalid answer, or the connection dropped
            log.exception("suggesting research questions failed")
            return problem("模型这次没有给出问题，请再试一次。", 502)

    @app.post("/api/evidence/questions/{qid}/dataset-overlap")
    def save_dataset_overlap(qid: int, body: dict):
        check(body)
        get_question(qid)
        try:
            evidence_links.save_overlap(registry, qid, body)
        except ValueError as exc:
            return problem(exc)
        return {"ok": True}

    @app.post("/api/evidence/questions/{qid}/fields")
    def question_field(qid: int, body: dict):
        check(body)
        get_question(qid)
        fid = body.get("field_id")
        if type(fid) is not int:
            return problem("请选择学科。")
        try:
            qmod.link_field(registry, qid, fid, bool(body.get("on", True)))
        except ValueError as exc:
            return problem(exc)
        return {"ok": True, "fields": qmod.question_fields(registry, qid)}

    @app.post("/api/evidence/questions/{qid}/status")
    def question_status(qid: int, body: dict):
        check(body)
        get_question(qid)
        try:
            qmod.set_status(registry, qid, str(body.get("status", "")), body.get("title"))
        except ValueError as exc:
            return problem(exc)
        return {"ok": True}

    @app.post("/api/reader/{pid}/evidence")
    def add(pid: int, body: dict):
        check(body)
        if not 0 < pid < 2**63:
            raise HTTPException(404)
        path = reader_pdf(pid)
        revision = evidence.document_revision(path)
        if body.get("revision") != revision:
            return problem("PDF 版本已更换，请重新打开论文并选取原文。", 409)
        page, qid = body.get("page"), body.get("question_id", 0)
        if type(qid) is not int or not 0 <= qid < 2**63:
            return problem("请选择研究问题。")
        try:
            with pymupdf.open(path) as doc:
                if type(page) is not int or not 0 <= page < len(doc):
                    return problem("PDF 页码无效。")
                pdf_page = doc[page]
                bounds = pdf_page.rect
                rects = evidence.validate_rects(body.get("rects"), bounds.width, bounds.height)
                preview = None
                if body.get("source") == "region":
                    crop = pymupdf.Rect(rects[0])
                    if len(rects) != 1 or min(crop.width, crop.height) < 2:
                        return problem("请重新框选图表区域。")
                    scale = min(2.0, 1280 / max(crop.width, crop.height))
                    preview = pdf_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=crop,
                                                 colorspace=pymupdf.csRGB, alpha=False).tobytes("png")
                    if evidence.document_revision(path) != revision:
                        return problem("PDF 版本已更换，请重新打开论文并选取原文。", 409)
            result = evidence.add_entry(registry, qid, body.get("question_title"), pid, page, revision, rects,
                                        body.get("quote"), body.get("source"), body.get("stance", "pending"),
                                        body.get("note", ""), body.get("dimension", "general"),
                                        region_label=body.get("region_label", ""), preview=preview)
            return {"ok": True, **result}
        except ValueError as exc:
            return problem(exc)

    @app.get("/api/evidence/entries/{eid}/preview.png")
    def preview_region(eid: int):
        if not 0 < eid < 2**63:
            raise HTTPException(404)
        row = registry.one("SELECT r.png FROM evidence_entries e JOIN evidence_region_previews r "
                           "ON e.revision=r.revision AND e.page=r.page AND e.rects_json=r.rects_json "
                           "JOIN papers p ON p.id=e.paper_id WHERE e.id=? AND e.source='region' "
                           "AND p.status!='ignored'", (eid,))
        if row is None:
            raise HTTPException(404)
        return Response(content=row["png"], media_type="image/png", headers={"Cache-Control": "private, no-store"})

    @app.get("/api/reader/{pid}/evidence/{eid}")
    def anchor(pid: int, eid: int):
        if not 0 < eid < 2**63 or not 0 < pid < 2**63:
            raise HTTPException(404)
        row = registry.one("SELECT * FROM evidence_entries WHERE id=? AND paper_id=?", (eid, pid))
        if not row:
            raise HTTPException(404, "未找到这条摘录，请在证据笔记中查看。")
        pv = None
        if evidence.document_revision(reader_pdf(pid)) != row["revision"]:
            pv = versions.find_revision(config.knowledge_dir, registry, pid, row["revision"])
            if pv is None:
                raise HTTPException(409, "PDF 版本已更换，请对照笔记重新核对摘录位置。")
        return {"ok": True, "id": eid, "pv": pv, "question_id": row["question_id"], "page": row["page"],
                "rects": json.loads(row["rects_json"]), "quote": row["quote"], "source": row["source"],
                "region_label": row["region_label"]}

    @app.get("/api/reader/{pid}/update/{cid}/{k}")
    def update_anchor(pid: int, cid: int, k: int):
        if not 0 < cid < 2**63 or not 0 < pid < 2**63:
            raise HTTPException(404)
        row = upd.anchor(registry, cid, pid, k)
        if row is None:
            raise HTTPException(404, "未找到这句原文，请回到论文的「变化」标签查看。")
        pv = None
        if evidence.document_revision(reader_pdf(pid)) != row["revision"]:
            pv = versions.find_revision(config.knowledge_dir, registry, pid, row["revision"])
            if pv is None:
                raise HTTPException(409, "PDF 版本已更换，请重新生成这张更新卡。")
        return {"ok": True, "id": f"u{cid}-{k}", "pv": pv, "question_id": row["question_id"], "page": row["page"],
                "rects": row["rects"], "quote": row["quote"], "source": "native", "back": f"/?id={pid}"}

    @app.post("/api/evidence/entries/{eid}/{action}")
    def edit_entry(eid: int, action: str, body: dict):
        check(body)
        if not 0 < eid < 2**63:
            raise HTTPException(404)
        if action == "reuse":
            try:
                return {"ok": True, **evidence_links.reuse_entry(registry, eid, body)}
            except LookupError as exc:
                return problem(exc, 404)
            except ValueError as exc:
                return problem(exc)
        if action == "delete":
            # A repeated delete after a lost response has the same outcome.
            registry.execute("DELETE FROM evidence_entries WHERE id=?", (eid,))
        elif action == "update":
            try:
                stance, note = evidence.valid_note(body.get("stance"), body.get("note"))
                dimension = evidence.valid_dimension(body["dimension"]) if "dimension" in body else None
            except ValueError as exc:
                return problem(exc)
            if not registry.execute("UPDATE evidence_entries SET stance=?,note=?,dimension=COALESCE(?,dimension) WHERE id=?",
                                    (stance, note, dimension, eid)).rowcount:
                raise HTTPException(404, "未找到这条证据。")
        else:
            raise HTTPException(404)
        return {"ok": True}
