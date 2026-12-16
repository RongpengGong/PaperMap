"""The AI that operates PaperMap (CLAUDE.md §21): plan an instruction, run or cancel its sheet, undo, history."""
from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from .. import chat
from ..assistant import batches, planner
from ..assistant import cmd_change, cmd_costly, cmd_open, cmd_read  # noqa: F401 - registers the commands
from ..assistant.core import COMMANDS, CmdError, Ctx
from ..llm import BudgetExceeded, LLMError, LLMNotConfigured
from ..registry import now_iso


def mount_assistant(app, config, registry, pipeline, md_html, json_body, render, tr):
    def ctx_for(request: Request, page: dict | None = None) -> Ctx:
        return Ctx(pipeline, tr, remote=bool(getattr(request.state, "remote", False)), page=page or {})

    def store_of(body: dict):
        pid = body.get("paper_id")
        if body.get("store") == "paper" and str(pid or "").isdigit():
            row = registry.get_paper(int(pid))
            if row is None or not row["kb_path"]:
                raise HTTPException(404)
            return chat.chat_path(config.knowledge_dir / row["kb_path"]), f"paper:{pid}"
        key = str(body.get("key") or "/").split("?")[0].split("#")[0][:200]
        if not key.startswith("/"):
            raise HTTPException(400)
        return chat.page_store(config.data_dir, key), f"page:{key}"

    def view(sheet: dict | None) -> dict | None:
        if not sheet:
            return None
        return {k: sheet.get(k) for k in ("id", "status", "summary", "preview_only", "created_at", "applied_at", "undone_at")} | {
            "steps": [{"cmd": s["cmd"], "level": s["level"], "undoable": s.get("undoable", False), **s["preview"]} for s in sheet["steps"]],
            "results": [{k: v for k, v in r.items() if k != "undo"} for r in (sheet.get("results") or [])],
            "confirm": any(s["level"] == "costly" or s["preview"].get("confirm") for s in sheet["steps"])
            or sum(s["preview"].get("count", 0) for s in sheet["steps"]) > 100,
        }

    app.state.assistant_sheet = lambda bid: view(batches.get(registry, int(bid)))

    @app.post("/api/assistant")
    async def assistant_plan(request: Request):
        body = await json_body(request)
        text = str(body.get("text") or "").strip()[:4000]
        if not text:
            return {"ok": False, "message": tr("请写下要做的事")}
        store, store_key = store_of(body)
        page = {"path": str(body.get("path") or "")[:300], "title": str(body.get("title") or "")[:200],
                "paper_id": body.get("paper_id") if str(body.get("paper_id") or "").isdigit() else None,
                "selected": [int(x) for x in (body.get("selected") or []) if str(x).isdigit()][:500],
                "list_c": str(body.get("list_c") or "")[:60]}
        ctx = ctx_for(request, page)
        data = chat.load(store)
        hist = [m for m in data["messages"] if m.get("role") in ("user", "assistant")]
        pending = None
        for m in reversed(data["messages"]):
            if m.get("sheet_id"):
                b = batches.get(registry, int(m["sheet_id"]))
                pending = b if b and b["status"] == "pending" else None
                break
        try:
            eff = chat.resolve(config, str(body.get("model") or "main"), str(body.get("effort") or ""))
            res = await run_in_threadpool(planner.plan, ctx, pipeline.llm, text, eff=eff, history=hist, pending=pending,
                                          store=store_key, force=bool(body.get("force")))
        except (LLMNotConfigured, BudgetExceeded, ValueError) as exc:
            return {"ok": False, "message": tr(str(exc))}
        except LLMError as exc:
            return {"ok": False, "message": tr("模型的回答无法解析，请换个说法再试。") + f" ({str(exc)[:120]})"}
        if res.get("question"):
            return {"ok": True, "question": True}
        user = {"role": "user", "content": text, "at": now_iso(), "turn": str(body.get("turn") or "")}
        reply = {"role": "assistant", "content": res.get("reply") or "", "at": now_iso(), "model": eff.get("model", ""),
                 "assistant": True}
        if res.get("sheet"):
            reply["sheet_id"] = res["sheet"]["id"]
        if res.get("open"):
            reply["open"] = res["open"]
        chat.append(store, user, reply)
        out = {"role": "assistant", "id": reply.get("id"), "content": reply["content"], "html": chat.page_links(md_html(reply["content"])),
               "model": reply["model"], "open": res.get("open"), "sheet": view(res.get("sheet")), "assistant": True}
        return {"ok": True, "user": user, "reply": out, "navigate": bool(res.get("open") and not res.get("sheet")
                                                                           and not res.get("ask"))}

    def sheet_or_404(bid: int) -> dict:
        b = batches.get(registry, bid) if 0 < bid < 2**63 else None
        if b is None:
            raise HTTPException(404)
        return b

    @app.get("/api/assistant/sheet/{bid}")
    def assistant_sheet(bid: int):
        return {"ok": True, "sheet": view(sheet_or_404(bid))}

    @app.post("/api/assistant/sheet/{bid}/run")
    async def assistant_run(bid: int, request: Request):
        body = await json_body(request)
        sheet_or_404(bid)
        skip = {int(x) for x in (body.get("skip") or []) if str(x).isdigit()}
        try:
            b = await run_in_threadpool(batches.run, ctx_for(request), bid, skip)
        except CmdError as exc:
            return {"ok": False, "message": tr(str(exc))}
        return {"ok": True, "sheet": view(b)}

    @app.post("/api/assistant/sheet/{bid}/cancel")
    async def assistant_cancel(bid: int, request: Request):
        await json_body(request)
        sheet_or_404(bid)
        batches.cancel(registry, bid)
        return {"ok": True, "sheet": view(batches.get(registry, bid))}

    @app.post("/api/assistant/sheet/{bid}/undo")
    async def assistant_undo(bid: int, request: Request):
        await json_body(request)
        sheet_or_404(bid)
        try:
            b = await run_in_threadpool(batches.undo, ctx_for(request), bid)
        except CmdError as exc:
            return {"ok": False, "message": tr(str(exc))}
        return {"ok": True, "sheet": view(b), "not_undone": b.get("not_undone") or []}

    @app.get("/api/assistant/saved")
    def assistant_saved():
        return {"ok": True, "saved": [{"id": s["id"], "label": s["label"], "text": s["text"]} for s in batches.saved(registry)]}

    @app.post("/api/assistant/saved/{sid}/delete")
    async def assistant_saved_delete(sid: int, request: Request):
        await json_body(request)
        batches.ensure_schema(registry)
        registry.execute("DELETE FROM ai_saved WHERE id=?", (sid,))
        return {"ok": True}

    @app.post("/api/assistant/rules/{rid}")
    async def assistant_rule(rid: int, request: Request):
        body = await json_body(request)
        batches.ensure_schema(registry)
        if body.get("delete"):
            registry.execute("DELETE FROM ai_rules WHERE id=?", (rid,))
        else:
            registry.execute("UPDATE ai_rules SET enabled=? WHERE id=?", (1 if body.get("enabled") else 0, rid))
        return {"ok": True}

    @app.get("/assistant", response_class=HTMLResponse)
    def assistant_page(request: Request):
        sheets = [view(b) | {"request": b["request"], "source": b["source"]} for b in batches.history(registry, 150)]
        import json as _json

        rules = [r | {"cond": _json.loads(r["cond_json"]), "steps": _json.loads(r["steps_json"])} for r in batches.rules(registry)]
        return render(request, "assistant.html", sheets=sheets, rules=rules, saved=batches.saved(registry),
                      n_commands=len(COMMANDS))
