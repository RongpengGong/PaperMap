"""工作台 (/workbench): projects of folders, conversations with an outside ACP agent, changes and undo."""
from __future__ import annotations

import difflib
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

from .. import i18n
from ..workbench import engines, snapshot, store
from ..workbench.acp import AcpError
from ..workbench.runner import Workbench

TEXT_SUFFIXES = {".txt", ".md", ".csv", ".tsv", ".json", ".py", ".r", ".R", ".tex", ".bib", ".yaml", ".yml",
                 ".html", ".xml", ".js", ".css", ".sh", ".ipynb", ".log", ".rmd", ".qmd"}
DIFF_LIMIT = 400_000


def _is_text(path: Path) -> bool:
    if path.suffix.lower() in {s.lower() for s in TEXT_SUFFIXES}:
        return True
    try:
        head = path.read_bytes()[:4096]
    except OSError:
        return False
    return b"\x00" not in head and bool(head)


def mount_workbench(app, config, registry, render, json_body, reveal):
    bench = Workbench(config, registry)
    app.state.workbench = bench

    def tr(message: str) -> str:
        return i18n.translate(i18n.config_language(config), str(message))

    def project_or_404(pid: int) -> dict:
        p = store.project(registry, pid)
        if p is None:
            raise HTTPException(404)
        return p

    def session_or_404(sid: int) -> dict:
        s = store.session(registry, sid)
        if s is None:
            raise HTTPException(404)
        return s

    def fail(exc) -> dict:
        return {"ok": False, "message": tr(str(exc))}

    @app.get("/workbench", response_class=HTMLResponse)
    def workbench_page(request: Request, project: int = 0, session: int = 0):
        return render(request, "workbench.html", projects=store.projects(registry),
                      engines=engines.available(config), project_id=project, session_id=session)

    # ------------------------------------------------------------------ projects
    @app.post("/api/workbench/projects")
    async def wb_project_create(request: Request):
        body = await json_body(request)
        engine = body.get("engine") if body.get("engine") in engines.ENGINES else "dsh"
        try:
            pid = store.create_project(registry, body.get("name") or "", body.get("folders") or [], engine,
                                       bool(body.get("auto_approve", True)), body.get("choices") or {})
        except ValueError as exc:
            return fail(exc)
        return {"ok": True, "id": pid}

    @app.get("/api/workbench/projects/{pid}")
    def wb_project(pid: int):
        p = project_or_404(pid)
        p["missing"] = [f for f in p["folders"] if not Path(f).is_dir()]
        return {"project": p, "sessions": store.sessions(registry, pid)}

    @app.post("/api/workbench/projects/{pid}")
    async def wb_project_update(pid: int, request: Request):
        body = await json_body(request)
        project_or_404(pid)
        if body.get("engine") is not None and body["engine"] not in engines.ENGINES:
            return fail("未知的引擎。")
        try:
            store.update_project(registry, pid, name=body.get("name"), folders=body.get("folders"),
                                 engine=body.get("engine"), auto_approve=body.get("auto_approve"),
                                 choices=body.get("choices"))
        except ValueError as exc:
            return fail(exc)
        return {"ok": True}

    @app.post("/api/workbench/projects/{pid}/delete")
    async def wb_project_delete(pid: int, request: Request):
        await json_body(request)
        for s in store.sessions(registry, pid):
            bench.close(s["id"])
        store.delete_project(registry, pid)
        return {"ok": True}

    @app.get("/api/workbench/projects/{pid}/files")
    def wb_files(pid: int, folder: int = 0, dir: str = ""):  # noqa: A002 - query name
        p = project_or_404(pid)
        if not 0 <= folder < len(p["folders"]):
            raise HTTPException(404)
        root = Path(p["folders"][folder]).resolve()
        target = (root / dir).resolve()
        if not target.is_relative_to(root) or not target.is_dir():
            raise HTTPException(404)
        items = []
        for child in sorted(target.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
            if child.name.startswith(".") or child.name in snapshot.SKIP_DIRS or child.is_symlink():
                continue
            items.append({"name": child.name, "dir": child.is_dir(),
                          "rel": child.relative_to(root).as_posix(),
                          "size": child.stat().st_size if child.is_file() else None})
            if len(items) >= 500:
                break
        return {"items": items}

    @app.post("/api/workbench/reveal")
    async def wb_reveal(request: Request):
        body = await json_body(request)
        p = project_or_404(int(body.get("project", 0)))
        folder = int(body.get("folder", 0))
        if not 0 <= folder < len(p["folders"]):
            raise HTTPException(404)
        root = Path(p["folders"][folder]).resolve()
        target = (root / str(body.get("rel") or "")).resolve()
        if not target.is_relative_to(root) or not target.exists():
            raise HTTPException(404)
        reveal(target)
        return {"ok": True}

    @app.post("/api/workbench/engines/{engine}/options")
    async def wb_engine_options(engine: str, request: Request):
        body = await json_body(request)
        if engine not in engines.ENGINES:
            raise HTTPException(404)
        try:
            data = await _run(bench.engine_options, engine, (body.get("folders") or [None])[0])
        except AcpError as exc:
            return fail(exc)
        return {"ok": True, **data}

    @app.post("/api/workbench/settings")
    async def wb_settings(request: Request):
        body = await json_body(request)
        command = str(body.get("custom_command") or "").strip()[:500]
        config.raw.setdefault("workbench", {})["custom_command"] = command
        config.save()
        return {"ok": True, "engines": engines.available(config)}

    # ------------------------------------------------------------------ sessions
    @app.post("/api/workbench/projects/{pid}/sessions")
    async def wb_session_create(pid: int, request: Request):
        await json_body(request)
        p = project_or_404(pid)
        return {"ok": True, "id": store.create_session(registry, pid, p["engine"])}

    @app.get("/api/workbench/sessions/{sid}")
    def wb_session(sid: int, after: int = 0):
        s = session_or_404(sid)
        return {"session": s, "status": bench.status(sid), "events": store.events(registry, sid, after),
                "rev": store.last_rev(registry, sid), "turns": store.turns(registry, sid)}

    @app.post("/api/workbench/sessions/{sid}/connect")
    async def wb_connect(sid: int, request: Request):
        await json_body(request)
        session_or_404(sid)
        try:
            options = await _run(bench.connect, sid)
        except AcpError as exc:
            return fail(exc)
        return {"ok": True, "options": options}

    @app.post("/api/workbench/sessions/{sid}/send")
    async def wb_send(sid: int, request: Request):
        body = await json_body(request)
        session_or_404(sid)
        try:
            turn = bench.send(sid, str(body.get("text") or "")[:100_000])
        except ValueError as exc:
            return fail(exc)
        return {"ok": True, "turn": turn}

    @app.post("/api/workbench/sessions/{sid}/stop")
    async def wb_stop(sid: int, request: Request):
        await json_body(request)
        bench.stop(sid)
        return {"ok": True}

    @app.post("/api/workbench/sessions/{sid}/option")
    async def wb_option(sid: int, request: Request):
        body = await json_body(request)
        session_or_404(sid)
        try:
            options = await _run(bench.set_option, sid, str(body.get("config_id")), str(body.get("value")))
        except AcpError as exc:
            return fail(exc)
        return {"ok": True, "options": options}

    @app.post("/api/workbench/sessions/{sid}/permission")
    async def wb_permission(sid: int, request: Request):
        body = await json_body(request)
        option = body.get("option")
        ok = bench.answer(sid, int(body.get("event", 0)), str(option) if option else None)
        return {"ok": ok} if ok else fail("这个请求已经结束。")

    @app.post("/api/workbench/sessions/{sid}/delete")
    async def wb_session_delete(sid: int, request: Request):
        await json_body(request)
        bench.close(sid)
        for t in store.turns(registry, sid):
            if t["snapshot"]:
                snapshot.remove(Path(t["snapshot"]))
        store.delete_session(registry, sid)
        return {"ok": True}

    # ------------------------------------------------------------------ changes
    def turn_or_404(tid: int) -> dict:
        t = store.turn(registry, tid)
        if t is None:
            raise HTTPException(404)
        return t

    @app.get("/api/workbench/turns/{tid}/diff")
    def wb_diff(tid: int, folder: int, rel: str):
        t = turn_or_404(tid)
        if not t["snapshot"]:
            return {"kind": "none"}
        snap = Path(t["snapshot"])
        try:
            before = snapshot.original(snap, folder, rel)
            manifest_root = Path(snapshot._manifest(snap)["folders"][folder]["path"])  # noqa: SLF001
            now = snapshot._safe(manifest_root, rel)  # noqa: SLF001
        except (ValueError, IndexError, OSError):
            raise HTTPException(404) from None
        sides = [p for p in (before, now) if p is not None and p.exists()]
        if any(not _is_text(p) for p in sides):
            return {"kind": "binary"}
        if any(p.stat().st_size > DIFF_LIMIT for p in sides):
            return {"kind": "large"}
        a = before.read_text("utf-8", "replace").splitlines() if before and before.exists() else []
        b = now.read_text("utf-8", "replace").splitlines() if now.exists() else []
        diff = list(difflib.unified_diff(a, b, "before", "after", lineterm="", n=2))
        return {"kind": "text", "diff": "\n".join(diff[2:])[:DIFF_LIMIT]}

    @app.post("/api/workbench/turns/{tid}/undo")
    async def wb_undo(tid: int, request: Request):
        body = await json_body(request)
        turn_or_404(tid)
        files = body.get("files")
        only = [(int(f[0]), str(f[1])) for f in files] if isinstance(files, list) else None
        try:
            done = bench.undo(tid, only)
        except ValueError as exc:
            return fail(exc)
        return {"ok": True, "restored": len(done)}

    return bench


async def _run(fn, *args):
    import anyio

    return await anyio.to_thread.run_sync(lambda: fn(*args))
