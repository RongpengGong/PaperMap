"""Members in a paper's own conversation: invite, close reading, messages, live state, into a meeting."""
from __future__ import annotations

import json
import zlib
from types import SimpleNamespace

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .. import chat, meeting_roster, meeting_sources
from ..meeting_talk import HOST_NAME
from ..paper_talk import PaperTalk, own


def mount_paper_talk(app, config, registry, pipeline, md_html, json_body, tr=lambda s: s):
    kit = app.state.meeting_kit
    sources, faces, lock = kit["sources"], kit["faces"], kit["edit_lock"]
    talk = PaperTalk(config, registry, pipeline, kit["library"], kit["roster"], sources, lock, faces)
    app.state.paper_talk = talk

    def known(request: Request, paper_id: int) -> int:
        if request.state.remote:  # members answer on this computer, with its models
            raise HTTPException(403, tr("请在电脑上请成员一起看。"))
        row = registry.get_paper(paper_id) if 0 < paper_id < 2**63 else None
        if row is None or row["status"] == "ignored" or not row["kb_path"] or row["kb_path"].count("/") < 2:
            raise HTTPException(404)
        return -paper_id

    def rich(text: str, paper_id: int) -> str:
        return chat.page_links(md_html(sources.linked(own(text, paper_id), -paper_id))) if text else ""

    def look(name: str, looks: dict) -> dict:
        return {"face": looks.get(name) or kit["face_of"](name), "hue": zlib.crc32(name.encode()) % 360}

    def dress(paper_id: int, m: dict) -> dict:
        """What a message has beyond an ordinary answer: who wrote it, its sources, a list to confirm."""
        found, out = m.get("attached") or {}, {}
        if m["role"] == "assistant" and (m.get("speaker") or found):
            out["html"] = rich(m["content"], paper_id)
        elif m["role"] == "event":
            out["html"] = md_html(m["content"]) if found.get("roster") and m["content"] else ""
        if m["role"] == "assistant" and m.get("speaker"):
            out.update(speaker=m["speaker"], **look(m["speaker"], {m["speaker"]: m.get("face")}))
        if found.get("sources") or found.get("searched"):
            rows = sources.view(dict(room=-paper_id, attached=json.dumps(found)))
            others = [s for s in rows if s["mark"] != f"P{paper_id}"]
            for s in rows:
                if s["mark"] == f"P{paper_id}":
                    s["read"] = "own"
            if others or found.get("searched"):
                out.update(sources=others + [s for s in rows if s not in others], searched=found.get("searched") or [])
        if found.get("roster") or found.get("failed"):
            out.update(kit["card"](dict(attached=json.dumps(found))))
            if out["roster"]:
                out["roster"]["preset"] = found["roster"].get("preset", "")
        if found.get("meeting"):
            out["meeting"] = found["meeting"]
        return out

    def chat_members(paper_id: int) -> list[dict]:
        try:
            people = talk.roster_of(-paper_id)
        except ValueError:
            return []
        looks = faces({"members": people})
        return [{**m, "face": looks[m["name"]]} for m in people]

    def state(paper_id: int) -> dict:
        """Who is here and who is writing."""
        rid = -paper_id
        active = talk.busy(rid)  # before anything else: "not active" must mean that every message is saved
        now = talk.status(rid)
        people = [{"key": m["key"], "name": m["name"], "task": m.get("task") or "", "model": m["model"], "effort": m.get("effort") or "",
                   "face": m["face"], "hue": zlib.crc32(m["name"].encode()) % 360} for m in chat_members(paper_id)]
        if now:
            text, now["drawing"] = chat.unfinished(meeting_sources.visible(now.pop("text")))
            now["html"] = chat.page_links(md_html(text)) if text else ""
            now["member"] = now["who"] != HOST_NAME
            if now["member"]:
                now.update(look(now["who"], {m["name"]: m["face"] for m in people}))
        return {"active": active, "now": now, "members": people, "waiting": bool(talk.waits(rid))}

    def halt(paper_id: int) -> None:
        """The conversation is about to change under the members: whoever is writing stops."""
        with lock:
            talk.waiting.pop(-paper_id, None)
            talk.running.pop(-paper_id, None)

    @app.get("/api/paper/{paper_id}/chat/group")
    def group_updates(request: Request, paper_id: int, after: int = 0):
        rid = known(request, paper_id)
        now = state(paper_id)
        rows = chat.number(chat.load(talk.store(rid)))["messages"]
        shown = []
        for m in rows:
            if m["id"] > after:
                shown.append({**{k: m.get(k) for k in ("id", "role", "content", "model", "at", "quote", "page", "turn", "html")}, **dress(paper_id, m)})
                if m["role"] == "assistant" and not shown[-1].get("html"):
                    shown[-1]["html"] = rich(m["content"], paper_id)
        cards = [{"id": m["id"], **dress(paper_id, m)} for m in rows if (m.get("attached") or {}).keys() & {"roster", "failed"}]
        return {"ok": True, **now, "messages": shown, "cards": cards}

    @app.post("/api/paper/{paper_id}/chat/group")
    async def group_action(request: Request, paper_id: int):
        rid = known(request, paper_id)
        body = await json_body(request)
        action = body.get("action")
        if action in ("say", "invite", "deep", "card", "add", "member"):
            await run_in_threadpool(kit["roster"], False)  # may look at the subscriptions: not inside the lock
        try:
            return {"ok": True, **((await run_in_threadpool(act, rid, action, body)) or {})}
        except ValueError as exc:
            return {"ok": False, "message": tr(str(exc))}

    def act(rid: int, action, body: dict) -> dict | None:
        text = str(body.get("text") or "").strip()
        page = body.get("page")
        if len(text) > chat.MAX_MESSAGE_CHARS:
            raise ValueError("内容太长。")
        quote, page = str(body.get("quote") or "").strip(), int(page) if str(page or "").isdigit() else None
        turn = str(body.get("turn") or "")
        if action in ("say", "invite", "deep"):
            with lock:
                if action != "say" and talk.busy(rid):
                    raise ValueError("请等这一轮说完，或先点「停止」。")
                talk.model_for(rid, body.get("model"), body.get("effort"))
                if action == "say":
                    if not (talk.roster_of(rid) or talk.waits(rid)):
                        raise ValueError("这段对话里还没有请成员。")
                    if not text and not quote:
                        raise ValueError("请输入问题")
                if text or quote:
                    talk.say(rid, text or tr("请解释这段。"), quote, page, turn, **({"task": "deep"} if action == "deep" else {}))
                if action == "deep":
                    talk.deep(rid, tr("精读分工如下：每位都会通读全文，各看一个方面，最后写成一份报告。大约需要 4 到 12 次模型调用。"))
                elif action == "invite":
                    talk.invite(rid)
                else:
                    talk.start(rid, False, "say")
        elif action == "card":
            with lock:
                turn_ = next((t for t in talk.turns(rid) if t["id"] == body.get("card")), None)
                op = body.get("op")
                if turn_ is None:
                    raise ValueError("这份名单已经更新，请看最新的一份。")
                if op == "retry":
                    talk.retry(rid, turn_, False)
                elif op in ("start", "decline"):
                    if meeting_roster.attached(turn_).get("status") != "pending":
                        raise ValueError("这份名单已经更新，请看最新的一份。")
                    talk.answer(rid, turn_, op == "start", False)
                else:
                    talk.roster.edit(rid, turn_["id"], op, body)
        elif action == "add":
            talk.add(rid, body.get("key"))
        elif action == "member":
            change_member(rid, body)
        elif action == "stop":
            back = talk.stop(rid)
            return {"back": back} if back else None
        elif action == "meeting":
            if not any(t["speaker"] != "会议动态" and t["text"].strip() for t in talk.turns(rid)):
                raise ValueError("还没有讨论内容")
            halt(-rid)
            return {"url": f"/meetings/{talk.to_meeting(rid)}"}
        elif action == "collect":
            work = body.get("work")
            if not isinstance(work, int) or isinstance(work, bool) or not 0 < work < 2**63:
                raise ValueError("找不到这篇文献。")
            return sources.collect(rid, work)
        else:
            raise ValueError("未知操作。")
        return None

    def change_member(rid: int, body: dict) -> None:
        if body.get("op") == "remove":
            talk.remove(rid, str(body.get("key") or ""))
            return
        option = next((m for m in kit["roster"](False) if m["key"] == body.get("model")), None)
        effort = str(body.get("effort") or "")
        if option is None:
            raise ValueError("请选择可用的模型。")
        if effort and effort not in (option.get("efforts") or []):
            raise ValueError("这个模型不支持所选的推理强度")
        with lock:
            people = talk.roster_of(rid)
            member = next((m for m in people if m["key"] == body.get("key")), None)
            if member is None:
                raise ValueError("找不到这位成员。")
            member.update(model=option["key"], effort=effort)
            talk.roster.keep(rid, people)

    return SimpleNamespace(dress=dress, state=state, halt=halt)
