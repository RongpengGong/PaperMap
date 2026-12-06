"""Reversible library groupings. Source files remain editable and retain their links."""

import json
import re
from dataclasses import replace
from uuid import uuid4

import yaml

from . import taxonomy
from .kb_writer import USER_BEGIN, USER_END, atomic_write
from .newfields import make_slug


def edges(db, kind):
    return {
        r["source"]: r["target"]
        for r in db.query(
            "SELECT source,target FROM library_merges WHERE kind=? ORDER BY rowid",
            (kind,),
        )
    }


def root(mapping, key):
    while key in mapping:
        key = mapping[key]
    return key


def parts(mapping, key):
    children = {}
    for source, target in mapping.items():
        children.setdefault(target, []).append(source)
    ordered, stack = [], [key]
    while stack:
        item = stack.pop()
        ordered.append(item)
        stack.extend(reversed(children.get(item, [])))
    return ordered


def effective_taxonomy(db, tax):
    mapping = edges(db, "fields")
    if not mapping:
        return tax
    aliases = {}
    for c in tax.categories:
        if c.slug in mapping:
            aliases.setdefault(root(mapping, c.slug), []).extend(
                [c.slug, c.name_zh, c.name_en, *c.synonyms]
            )
    return taxonomy.Taxonomy(
        tax.name,
        [
            replace(
                c,
                synonyms=tuple(dict.fromkeys((*c.synonyms, *aliases.get(c.slug, [])))),
            )
            for c in tax.categories
            if c.slug not in mapping
        ],
        tax.source,
    )


def book_field(db, slug):
    row = db.one("SELECT field FROM handbook_fields WHERE slug=?", (slug,))
    key = row["field"] if row else slug
    return root(edges(db, "fields"), key)


def create(pipe, kind, name, axis, field):
    db = pipe.registry
    if (
        not isinstance(name, str)
        or not 0 < len(name.strip()) <= 160
        or len(name.splitlines()) != 1
    ):
        raise ValueError("请输入名称（最多 160 个字符）。")
    name = name.strip()
    with pipe._lock:
        tax = pipe.taxonomy()
        if kind == "fields":
            if axis not in ("method", "topic"):
                raise ValueError("请选择学科类型。")
            if db.one(
                "SELECT 1 FROM fields WHERE name_zh=? OR name_en=?", (name, name)
            ):
                raise ValueError("同名学科已存在。")
            taken = {
                r[0]
                for r in db.query(
                    "SELECT slug FROM fields UNION SELECT slug FROM pending_fields"
                )
            }
            slug = make_slug(name, name, taken)
            pipe._edit_taxonomy(
                lambda text: taxonomy.add_category_text(
                    text,
                    dict(
                        slug=slug,
                        axis=axis,
                        name_zh=name,
                        name_en=name,
                        description=name,
                    ),
                )
            )
            pipe.refresh_fields({slug})
        else:
            if field and field not in tax.by_slug:
                raise ValueError("请选择现有学科。")
            slug = "book-" + uuid4().hex[:16]
            path = pipe.config.knowledge_dir / "handbooks" / (slug + ".md")
            front = yaml.safe_dump({"name": name}, allow_unicode=True)
            atomic_write(
                path,
                f"---\n{front}---\n\n# {name}\n\n## 我的笔记\n\n{USER_BEGIN}\n\n{USER_END}\n",
            )
            db.execute("INSERT INTO handbook_fields VALUES(?,?)", (slug, field))
        return slug


TABLES = {
    "paper_fields": "paper_id",
    "evidence_question_fields": "question_id",
    "field_syntheses": "id",
}


def transfer(conn, a, b):
    changes = []
    for table, key in TABLES.items():
        for row in conn.execute(
            f"SELECT * FROM {table} WHERE field_id=?", (a,)
        ).fetchall():
            before = conn.execute(
                f"SELECT * FROM {table} WHERE field_id=? AND {key}=?", (b, row[key])
            ).fetchone()
            original = dict(row)
            moved = dict(original, field_id=b)
            if before and table == "paper_fields":
                def rank(r):
                    return (r["status"] == "accepted", r["source"] == "user", r["confidence"] or 0)

                moved = dict(max([before, moved], key=rank))
                moved["is_primary"] = max(
                    before["is_primary"] or 0, row["is_primary"] or 0
                )
                moved["note"] = "\n".join(
                    dict.fromkeys(x for x in [before["note"], row["note"]] if x)
                )
            conn.execute(
                f"DELETE FROM {table} WHERE field_id=? AND {key}=?", (a, row[key])
            )
            put(conn, table, moved)
            changes.append([table, original, dict(before) if before else None, moved])
    return changes


def put(conn, table, row):
    conn.execute(
        f"INSERT OR REPLACE INTO {table} ({','.join(row)}) VALUES({','.join('?' for _ in row)})",
        tuple(row.values()),
    )


def change_merge(pipe, kind, source, target, undo):
    db = pipe.registry
    if (
        not all(
            isinstance(s, str) and re.fullmatch(r"[\w.-]+", s) for s in (source, target)
        )
        or source == target
    ):
        raise ValueError("请选择两个不同的条目。")
    with pipe._lock:
        mapping = edges(db, kind)
        if undo and (mapping.get(source) != target or target in mapping):
            raise ValueError("请先撤销较晚的合并。")
        if not undo and (source in mapping or target in mapping):
            raise ValueError("条目已合并，请刷新。")
        if kind == "handbooks" and not all(
            (pipe.config.knowledge_dir / kind / (s + ".md")).is_file()
            for s in (source, target)
        ):
            raise ValueError("手册不存在。")
        with db.transaction() as conn:
            journal = []
            if kind == "fields":
                a, b = [
                    conn.execute("SELECT * FROM fields WHERE slug=?", (s,)).fetchone()
                    for s in (source, target)
                ]
                if not a or not b:
                    raise ValueError("学科不存在。")
                if not undo:
                    journal = transfer(conn, a["id"], b["id"])
                    conn.execute(
                        "UPDATE fields SET status='merged' WHERE id=?", (a["id"],)
                    )
                else:
                    journal = json.loads(
                        conn.execute(
                            "SELECT journal FROM library_merges WHERE kind=? AND source=?",
                            (kind, source),
                        ).fetchone()[0]
                    )
                    for table, old, before, moved in journal:
                        key = TABLES[table]
                        current = conn.execute(
                            f"SELECT * FROM {table} WHERE field_id=? AND {key}=?",
                            (b["id"], old[key]),
                        ).fetchone()
                        if not current or dict(current) != moved:
                            raise ValueError("关联记录在合并后已修改，请先核对。")
                        conn.execute(
                            f"DELETE FROM {table} WHERE field_id=? AND {key}=?",
                            (b["id"], old[key]),
                        )
                        if before:
                            put(conn, table, before)
                        put(conn, table, old)
                    conn.execute(
                        "UPDATE fields SET status='active' WHERE id=?", (a["id"],)
                    )
            if undo:
                conn.execute(
                    "DELETE FROM library_merges WHERE kind=? AND source=?",
                    (kind, source),
                )
            else:
                conn.execute(
                    "INSERT INTO library_merges VALUES(?,?,?,?)",
                    (kind, source, target, json.dumps(journal)),
                )
        if kind == "fields":
            pipe._taxonomy = None
            pipe.refresh_fields({source, target})
            for table, old, *_ in journal:
                if table == "paper_fields":
                    pipe._refresh_card(old["paper_id"])
