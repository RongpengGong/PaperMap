"""Stable room and speech identities shared by the paired clients and the desktop."""

import json
import re
from uuid import uuid4
from urllib.parse import quote

from fastapi import HTTPException


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9-]{1,120}", value):
        raise HTTPException(400, "会议记录编号无效。")
    return value


def field(row, name, limit, *, required=False):
    value = row.get(name, "")
    if (
        not isinstance(value, str)
        or len(value) > limit
        or (required and not value.strip())
    ):
        raise HTTPException(400, "会议记录字段无效。")
    return value


def migrate(db):
    with db.transaction() as c:
        for table, columns in [
            ("meetings", ["sync_id", "owner"]),
            ("meeting_turns", ["sync_id"]),
        ]:
            existing = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for name in columns:
                if name not in existing:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT")
        columns = {r["name"] for r in c.execute("PRAGMA table_info(meetings)")}
        for name, decl in {"parent_id": "INTEGER", "material_refs": "TEXT NOT NULL DEFAULT '[]'", "deleted": "TEXT NOT NULL DEFAULT ''",
                           "generation": "INTEGER NOT NULL DEFAULT 0", "policy": "TEXT NOT NULL DEFAULT '{}'",
                           "calls": "INTEGER NOT NULL DEFAULT 0"}.items():
            if name not in columns:
                c.execute(f"ALTER TABLE meetings ADD COLUMN {name} {decl}")
        c.execute("""CREATE TABLE IF NOT EXISTS meeting_tasks(
            id INTEGER PRIMARY KEY, room INTEGER NOT NULL REFERENCES meetings(id), member TEXT NOT NULL,
            official INTEGER NOT NULL, messages TEXT NOT NULL, reported INTEGER NOT NULL DEFAULT 0)""")
        c.execute(
            "UPDATE meetings SET sync_id=lower(hex(randomblob(16))) WHERE sync_id IS NULL"
        )
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS meeting_identity ON meetings(sync_id)"
        )
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS speech_identity ON meeting_turns(room,sync_id)"
        )
        c.execute("""CREATE TABLE IF NOT EXISTS meeting_requests(
            id TEXT PRIMARY KEY, room INTEGER NOT NULL, action TEXT NOT NULL, member TEXT NOT NULL,
            error TEXT, done INTEGER NOT NULL DEFAULT 0)""")


def index(db):
    return [
        dict(r)
        for r in db.query("""SELECT m.sync_id AS id, (SELECT sync_id FROM meetings WHERE id=m.parent_id) AS parent, m.closed, COALESCE(max(t.id),0) AS cursor,
        EXISTS(SELECT 1 FROM meeting_requests WHERE room=m.id AND done=0) AS pending
        FROM meetings m LEFT JOIN meeting_turns t ON t.room=m.id WHERE m.deleted='' GROUP BY m.id ORDER BY m.created DESC""")
    ]


def for_phone(turn):
    """Phones show text only: pictures and drawings are named, and seen on the computer."""
    from . import figspec, meeting_images, meeting_operate, meeting_roster, meeting_sources

    def named(m):
        try:
            title = str(json.loads(m.group(2)).get("title") or "")
        except (ValueError, AttributeError):
            title = ""
        return f"（示意图：{title or '未命名'}，请在电脑上查看）"

    text = figspec.FENCE.sub(named, meeting_sources.plain(turn)) + meeting_operate.note(turn) + meeting_roster.note(turn)
    images = meeting_images.listed(turn)
    return (text + "\n" + meeting_images.note(images)[:-1] + "，请在电脑上查看）").strip() if images else text


def snapshot(db, rid, since=0):
    with db.transaction() as c:
        r = c.execute("SELECT * FROM meetings WHERE id=?", (rid,)).fetchone()
        if not r or r["deleted"]:
            raise HTTPException(410, "会议已删除。")
        turns = []
        size = 0
        more = False
        for t in c.execute(
            "SELECT * FROM meeting_turns WHERE room=? AND id>? ORDER BY id LIMIT 33",
            (rid, since),
        ):
            turn = dict(
                uid=t["sync_id"] or f"desk-{t['id']}",
                who=t["speaker"],
                model=t["model"],
                text=for_phone(t),
                at=t["created"],
                kind=t["kind"],
                seq=t["id"],
            )
            size += len(json.dumps(turn, ensure_ascii=False).encode("utf-8"))
            if turns and (size > 4_000_000 or len(turns) == 32):
                more = True
                break
            turns.append(turn)
        members = [
            dict(
                id=m["key"],
                name=m["name"],
                duty=m.get("duty", ""),
                model=m["model"],
                enabled=True,
            )
            for m in json.loads(r["members"])
        ]
        jobs = [
            dict(j)
            for j in c.execute(
                "SELECT id,action,member FROM meeting_requests WHERE room=? AND done=0 ORDER BY rowid",
                (rid,),
            )
        ]
        return dict(
            id=r["sync_id"],
            owner=r["owner"] or "desktop",
            parent=(c.execute("SELECT sync_id FROM meetings WHERE id=?", (r["parent_id"],)).fetchone() or [""])[0],
            refs=json.loads(r["material_refs"] or "[]"),
            title=r["title"],
            source=r["source"],
            members=members,
            created=r["created"],
            ended=r["ended"],
            closed=bool(r["closed"]),
            space=r["space"],
            turns=turns,
            cursor=turns[-1]["seq"] if turns else since,
            more=more,
            jobs=jobs,
        )


