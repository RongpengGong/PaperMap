"""Keeping the piles small (0.2.47): the queue of papers without a PDF, and wrapping up a paper that has been read."""
from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from .. import i18n, library, missing_pdfs, notecards, search, trial
from ..registry import now_iso


def mount_flow(app, config, registry, pipeline, render, json_body, background):
    def msg(exc: Exception) -> str:
        return i18n.translate(i18n.config_language(config), str(exc))

    @app.get("/awaiting", response_class=HTMLResponse)
    def awaiting_page(request: Request):
        return render(request, "awaiting.html", groups=missing_pdfs.queue(registry),
                      recheck=missing_pdfs.recheck(pipeline).status())

    @app.post("/api/awaiting/recheck")
    async def awaiting_recheck(request: Request):
        body = await json_body(request)
        job = missing_pdfs.recheck(pipeline)
        if body.get("stop"):
            job.stop()
            return {"ok": True, **job.status()}
        return {"ok": True, **await run_in_threadpool(job.start)}

    @app.get("/api/awaiting/recheck")
    def awaiting_recheck_status():
        return {"ok": True, **missing_pdfs.recheck(pipeline).status()}

    @app.post("/api/awaiting/{paper_id}/drop")
    async def awaiting_drop(paper_id: int, request: Request):
        await json_body(request)
        try:
            await run_in_threadpool(missing_pdfs.drop, pipeline, paper_id)
        except (ValueError, OSError) as exc:
            return {"ok": False, "message": msg(exc)}
        return {"ok": True}

    @app.post("/api/reader/{paper_id}/finish")
    async def finish_reading(paper_id: int, request: Request):
        """The user has read to the end: mark it read, keep their sentence as a note, settle a trial paper."""
        body = await json_body(request)
        action = body.get("action")
        row = registry.get_paper(paper_id)
        if row is None or row["status"] == "ignored":
            raise HTTPException(404)
        if action not in ("read", "keep", "drop"):
            raise HTTPException(422)
        if action == "drop" and trial.evidence_count(registry, paper_id) and not body.get("confirm"):
            return {"ok": False, "confirm": True, "evidence": trial.evidence_count(registry, paper_id)}
        note = " ".join(str(body.get("note") or "").split())[:2000]
        if note and row["kb_path"]:
            await run_in_threadpool(notecards.append_card, library.notes_path(config.knowledge_dir, row["kb_path"]),
                                    note, row["title"] or "", config.output_language)
            background("notes-index", search.index_notes, config.knowledge_dir, registry, paper_id)
        registry.update_paper(paper_id, read_status="read", read_at=now_iso())
        try:
            if action == "keep":
                await run_in_threadpool(trial.keep, pipeline, paper_id)
            elif action == "drop":
                await run_in_threadpool(trial.drop, pipeline, paper_id)
        except (ValueError, OSError) as exc:
            return {"ok": False, "message": msg(exc)}
        return {"ok": True, "noted": bool(note and row["kb_path"])}
