"""Note cards of one paper ("My notes") and the library-wide jots page (随笔)."""
from __future__ import annotations

import re

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from .. import evidence, figspec, library, notecards, notelinks, search
from .. import gaps as gapmod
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
                            "title": p["title"] or "", "url": f"/?id={p['id']}"})
        return out

    def other_links(text: str) -> list[dict]:
        """Fields and research questions a jot links to, as chips."""
        out = []
        for target in sorted(notelinks._targets(text)):  # noqa: SLF001
            kind, _, key = target.partition("/")
            if kind == "fields" and key:
                f = registry.field_by_slug(key)
                if f is not None:
                    out.append({"kind": "field", "label": f["name_zh"], "title": f["name_en"] or "", "url": f"/field/{key}"})
            elif kind == "projects" and key.isdigit():
                pr = registry.one("SELECT name FROM research_projects WHERE id=?", (int(key),)) if registry.one(
                    "SELECT 1 FROM sqlite_master WHERE name='research_projects'") else None
                if pr is not None:
                    out.append({"kind": "project", "label": "◆ " + pr["name"][:40], "title": pr["name"],
                                "url": f"/project/{key}"})
            elif kind == "questions" and key.isdigit():
                qn = registry.one("SELECT title FROM evidence_questions WHERE id=?", (int(key),)) if registry.one(
                    "SELECT 1 FROM sqlite_master WHERE name='evidence_questions'") else None
                if qn is not None:
                    out.append({"kind": "question", "label": "? " + qn["title"][:40], "title": qn["title"],
                                "url": f"/evidence?question={key}"})
        return out

    def owners() -> dict:
        return {r["kb_path"][:-3].split("/")[-1]: r for r in registry.query(
            "SELECT id, title, first_author, year, kb_path FROM papers WHERE kb_path IS NOT NULL AND status!='ignored'")}

    def jot_view(j: dict, own: dict) -> dict:
        papers = paper_links(j["body"], own)
        return {**card_view(j), "updated": j["updated"], "papers": papers, "links": papers + other_links(j["body"])}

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

    @app.post("/api/figure/jot")
    async def figure_jot(request: Request):
        """Save a figure from an AI answer as a jot (随笔); the figure is kept as its description and re-drawn."""
        body = await json_body(request)
        from datetime import date

        try:
            text = figspec.jot_body(str(body.get("spec") or ""), str(body.get("title") or ""),
                                    str(body.get("path") or ""), config.output_language == "en", date.today().isoformat())
        except figspec.FigureError as e:
            return {"ok": False, "error": str(e)}
        jot = await run_in_threadpool(notecards.add_jot, config.knowledge_dir, text)
        return {"ok": bool(jot), "id": jot["id"] if jot else None}

    @app.post("/api/jots/delete")
    async def jot_delete(request: Request):
        body = await json_body(request)
        jid = str(body.get("id") or "")
        if not re.fullmatch(r"[0-9a-z]{1,16}", jid):
            return {"ok": False}
        ok = await run_in_threadpool(notecards.delete_jot, config.knowledge_dir, jid,
                                     trash_dir(config.data_dir) / "notes")
        return {"ok": ok}

    @app.get("/api/jots/questions")
    def jot_questions():
        return {"questions": [{"id": r["id"], "title": r["title"]} for r in evidence.questions(registry)]}

    @app.post("/api/jots/promote")
    async def jot_promote(request: Request):
        """Turn a jot into a research question, or an evidence gap under one; the jot then links to it."""
        body = await json_body(request)
        jot = notecards.get_jot(config.knowledge_dir, str(body.get("id") or ""))
        if jot is None:
            raise HTTPException(404)
        text = str(body.get("text") or "").strip()
        try:
            if body.get("as") == "gap":
                qid = int(body.get("question") or 0)
                gid = gapmod.add_gap(registry, qid, text)
                qtitle = registry.one("SELECT title FROM evidence_questions WHERE id=?", (qid,))["title"]
                result = {"question": qid, "gap": gid, "url": f"/evidence?question={qid}#gaps"}
            else:
                qid = evidence.create_question(registry, text)
                qtitle = text
                result = {"question": qid, "url": f"/evidence?question={qid}"}
        except (ValueError, TypeError) as exc:
            return {"ok": False, "message": str(exc)}
        link = f"[[questions/{qid}|{qtitle.replace(']', '').replace('|', '/')[:80]}]]"
        if link.split("|")[0] not in jot["body"]:
            saved = await run_in_threadpool(notecards.save_jot, config.knowledge_dir, jot["id"],
                                            jot["body"] + "\n\n→ " + link, finish=not jot["draft"])
            jot = saved or jot
        return {"ok": True, **result, "jot": jot_view(jot, owners())}

    @app.get("/api/jots/link/{paper_id}")
    def jot_link(paper_id: int):
        """The [[link]] a new jot starts with when it is written while reading this paper."""
        row = registry.get_paper(paper_id)
        if row is None or not row["kb_path"]:
            raise HTTPException(404)
        who = f"{row['first_author'] or '?'} {row['year'] or ''}".strip()
        return {"insert": f"[[{row['kb_path'][:-3]}|{who}]]", "label": who}
