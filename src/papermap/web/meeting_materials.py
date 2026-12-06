"""Search the library and build a numbered source packet for a meeting."""

import re
from urllib.parse import quote

from fastapi import HTTPException

from .. import library_edits
from .app import _split_front

FOLDERS = {"field": "fields", "tool": "concepts", "handbook": "handbooks"}
ROUTES = {"field": "field", "tool": "concept", "handbook": "handbook"}
PAGE_SIZE = 30
SOURCE_BUDGET = 32000


def paper_ref(row):
    pid = str(row["id"])
    return {
        "kind": "paper",
        "id": pid,
        "title": row["title"] or row["doi"] or f"#{pid}",
        "url": "/?id=" + pid,
    }


def document_ref(kind, slug, field, text):
    meta, body = _split_front(text)
    heading = re.search(r"^#\s+(.+)$", body, re.M)
    title = meta.get("name") or (heading.group(1) if heading else slug)
    if kind == "field" and field:
        title = field["name_zh"] or title
    return {
        "kind": kind,
        "id": slug,
        "title": str(title),
        "url": f"/{ROUTES[kind]}/{quote(slug, safe='')}",
    }


def safe_document(config, kind, slug):
    folder = config.knowledge_dir / FOLDERS[kind]
    path = folder / (slug + ".md")
    if not re.fullmatch(r"[\w.-]+", slug) or not path.resolve().is_relative_to(
        config.knowledge_dir.resolve()
    ):
        raise HTTPException(400, "资料编号无效。")
    return path


def search(config, db, kind, q, group, offset):
    if kind not in (*FOLDERS, "paper") or offset < 0:
        raise HTTPException(400, "资料分类或页码无效。")
    q = q[:200].strip().casefold()
    if kind == "paper":
        conditions = ["p.status != 'ignored'"]
        args = []
        for token in q.split():
            conditions.append(
                "instr(lower(coalesce(p.title,'')||' '||coalesce(p.first_author,'')||' '||coalesce(p.journal,'')||' '||coalesce(p.doi,'')||' '||coalesce(p.year,'')),?)>0"
            )
            args.append(token)
        if group == "ungrouped":
            conditions.append(
                "NOT EXISTS(SELECT 1 FROM paper_collections pc WHERE pc.paper_id=p.id)"
            )
        elif group:
            if not group.isascii() or not group.isdigit() or len(group) > 18:
                raise HTTPException(400, "分组编号无效。")
            conditions.append("""p.id IN (WITH RECURSIVE tree(id) AS
                (SELECT id FROM collections WHERE id=? UNION SELECT c.id FROM collections c JOIN tree ON c.parent_id=tree.id)
                SELECT paper_id FROM paper_collections WHERE collection_id IN tree)""")
            args.append(int(group))
        rows = db.query(
            "SELECT p.id,p.title,p.doi,p.first_author,p.year FROM papers p WHERE "
            + " AND ".join(conditions)
            + " ORDER BY p.id DESC LIMIT ? OFFSET ?",
            (*args, PAGE_SIZE + 1, offset),
        )
        items = [
            dict(
                paper_ref(r),
                hint=" · ".join(str(x) for x in (r["first_author"], r["year"]) if x),
            )
            for r in rows
        ]
    else:
        fields = {
            r["slug"]: r
            for r in db.query(
                "SELECT * FROM fields WHERE status IN ('active','retired')"
            )
        }
        folder = config.knowledge_dir / FOLDERS[kind]
        slugs = sorted(
            fields if kind == "field" else (p.stem for p in folder.glob("*.md"))
        )
        items = []
        hidden = library_edits.edges(db, "handbooks") if kind == "handbook" else {}
        for slug in slugs:
            if slug in hidden:
                continue
            f = fields.get(slug)
            path = safe_document(config, kind, slug)
            text = ""
            if kind != "field":
                if not path.is_file():
                    continue
                with path.open(encoding="utf-8") as stream:
                    text = stream.read(8192)
            ref = document_ref(kind, slug, f, text)
            hint = (f["name_en"] or "") if f else slug
            haystack = " ".join(
                [ref["title"], slug, hint, (f["name_zh"] or "") if f else ""]
            ).casefold()
            if all(word in haystack for word in q.split()):
                items.append(dict(ref, hint=hint))
        items = items[offset : offset + PAGE_SIZE + 1]
    return {"items": items[:PAGE_SIZE], "more": len(items) > PAGE_SIZE}


def source_packet(config, db, pipeline, requested, read_paper):
    if not isinstance(requested, list):
        raise HTTPException(400, "资料列表无效。")
    documents = {}
    for item in requested:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("kind"), str)
            or not isinstance(item.get("id"), str)
        ):
            raise HTTPException(400, "资料编号无效。")
        kind, key = item["kind"], item["id"]
        if (kind, key) in documents:
            continue
        if kind == "paper":
            if not re.fullmatch(r"[1-9][0-9]{0,17}", key):
                raise HTTPException(400, "文章编号无效。")
            row = db.get_paper(int(key))
            if row is None or row["status"] == "ignored":
                raise HTTPException(404, "所选文章已移除。")
            ref = paper_ref(row)
            try:
                text = read_paper(int(key))
            except HTTPException:
                text = "\n".join(
                    str(row[k])
                    for k in ("first_author", "year", "journal", "doi", "abstract")
                    if row[k]
                )
                text = "仅有文献信息和已收录的摘要：\n" + text
        elif kind in FOLDERS:
            path = safe_document(config, kind, key)
            field = db.field_by_slug(key)
            if kind == "field" and field and not path.is_file():
                pipeline.refresh_fields({key})
            if not path.is_file():
                raise HTTPException(404, "所选资料已移除。")
            contents = path.read_text(encoding="utf-8")
            ref = document_ref(kind, key, field, contents)
            text = _split_front(contents)[1]
            if kind == "handbook":
                mapping = library_edits.edges(db, "handbooks")
                for part in library_edits.parts(mapping, key)[1:]:
                    chapter = safe_document(config, kind, part)
                    if chapter.is_file():
                        text += "\n\n" + _split_front(chapter.read_text("utf-8"))[1]
        else:
            raise HTTPException(400, "资料分类无效。")
        documents[kind, key] = (ref, text.strip())
    entries = list(documents.values())
    headings = [
        f"〔资料{i}〕 {ref['title']}\n" for i, (ref, _) in enumerate(entries, 1)
    ]
    remaining = SOURCE_BUDGET - sum(map(len, headings)) - 2 * len(entries)
    if entries and remaining < len(entries) * 128:
        raise HTTPException(400, "所选资料超过会议上下文容量，请减少资料后重试。")
    # Give short documents their full text and share the remaining space among longer ones.
    excerpts = [""] * len(entries)
    for filled, (index, (_, text)) in enumerate(
        sorted(enumerate(entries), key=lambda item: len(item[1][1]))
    ):
        share = remaining // (len(entries) - filled)
        excerpts[index] = text if len(text) <= share else text[: share - 1] + "…"
        remaining -= len(excerpts[index])
    packet = "\n\n".join(
        heading + excerpt for heading, excerpt in zip(headings, excerpts)
    )
    return [ref for ref, _ in entries], packet
