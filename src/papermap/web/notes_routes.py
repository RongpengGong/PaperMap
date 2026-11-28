"""Note cards of one paper ("My notes") and the library-wide jots page (随笔)."""
from __future__ import annotations

import re

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from .. import library, notecards, notelinks, search
from ..trash import trash_dir


def mount_notes(app, config, registry, render, json_body, md_html, background):
    def card_view(c: dict) -> dict:
        return {"id": c["id"], "created": c["created"], "draft": bool(c.get("draft")), "body": c["body"],
                "html": md_html(c["body"]), "when": notecards.when(c["created"])}

    def notes_file(paper_id: int):
        row = registry.get_paper(paper_id)
        if row is None or not row["kb_path"] or row["kb_path"].count("/") < 2:
            raise HTTPException(404)
        return row, library.notes_path(config.knowledge_dir, row["kb_path"])

    def reindex(paper_id: int) -> None:
        background("notes-index", search.index_notes, config.knowledge_dir, registry, paper_id)

    @app.post("/paper/{paper_id}/notes/card")
    async def note_card_save(paper_id: int, request: Request):
        """Autosave of the card being written or edited; `finish` closes it, so the next words start a new card."""
        body = await json_body(request)
        row, path = notes_file(paper_id)
        card = await run_in_threadpool(
            notecards.save_card, path, str(body.get("id") or "") or None, str(body.get("body", "")),
            finish=bool(body.get("finish")), title=row["title"] or "", language=config.output_language)
        reindex(paper_id)
        return {"ok": True, "card": card_view(card) if card else None}

    @app.post("/paper/{paper_id}/notes/card/delete")
    async def note_card_delete(paper_id: int, request: Request):
        body = await json_body(request)
        _, path = notes_file(paper_id)
        ok = await run_in_threadpool(notecards.delete_card, path, str(body.get("id") or ""),
                                     trash_dir(config.data_dir) / "notes")
        reindex(paper_id)
        return {"ok": ok}

    # ------------------------------------------------------------------ jots
    def paper_links(text: str, owners: dict) -> list[dict]:
        out, seen = [], set()
        for target in notelinks._targets(text):  # noqa: SLF001
            stem = target.split("/")[-1].removesuffix(".notes")
            p = owners.get(stem)
            if p and p["id"] not in seen:
                seen.add(p["id"])
                out.append({"id": p["id"], "label": f"{p['first_author'] or '?'} {p['year'] or ''}".strip(),
                            "title": p["title"] or ""})
        return out

    def owners() -> dict:
        return {r["kb_path"][:-3].split("/")[-1]: r for r in registry.query(
            "SELECT id, title, first_author, year, kb_path FROM papers WHERE kb_path IS NOT NULL AND status!='ignored'")}

    def jot_view(j: dict, own: dict) -> dict:
        return {**card_view(j), "updated": j["updated"], "papers": paper_links(j["body"], own)}

    @app.get("/notes", response_class=HTMLResponse)
    def jots_page(request: Request, q: str = "", paper: int = 0):
        own = owners()
        jots = [jot_view(j, own) for j in notecards.list_jots(config.knowledge_dir)]
        mentioned: dict[int, dict] = {}
        for j in jots:
            for p in j["papers"]:
                mentioned.setdefault(p["id"], {**p, "n": 0})["n"] += 1
        shown = [j for j in jots if not j["draft"]]
        if paper:
            shown = [j for j in shown if any(p["id"] == paper for p in j["papers"])]
        if q.strip():
            words = [w.lower() for w in q.split()]
            shown = [j for j in shown if all(w in j["body"].lower() for w in words)]
        return render(request, "notes.html", jots=shown, draft=next((j for j in jots if j["draft"]), None),
                      total=sum(1 for j in jots if not j["draft"]), q=q, paper=paper,
                      mentioned=sorted(mentioned.values(), key=lambda p: (-p["n"], p["label"])),
                      folder=str(notecards.jots_dir(config.knowledge_dir)))

    @app.get("/api/jots")
    def jots_list(limit: int = 30):
        own = owners()
        jots = [jot_view(j, own) for j in notecards.list_jots(config.knowledge_dir)]
        return {"draft": next((j for j in jots if j["draft"]), None),
                "jots": [j for j in jots if not j["draft"]][:max(1, min(200, limit))]}

    @app.post("/api/jots")
    async def jot_save(request: Request):
        body = await json_body(request)
        jot = await run_in_threadpool(notecards.save_jot, config.knowledge_dir, str(body.get("id") or "") or None,
                                      str(body.get("body", "")), finish=bool(body.get("finish")))
        return {"ok": True, "jot": jot_view(jot, owners()) if jot else None}

    @app.post("/api/jots/delete")
    async def jot_delete(request: Request):
        body = await json_body(request)
        jid = str(body.get("id") or "")
        if not re.fullmatch(r"[0-9a-z]{1,16}", jid):
            return {"ok": False}
        ok = await run_in_threadpool(notecards.delete_jot, config.knowledge_dir, jid,
                                     trash_dir(config.data_dir) / "notes")
        return {"ok": ok}

    @app.get("/api/jots/link/{paper_id}")
    def jot_link(paper_id: int):
        """The [[link]] a new jot starts with when it is written while reading this paper."""
        row = registry.get_paper(paper_id)
        if row is None or not row["kb_path"]:
            raise HTTPException(404)
        who = f"{row['first_author'] or '?'} {row['year'] or ''}".strip()
        return {"insert": f"[[{row['kb_path'][:-3]}|{who}]]", "label": who}
