"""Runs workbench conversations: one agent process per open session, a snapshot before every turn,
every step written to the event log, permission requests answered by policy or by the user."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from .. import i18n
from . import engines, snapshot, store
from .acp import AcpClient, AcpError

log = logging.getLogger(__name__)

IDLE_CLOSE_S = 20 * 60
PERMISSION_WAIT_S = 15 * 60
FLUSH_S = 0.3
TEXT_CAP = 200_000
TOOL_TEXT_CAP = 6000

PREAMBLE = """You are working for a researcher inside PaperMap's workbench.

Working folders (the first one is your current directory):
{folders}

Rules:
- Only create, change or delete files inside these folders. Prefer writing a new file (for example
  name_revised.docx) over overwriting the user's original, unless the user asks you to change it in place.
  PaperMap snapshots the folders before each request, so the user can undo your changes.
- The user's literature library is available read-only through the shell command `papermap query`
  (run `papermap query --help`): scopes, papers, search, card, pages, questions, evidence, compare,
  resources, cite. Add --json for JSON.
- When a statement relies on the literature, take the exact sentence from `papermap query pages` and cite it
  as (first author year, p.N) with its reader link. Card summaries are unverified. If you cannot find a
  source, write [source needed]. Never say a paper shows something you have not read in it.
- Reply {language}.
"""


def _paths_in(value, out: set[str], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(value, str):
        v = value.strip()
        if v.startswith(("/", "~")) or (len(v) > 2 and v[1] == ":" and v[2] in "\\/"):
            out.add(str(Path(v).expanduser()))
    elif isinstance(value, dict):
        for k, v in value.items():
            if k in ("command", "content", "description", "justification", "text"):
                continue  # prose / scripts, not targets
            _paths_in(v, out, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _paths_in(v, out, depth + 1)


def request_paths(params: dict) -> list[str]:
    """Files a permission request is about (locations, then path-like arguments)."""
    tc = params.get("toolCall") or {}
    out: set[str] = set()
    for loc in tc.get("locations") or []:
        if isinstance(loc, dict) and isinstance(loc.get("path"), str):
            out.add(str(Path(loc["path"]).expanduser()))
    _paths_in(tc.get("rawInput"), out)
    return sorted(out)


def inside(paths: list[str], folders: list[str]) -> bool:
    roots = [Path(f).resolve() for f in folders]
    for p in paths:
        try:
            target = Path(p).resolve()
        except (OSError, RuntimeError):
            return False
        if not any(target == r or target.is_relative_to(r) for r in roots):
            return False
    return True


def _cap(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + f"\n…[{len(text) - n} more characters]"


def _text_of(content) -> str:
    """Text from ACP content blocks / tool call content."""
    if isinstance(content, dict):
        if content.get("type") == "text":
            return str(content.get("text") or "")
        if content.get("type") == "content":
            return _text_of(content.get("content"))
        if content.get("type") == "diff":
            return f"[diff] {content.get('path', '')}"
        return ""
    if isinstance(content, list):
        return "\n".join(t for t in (_text_of(c) for c in content) if t)
    return ""


def _current(config: list, cid: str):
    return next((o.get("currentValue") for o in config or [] if o.get("id") == cid), None)


class Live:
    """One running agent process bound to one workbench session."""

    def __init__(self, sid: int):
        self.sid = sid
        self.client: AcpClient | None = None
        self.acp_id = ""
        self.fresh = True  # the agent has not seen this conversation yet
        self.turn_id: int | None = None
        self.running = False
        self.cancelled = False
        self.last_used = time.monotonic()
        self.lock = threading.RLock()
        self.stream: dict | None = None  # {"kind", "event", "text", "flushed"}
        self.tools: dict[str, tuple[int, dict]] = {}
        self.permissions: dict[int, dict] = {}  # event id -> {"wait": Event, "option": str}


class Workbench:
    def __init__(self, config, registry):
        self.config = config
        self.registry = registry
        self.live: dict[int, Live] = {}
        self._lock = threading.Lock()
        self._probe_cache: dict[str, tuple[float, dict]] = {}
        store.ensure_schema(registry)
        registry.execute("UPDATE wb_turns SET status='interrupted', ended_at=COALESCE(ended_at, started_at) "
                         "WHERE status='running'")
        registry.execute("UPDATE wb_sessions SET status='idle' WHERE status!='idle'")
        self._stop = threading.Event()
        threading.Thread(target=self._reaper, name="workbench-idle", daemon=True).start()

    # ------------------------------------------------------------------ helpers
    @property
    def snapshots_dir(self) -> Path:
        return self.config.data_dir / "workbench" / "snapshots"

    def _event(self, sid, kind, data) -> int:
        live = self.live.get(sid)
        return store.add_event(self.registry, sid, live.turn_id if live else None, kind, data)

    def _get_live(self, sid: int) -> Live:
        with self._lock:
            live = self.live.get(sid)
            if live is None:
                live = self.live[sid] = Live(sid)
            return live

    def status(self, sid: int) -> dict:
        live = self.live.get(sid)
        return {"running": bool(live and live.running), "connected": bool(live and live.client
                                                                          and not live.client.closed.is_set()),
                "pending": sorted(live.permissions) if live else []}

    # ------------------------------------------------------------------ agent process
    def connect(self, sid: int) -> dict:
        """Start the agent for this session (if needed) and return its options (model, reasoning …)."""
        live = self._get_live(sid)
        with live.lock:
            self._ensure(live)
        return store.session(self.registry, sid)["options"]

    def _ensure(self, live: Live) -> None:
        if live.client is not None and not live.client.closed.is_set():
            return
        sess = store.session(self.registry, live.sid)
        project = store.project(self.registry, sess["project_id"])
        if project is None:
            raise AcpError("the project no longer exists")
        folders = [f for f in project["folders"] if Path(f).is_dir()]
        if not folders:
            raise AcpError("none of the project's folders exists any more")
        argv = engines.argv(self.config, sess["engine"])
        if argv is None:
            raise AcpError(f"engine {sess['engine']} is not installed or not set up")
        env = engines.environment(self.config, sess["engine"])
        client = AcpClient(argv, folders[0], env,
                           on_update=lambda p, s=live.sid: self._on_update(s, p),
                           on_permission=lambda p, s=live.sid: self._on_permission(s, p))
        try:
            init = client.initialize()
            opened = client.new_session(folders[0])
        except AcpError:
            client.close()
            raise
        live.client, live.acp_id, live.fresh = client, opened["sessionId"], True
        options = sess["options"]
        options["config"] = opened.get("configOptions") or []
        options["agent"] = (init.get("agentInfo") or {}).get("name", "")
        # The project's model / reasoning first; what was picked in this conversation wins.
        wanted = {**engines.defaults(sess["engine"], options["config"], env),
                  **(project["choices"] if project["engine"] == sess["engine"] else {}),
                  **(options.get("choices") or {})}
        for cid, value in wanted.items():
            if _current(options["config"], cid) == value:
                continue
            try:
                res = client.set_option(live.acp_id, cid, value)
                options["config"] = res.get("configOptions") or options["config"]
            except AcpError:
                options.setdefault("choices", {}).pop(cid, None)  # that model or level is gone
        store.set_session(self.registry, live.sid, options=options)

    def engine_options(self, engine: str, cwd: str | None = None) -> dict:
        """The engine's selectable options (models, reasoning effort …), from a short-lived session.
        Cached for 10 minutes per engine; opening a session costs no model call."""
        hit = self._probe_cache.get(engine)
        if hit and time.monotonic() - hit[0] < 600:
            return hit[1]
        argv = engines.argv(self.config, engine)
        if argv is None:
            raise AcpError(f"engine {engine} is not installed or not set up")
        where = Path(cwd) if cwd and Path(cwd).is_dir() else self.config.data_dir / "workbench" / "probe"
        where.mkdir(parents=True, exist_ok=True)
        env = engines.environment(self.config, engine)
        client = AcpClient(argv, str(where), env)
        try:
            client.initialize()
            config = client.new_session(str(where)).get("configOptions") or []
        finally:
            client.close()
        result = {"config": config, "defaults": engines.defaults(engine, config, env)}
        self._probe_cache[engine] = (time.monotonic(), result)
        return result

    def set_option(self, sid: int, config_id: str, value: str) -> dict:
        live = self._get_live(sid)
        with live.lock:
            self._ensure(live)
            res = live.client.set_option(live.acp_id, config_id, value)
            sess = store.session(self.registry, sid)
            options = sess["options"]
            options["config"] = res.get("configOptions") or options.get("config") or []
            options.setdefault("choices", {})[config_id] = value
            store.set_session(self.registry, sid, options=options)
            return options

    def close(self, sid: int) -> None:
        live = self.live.pop(sid, None)
        if live and live.client:
            if live.running:
                live.client.cancel(live.acp_id)
            live.client.close()

    def shutdown(self) -> None:
        self._stop.set()
        for sid in list(self.live):
            self.close(sid)

    def _reaper(self):
        while not self._stop.wait(60):
            now = time.monotonic()
            for sid, live in list(self.live.items()):
                if not live.running and not live.permissions and now - live.last_used > IDLE_CLOSE_S:
                    self.close(sid)

    # ------------------------------------------------------------------ turns
    def send(self, sid: int, text: str) -> int:
        text = (text or "").strip()
        if not text:
            raise ValueError("请写下要做的事。")
        sess = store.session(self.registry, sid)
        if sess is None:
            raise ValueError("会话不存在。")
        live = self._get_live(sid)
        with live.lock:
            if live.running:
                raise ValueError("上一个请求还在进行，请等它结束或先停止。")
            live.running, live.cancelled = True, False
            live.turn_id = store.start_turn(self.registry, sid, text)
            live.last_used = time.monotonic()
        if not sess["title"]:
            store.set_session(self.registry, sid, title=text.splitlines()[0][:80])
        store.set_session(self.registry, sid, status="running")
        self._event(sid, "user", {"text": text})
        threading.Thread(target=self._turn, args=(live, text), name=f"workbench-{sid}", daemon=True).start()
        return live.turn_id

    def stop(self, sid: int) -> None:
        live = self.live.get(sid)
        if live is None or not live.running:
            return
        live.cancelled = True
        for p in list(live.permissions.values()):
            p["option"] = None
            p["wait"].set()
        if live.client:
            live.client.cancel(live.acp_id)

    def _prompt_text(self, live: Live, text: str, project: dict) -> str:
        if not live.fresh:
            return text
        live.fresh = False
        lead = PREAMBLE.format(folders="\n".join(f"- {f}" for f in project["folders"]),
                               language=i18n.prose_language(self.config))
        earlier = [t for t in store.turns(self.registry, live.sid) if t["id"] != live.turn_id]
        if earlier:
            recap = []
            for t in earlier[-6:]:
                answer = self.registry.one("SELECT data FROM wb_events WHERE turn_id=? AND kind='agent' "
                                           "ORDER BY id DESC LIMIT 1", (t["id"],))
                said = ""
                if answer:
                    import json
                    said = json.loads(answer["data"]).get("text", "")
                recap.append(f"User: {_cap(t['prompt'], 800)}\nYou: {_cap(said, 800)}")
            lead += "\nEarlier in this conversation (the agent was restarted since):\n\n" + "\n\n".join(recap) + "\n"
        return lead + "\n---\n\n" + text

    def _turn(self, live: Live, text: str) -> None:
        sid, turn_id = live.sid, live.turn_id
        status, stop_reason, snap = "done", "", None
        try:
            sess = store.session(self.registry, sid)
            project = store.project(self.registry, sess["project_id"])
            folders = [f for f in project["folders"] if Path(f).is_dir()]
            snap = self.snapshots_dir / str(sid) / str(turn_id)
            try:
                snapshot.take(folders, snap)
                store.set_turn(self.registry, turn_id, snapshot=str(snap))
            except (snapshot.TooLarge, OSError) as exc:
                snapshot.remove(snap)
                snap = None
                self._event(sid, "notice", {"code": "no_snapshot", "detail": str(exc)})
            with live.lock:
                self._ensure(live)
            prompt = self._prompt_text(live, text, project)
            result = live.client.prompt(live.acp_id, prompt)
            stop_reason = str(result.get("stopReason") or "")
            if live.cancelled or stop_reason == "cancelled":
                status = "cancelled"
        except AcpError as exc:
            status = "cancelled" if live.cancelled else "error"
            if status == "error":
                tail = live.client.stderr_tail() if live.client else ""
                self._event(sid, "error", {"message": str(exc), "detail": tail[-1500:]})
        except Exception as exc:  # noqa: BLE001 - keep the app alive whatever the agent does
            log.exception("workbench turn failed")
            status = "error"
            self._event(sid, "error", {"message": str(exc)})
        finally:
            self._flush(live, force=True)
            live.stream = None
            changes = []
            if snap is not None:
                try:
                    changes = snapshot.changes(snap)
                except OSError:
                    log.exception("could not compare the snapshot")
            store.end_turn(self.registry, turn_id, status, stop_reason, changes)
            self._event(sid, "turn_end", {"turn": turn_id, "status": status, "stop_reason": stop_reason,
                                          "changes": len(changes), "snapshot": snap is not None})
            store.set_session(self.registry, sid, status="idle")
            live.running = False
            live.last_used = time.monotonic()

    # ------------------------------------------------------------------ agent → us
    def _flush(self, live: Live, force: bool = False) -> None:
        s = live.stream
        if s is None:
            return
        now = time.monotonic()
        if not force and now - s["flushed"] < FLUSH_S:
            return
        s["flushed"] = now
        data = {"text": _cap(s["text"], TEXT_CAP)}
        if s["event"] is None:
            s["event"] = store.add_event(self.registry, live.sid, live.turn_id, s["kind"], data)
        else:
            store.update_event(self.registry, live.sid, s["event"], data)

    def _on_update(self, sid: int, params: dict) -> None:
        live = self.live.get(sid)
        if live is None or params.get("sessionId") != live.acp_id:
            return
        update = params.get("update") or {}
        kind = update.get("sessionUpdate")
        live.last_used = time.monotonic()
        with live.lock:
            if kind in ("agent_message_chunk", "agent_thought_chunk"):
                ev_kind = "agent" if kind == "agent_message_chunk" else "thought"
                chunk = _text_of(update.get("content"))
                if not chunk:
                    return
                if live.stream is None or live.stream["kind"] != ev_kind:
                    self._flush(live, force=True)
                    live.stream = {"kind": ev_kind, "event": None, "text": "", "flushed": 0.0}
                live.stream["text"] += chunk
                self._flush(live)
                return
            if kind in ("tool_call", "tool_call_update", "plan"):
                self._flush(live, force=True)
                live.stream = None
            if kind == "tool_call":
                data = {"id": update.get("toolCallId"), "title": str(update.get("title") or ""),
                        "kind": update.get("kind") or "", "status": update.get("status") or "pending",
                        "input": update.get("rawInput"), "output": _cap(_text_of(update.get("content")), TOOL_TEXT_CAP),
                        "locations": [loc.get("path") for loc in update.get("locations") or [] if isinstance(loc, dict)]}
                live.tools[data["id"]] = (store.add_event(self.registry, sid, live.turn_id, "tool", data), data)
            elif kind == "tool_call_update":
                found = live.tools.get(update.get("toolCallId"))
                if found is None:
                    return
                eid, data = found
                for key in ("title", "kind", "status"):
                    if update.get(key):
                        data[key] = update[key]
                if update.get("rawInput") is not None:
                    data["input"] = update["rawInput"]
                out = _text_of(update.get("content"))
                if out:
                    data["output"] = _cap(out, TOOL_TEXT_CAP)
                store.update_event(self.registry, sid, eid, data)
            elif kind == "plan":
                entries = [{"content": str(e.get("content") or ""), "status": e.get("status") or ""}
                           for e in update.get("entries") or [] if isinstance(e, dict)]
                self._event(sid, "plan", {"entries": entries})
            elif kind == "config_option_update":
                sess = store.session(self.registry, sid)
                options = sess["options"]
                options["config"] = update.get("configOptions") or options.get("config") or []
                store.set_session(self.registry, sid, options=options)

    def _on_permission(self, sid: int, params: dict) -> dict:
        live = self.live.get(sid)
        options = [o for o in params.get("options") or [] if isinstance(o, dict) and o.get("optionId")]
        if live is None or not options or live.cancelled:
            return {"outcome": {"outcome": "cancelled"}}
        self._flush(live, force=True)
        live.stream = None
        sess = store.session(self.registry, sid)
        project = store.project(self.registry, sess["project_id"])
        tc = params.get("toolCall") or {}
        paths = request_paths(params)
        data = {"title": str(tc.get("title") or ""), "input": tc.get("rawInput"), "paths": paths,
                "options": [{"id": o["optionId"], "name": str(o.get("name") or ""), "kind": o.get("kind") or ""}
                            for o in options]}
        allow = next((o for o in options if o.get("kind") == "allow_once"), None) \
            or next((o for o in options if str(o.get("kind", "")).startswith("allow")), None)
        if project["auto_approve"] and allow and paths and inside(paths, project["folders"]):
            self._event(sid, "permission", {**data, "decision": allow["optionId"], "auto": True})
            return {"outcome": {"outcome": "selected", "optionId": allow["optionId"]}}
        eid = self._event(sid, "permission", {**data, "pending": True})
        wait = {"wait": threading.Event(), "option": None}
        live.permissions[eid] = wait
        try:
            wait["wait"].wait(PERMISSION_WAIT_S)
        finally:
            live.permissions.pop(eid, None)
        chosen = wait["option"]
        store.update_event(self.registry, sid, eid, {**data, "pending": False, "decision": chosen,
                                                     "timed_out": not wait["wait"].is_set()})
        if chosen and any(o["optionId"] == chosen for o in options):
            return {"outcome": {"outcome": "selected", "optionId": chosen}}
        return {"outcome": {"outcome": "cancelled"}}

    def answer(self, sid: int, event_id: int, option_id: str | None) -> bool:
        live = self.live.get(sid)
        wait = live.permissions.get(event_id) if live else None
        if wait is None:
            return False
        wait["option"] = option_id
        wait["wait"].set()
        return True

    # ------------------------------------------------------------------ undo
    def undo(self, turn_id: int, files: list[tuple[int, str]] | None = None) -> list[dict]:
        t = store.turn(self.registry, turn_id)
        if t is None or not t["snapshot"]:
            raise ValueError("这一轮没有快照，无法撤销。")
        live = self.live.get(t["session_id"])
        if live and live.running:
            raise ValueError("请等当前请求结束后再撤销。")
        done = snapshot.restore(Path(t["snapshot"]), files)
        remaining = snapshot.changes(Path(t["snapshot"]))
        store.set_turn(self.registry, turn_id, changes=remaining)
        self._event(t["session_id"], "undo", {"turn": turn_id, "files": [f"{c['rel']}" for c in done]})
        return done