def push(db, room, owner, spaces):
    room_id = key(room.get("id"))
    turns = room.get("turns")
    if not isinstance(turns, list) or len(turns) > 32:
        raise HTTPException(400, "发言批次无效。")
    with db.transaction() as c:
        r = c.execute(
            "SELECT id,owner,deleted FROM meetings WHERE sync_id=?", (room_id,)
        ).fetchone()
        if r is not None and r["deleted"]:
            raise HTTPException(410, "会议已删除。")
        if r is not None and r["owner"] != owner:
            raise HTTPException(409, "这场会议由另一台设备处理。")
        members = room.get("members")
        if (
            not isinstance(members, list)
            or not members
            or room.get("space") not in spaces
        ):
            raise HTTPException(400, "会议室或参会成员无效。")
        mapped = [
            dict(
                key=field(m, "id", 160, required=True),
                name=field(m, "name", 500),
                duty=field(m, "duty", 32000),
                model=field(m, "model", 1000),
            )
            for m in members
            if isinstance(m, dict)
        ]
        if len(mapped) != len(members):
            raise HTTPException(400, "参会成员无效。")
        if r is None:
            rid = c.execute(
                """INSERT INTO meetings(sync_id,owner,space,title,source,members,created,closed)
                VALUES(?,?,?,?,?,?,?,0)""",
                (
                    room_id,
                    owner,
                    room["space"],
                    field(room, "title", 500, required=True),
                    field(room, "source", 32000),
                    json.dumps(mapped, ensure_ascii=False),
                    field(room, "created", 80),
                ),
            ).lastrowid
        else:
            rid = r["id"]
            c.execute("UPDATE meetings SET members=? WHERE id=?", (json.dumps(mapped, ensure_ascii=False), rid))
        if "refs" in room:
            refs = []
            routes = {"field": "/field/", "handbook": "/handbook/", "tool": "/concept/", "paper": "/?id="}
            if not isinstance(room["refs"], list):
                raise HTTPException(400, "资料列表无效。")
            for item in room["refs"]:
                if not isinstance(item, dict):
                    raise HTTPException(400, "资料编号无效。")
                kind = field(item, "kind", 16)
                slug = field(item, "id", 255, required=True)
                if kind not in routes or slug in {".", ".."} or not re.fullmatch(r"[\w.-]+", slug):
                    raise HTTPException(400, "资料编号无效。")
                if kind == "paper" and not re.fullmatch(r"[1-9][0-9]{0,17}", slug):
                    raise HTTPException(400, "文章编号无效。")
                refs.append(dict(kind=kind, id=slug, title=field(item, "title", 2000), url=routes[kind]+quote(slug, safe="")))
            c.execute("UPDATE meetings SET material_refs=? WHERE id=?", (json.dumps(refs, ensure_ascii=False), rid))
        parent = room.get("parent")
        if parent:
            parent_row = c.execute("SELECT id FROM meetings WHERE sync_id=? AND owner=? AND deleted=''", (key(parent),owner)).fetchone()
            if parent_row and parent_row[0] != rid:
                lineage = c.execute("""WITH RECURSIVE ancestors(id,parent_id) AS (
                    SELECT id,parent_id FROM meetings WHERE id=? UNION SELECT m.id,m.parent_id FROM meetings m
                    JOIN ancestors a ON a.parent_id=m.id) SELECT id FROM ancestors""",(parent_row[0],)).fetchall()
                if len(lineage)<=5 and rid not in {n[0] for n in lineage}:
                    c.execute("UPDATE meetings SET parent_id=? WHERE id=?", (parent_row[0],rid))
        elif parent == "":
            c.execute("UPDATE meetings SET parent_id=NULL WHERE id=?", (rid,))
        for t in turns:
            if not isinstance(t, dict) or t.get("kind", "speech") not in (
                "chair",
                "speech",
                "summary",
            ):
                raise HTTPException(400, "发言类型无效。")
            uid = key(t.get("uid"))
            if uid.startswith("desk-"):
                raise HTTPException(409, "这条发言属于电脑。")
            payload = (
                field(t, "who", 500),
                field(t, "model", 1000),
                field(t, "text", 1_000_000, required=True),
                field(t, "at", 80),
                t.get("kind", "speech"),
            )
            inserted = c.execute(
                """INSERT INTO meeting_turns(room,sync_id,speaker,model,text,created,kind)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(room,sync_id) DO NOTHING""",
                (rid, uid, *payload),
            )
            if not inserted.rowcount:
                original = c.execute(
                    """SELECT speaker,model,text,created,kind FROM meeting_turns
                                  WHERE room=? AND sync_id=?""",
                    (rid, uid),
                ).fetchone()
                if tuple(original) != payload:
                    raise HTTPException(409, "同一条发言出现不同内容，原记录已保留。")
        if room.get("closed") is True:
            c.execute(
                "UPDATE meetings SET closed=1,ended=? WHERE id=? AND COALESCE(closed,0)=0",
                (field(room, "ended", 80), rid),
            )
        return rid


def enqueue(db, rid, action, member):
    with db.transaction() as conn:
        pending = conn.execute(
            """SELECT 1 FROM meeting_requests WHERE room=? AND action=? AND member=? AND done=0""",
            (rid, action, member),
        ).fetchone()
        if not pending:
            conn.execute(
                "INSERT INTO meeting_requests(id,room,action,member) VALUES(?,?,?,?)",
                (uuid4().hex, rid, action, member),
            )
    return {"queued": True, "turns": []}
