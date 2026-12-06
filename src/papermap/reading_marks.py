"""Synchronize per-attribute UTF-16 ranges, leaving the underlying Markdown intact."""
import json
import re

from fastapi import HTTPException

STYLES = {"highlight", "bold", "italic", "underline", "ink:red", "ink:green", "ink:blue", "ink:purple", "ink:default"}


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS reading_mark_blocks(
        scope TEXT, block TEXT, title TEXT NOT NULL, value TEXT NOT NULL, spans TEXT NOT NULL,
        PRIMARY KEY(scope,block))""")
    db.execute("""CREATE TABLE IF NOT EXISTS reading_mark_receipts(
        scope TEXT, uid TEXT, PRIMARY KEY(scope,uid))""")


def merge(spans, start, end, style, on):
    result = []
    for span in spans:
        kind = span["style"].removeprefix("off:")
        same = kind == style or (kind.startswith("ink:") and style.startswith("ink:"))
        if not same or span["end"] <= start or span["start"] >= end:
            result.append(span)
            continue
        if span["start"] < start:
            result.append({**span, "end": start})
        if span["end"] > end:
            result.append({**span, "start": end})
    if style != "ink:default":
        result.append(dict(start=start, end=end, style=style if on else "off:"+style))
    return sorted(result, key=lambda span: span["start"])


def exchange(db, body, editable):
    scope, ops = body.get("scope"), body.get("ops", [])
    if not isinstance(scope, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", scope) or not isinstance(ops,list) or len(ops)>256:
        raise ValueError("标记同步请求无效。")
    if ops and not editable:
        raise HTTPException(403, "请开启电脑的资料整理权限。")
    schema(db)
    with db.transaction() as conn:
        for op in ops:
            if not isinstance(op,dict):
                raise ValueError("标记内容无效。")
            key, uid, value = (op.get(k) for k in ("key","uid","value"))
            if not all(isinstance(s,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}",s) for s in (uid,key)):
                raise ValueError("标记编号无效。")
            if conn.execute("SELECT 1 FROM reading_mark_receipts WHERE scope=? AND uid=?",(scope,uid)).fetchone():
                continue
            start,end,style,on = (op.get(k) for k in ("start","end","style","on"))
            if (not isinstance(value,str) or not isinstance(style,str) or style not in STYLES or type(on) is not bool
                    or type(start) is not int or type(end) is not int or not 0<=start<end<=len(value.encode("utf-16-le"))//2):
                raise ValueError("标记范围无效。")
            row=conn.execute("SELECT value,spans FROM reading_mark_blocks WHERE scope=? AND block=?",(scope,key)).fetchone()
            if row and row["value"]!=value:
                raise ValueError("原段落已变化，请重新打开。")
            spans=merge(json.loads(row["spans"]) if row else [],start,end,style,on)
            title=str(body.get("title") or "")[:160]
            conn.execute("""INSERT INTO reading_mark_blocks VALUES(?,?,?,?,?)
                ON CONFLICT(scope,block) DO UPDATE SET spans=excluded.spans,
                title=CASE WHEN excluded.title='' THEN reading_mark_blocks.title ELSE excluded.title END""",
                (scope,key,title,value,json.dumps(spans)))
            conn.execute("INSERT INTO reading_mark_receipts VALUES(?,?)",(scope,uid))
        rows=conn.execute("SELECT block,value,spans FROM reading_mark_blocks WHERE scope=? ORDER BY rowid",(scope,)).fetchall()
    return {"ok":True,"blocks":[dict(key=r["block"],value=r["value"],spans=json.loads(r["spans"])) for r in rows]}
