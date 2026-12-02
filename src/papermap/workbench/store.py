"""Projects (sets of folders), sessions, turns and the event log of the workbench."""
from __future__ import annotations

import json
from pathlib import Path

from ..registry import Registry, now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    folders TEXT NOT NULL DEFAULT '[]',
    engine TEXT NOT NULL DEFAULT 'dsh',
    auto_approve INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wb_sessions (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES wb_projects(id),
    title TEXT NOT NULL DEFAULT '',
    engine TEXT NOT NULL,
    options TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'idle',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wb_turns (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES wb_sessions(id),
    prompt TEXT NOT NULL,
    snapshot TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    stop_reason TEXT,
    changes TEXT,
    started_at TEXT NOT NULL, ended_at TEXT
);
CREATE TABLE IF NOT EXISTS wb_events (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES wb_sessions(id),
    turn_id INTEGER,
    kind TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    rev INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS wb_events_session ON wb_events(session_id, rev);
"""


def ensure_schema(registry: Registry) -> None:
    with registry._lock:  # noqa: SLF001
        registry.conn.executescript(SCHEMA)
        have = {r[1] for r in registry.conn.execute("PRAGMA table_info(wb_projects)")}
        if "choices" not in have:  # the engine's model / reasoning picked for the whole project
            registry.conn.execute("ALTER TABLE wb_projects ADD COLUMN choices TEXT NOT NULL DEFAULT '{}'")
        registry.conn.commit()


def _choices(value) -> dict:
    if not isinstance(value, dict):
        return {}
    return {str(k)[:80]: str(v)[:400] for k, v in list(value.items())[:8] if k and v not in (None, "")}


def _folders(value) -> list[str]:
    out = []
    for f in value or []:
        p = Path(str(f)).expanduser()
        if not p.is_absolute():
            raise ValueError("请选择完整的文件夹路径。")
        p = p.resolve()
        if not p.is_dir():
            raise ValueError("文件夹不存在：{path}".replace("{path}", str(p)))
        if str(p) not in out:
            out.append(str(p))
    if len(out) > 8:
        raise ValueError("一个项目最多 8 个文件夹。")
    return out


def _project(row) -> dict:
    d = dict(row)
    d["folders"] = json.loads(d["folders"] or "[]")
    d["auto_approve"] = bool(d["auto_approve"])
    d["choices"] = json.loads(d.get("choices") or "{}")
    return d


def create_project(registry: Registry, name: str, folders, engine: str = "dsh", auto_approve: bool = True,
                   choices: dict | None = None) -> int:
    name = (name or "").strip()[:120]
    folders = _folders(folders)
    if not folders:
        raise ValueError("至少选一个文件夹。")
    if not name:
        name = Path(folders[0]).name
    ts = now_iso()
    cur = registry.execute("INSERT INTO wb_projects(name, folders, engine, auto_approve, choices, created_at, updated_at) "
                           "VALUES (?,?,?,?,?,?,?)", (name, json.dumps(folders), engine, int(auto_approve),
                                                      json.dumps(_choices(choices or {})), ts, ts))
    return cur.lastrowid


def update_project(registry: Registry, pid: int, **changes) -> None:
    cols, params = [], []
    if "name" in changes and changes["name"] is not None:
        cols.append("name=?")
        params.append(str(changes["name"]).strip()[:120] or "?")
    if "folders" in changes and changes["folders"] is not None:
        folders = _folders(changes["folders"])
        if not folders:
            raise ValueError("至少选一个文件夹。")
        cols.append("folders=?")
        params.append(json.dumps(folders))
    if "engine" in changes and changes["engine"]:
        cols.append("engine=?")
        params.append(changes["engine"])
    if "choices" in changes and changes["choices"] is not None:
        cols.append("choices=?")
        params.append(json.dumps(_choices(changes["choices"])))
    if "auto_approve" in changes and changes["auto_approve"] is not None:
        cols.append("auto_approve=?")
        params.append(int(bool(changes["auto_approve"])))
    if cols:
        registry.execute(f"UPDATE wb_projects SET {', '.join(cols)}, updated_at=? WHERE id=?", (*params, now_iso(), pid))


def project(registry: Registry, pid: int) -> dict | None:
    row = registry.one("SELECT * FROM wb_projects WHERE id=?", (pid,))
    return _project(row) if row else None


def projects(registry: Registry) -> list[dict]:
    return [_project(r) for r in registry.query("SELECT * FROM wb_projects ORDER BY updated_at DESC")]


def delete_project(registry: Registry, pid: int) -> None:
    """Forget the project and its conversations. The folders themselves are never touched."""
    with registry.transaction() as conn:
        sids = [r[0] for r in conn.execute("SELECT id FROM wb_sessions WHERE project_id=?", (pid,))]
        for sid in sids:
            conn.execute("DELETE FROM wb_events WHERE session_id=?", (sid,))
            conn.execute("DELETE FROM wb_turns WHERE session_id=?", (sid,))
        conn.execute("DELETE FROM wb_sessions WHERE project_id=?", (pid,))
        conn.execute("DELETE FROM wb_projects WHERE id=?", (pid,))


def create_session(registry: Registry, project_id: int, engine: str, title: str = "") -> int:
    ts = now_iso()
    cur = registry.execute("INSERT INTO wb_sessions(project_id, title, engine, created_at, updated_at) "
                           "VALUES (?,?,?,?,?)", (project_id, title[:200], engine, ts, ts))
    registry.execute("UPDATE wb_projects SET updated_at=? WHERE id=?", (ts, project_id))
    return cur.lastrowid


def session(registry: Registry, sid: int) -> dict | None:
    row = registry.one("SELECT * FROM wb_sessions WHERE id=?", (sid,))
    if row is None:
        return None
    d = dict(row)
    d["options"] = json.loads(d["options"] or "{}")
    return d


def sessions(registry: Registry, project_id: int) -> list[dict]:
    return [dict(r) for r in registry.query(
        "SELECT * FROM wb_sessions WHERE project_id=? ORDER BY updated_at DESC", (project_id,))]


def set_session(registry: Registry, sid: int, **cols) -> None:
    if "options" in cols:
        cols["options"] = json.dumps(cols["options"], ensure_ascii=False)
    sets = ", ".join(f"{k}=?" for k in cols)
    registry.execute(f"UPDATE wb_sessions SET {sets}, updated_at=? WHERE id=?", (*cols.values(), now_iso(), sid))


def delete_session(registry: Registry, sid: int) -> None:
    with registry.transaction() as conn:
        conn.execute("DELETE FROM wb_events WHERE session_id=?", (sid,))
        conn.execute("DELETE FROM wb_turns WHERE session_id=?", (sid,))
        conn.execute("DELETE FROM wb_sessions WHERE id=?", (sid,))


def start_turn(registry: Registry, sid: int, prompt: str) -> int:
    return registry.execute("INSERT INTO wb_turns(session_id, prompt, started_at) VALUES (?,?,?)",
                            (sid, prompt, now_iso())).lastrowid


def end_turn(registry: Registry, turn_id: int, status: str, stop_reason: str = "", changes=None) -> None:
    registry.execute("UPDATE wb_turns SET status=?, stop_reason=?, changes=?, ended_at=? WHERE id=?",
                     (status, stop_reason, json.dumps(changes or [], ensure_ascii=False), now_iso(), turn_id))


def set_turn(registry: Registry, turn_id: int, **cols) -> None:
    if "changes" in cols:
        cols["changes"] = json.dumps(cols["changes"], ensure_ascii=False)
    sets = ", ".join(f"{k}=?" for k in cols)
    registry.execute(f"UPDATE wb_turns SET {sets} WHERE id=?", (*cols.values(), turn_id))


def turns(registry: Registry, sid: int) -> list[dict]:
    out = []
    for r in registry.query("SELECT * FROM wb_turns WHERE session_id=? ORDER BY id", (sid,)):
        d = dict(r)
        d["changes"] = json.loads(d["changes"] or "[]")
        out.append(d)
    return out


def turn(registry: Registry, turn_id: int) -> dict | None:
    r = registry.one("SELECT * FROM wb_turns WHERE id=?", (turn_id,))
    if r is None:
        return None
    d = dict(r)
    d["changes"] = json.loads(d["changes"] or "[]")
    return d


_NEXT_REV = "(SELECT COALESCE(MAX(rev), 0) + 1 FROM wb_events WHERE session_id=?)"


def add_event(registry: Registry, sid: int, turn_id: int | None, kind: str, data: dict) -> int:
    return registry.execute(f"INSERT INTO wb_events(session_id, turn_id, kind, data, rev, created_at) "
                            f"VALUES (?,?,?,?,{_NEXT_REV},?)",
                            (sid, turn_id, kind, json.dumps(data, ensure_ascii=False), sid, now_iso())).lastrowid


def update_event(registry: Registry, sid: int, event_id: int, data: dict) -> None:
    """Change an event in place (a growing message, a tool call that finished); pollers see it again."""
    registry.execute(f"UPDATE wb_events SET data=?, rev={_NEXT_REV} WHERE id=?",
                     (json.dumps(data, ensure_ascii=False), sid, event_id))


def events(registry: Registry, sid: int, after: int = 0, limit: int = 2000) -> list[dict]:
    """Events added or changed after revision ``after`` (0 = the whole conversation), in conversation order."""
    rows = registry.query("SELECT * FROM wb_events WHERE session_id=? AND rev>? ORDER BY id LIMIT ?",
                          (sid, after, limit))
    return [{**dict(r), "data": json.loads(r["data"])} for r in rows]


def last_rev(registry: Registry, sid: int) -> int:
    return registry.one("SELECT COALESCE(MAX(rev), 0) AS r FROM wb_events WHERE session_id=?", (sid,))["r"]
