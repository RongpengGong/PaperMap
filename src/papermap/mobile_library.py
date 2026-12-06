"""Read-only views of shared library records for the mobile interface."""

import json
import re

from . import clips, digest, evidence, mobile_home, qa
from .mobile_handbook import document


def organize(pipeline, kind, body):
    from . import library_edits
    from .web.app import _split_front
    if kind not in ("fields", "handbooks"):
        raise ValueError("无效的资料类型。")
    op = body.get("op")
    db = pipeline.registry
    if op == "create":
        library_edits.create(pipeline, kind, body.get("name"), body.get("axis", "topic"), body.get("field", ""))
    elif op == "link" and kind == "handbooks":
        source, field = body.get("source"), body.get("field", "")
        directory = pipeline.config.knowledge_dir / kind
        if not isinstance(source, str) or not re.fullmatch(r"[\w.-]+", source):
            raise ValueError("手册不存在。")
        path = directory / (source + ".md")
        if not path.is_file() or path.resolve().parent != directory.resolve():
            raise ValueError("手册不存在。")
        if field and field not in pipeline.taxonomy().by_slug:
            raise ValueError("请选择现有学科。")
        db.execute("INSERT OR REPLACE INTO handbook_fields VALUES(?,?)", (source, field))
    elif op in ("merge","undo"):
        library_edits.change_merge(pipeline, kind, body.get("source"), body.get("target"), op == "undo")
    elif op != "manage":
        raise ValueError("无效的整理操作。")
    mapping = library_edits.edges(db, kind)
    if kind == "fields":
        names = {r["slug"]: r["name_zh"] for r in db.active_fields()}
    else:
        directory = pipeline.config.knowledge_dir / kind
        names = {p.stem: _split_front(p.read_text("utf-8"))[0].get("name") or p.stem
                 for p in directory.glob("*.md") if p.resolve().parent == directory.resolve()}
    return dict(fields=[dict(key=r["slug"], label=r["name_zh"]) for r in db.active_fields()] if kind == "handbooks" else [],
                items=[dict(key=k,label=str(v)) for k,v in names.items() if k not in mapping],
                merges=[dict(source=a,target=b) for a,b in mapping.items()])


def page(config, db, body):
    section, key = body.get("section"), body.get("key", "")
    if not isinstance(key, str) or len(key) > 250:
        raise ValueError("无效的记录编号")
    number = int(key) if re.fullmatch(r"[0-9]{1,12}", key) else 0
    rows = []

    def add(title, text="", *, key="", paper=0, page=-1, quote=""):
        rows.append(
            dict(
                title=str(title or ""),
                text=str(text or ""),
                key=str(key),
                paper=paper or 0,
                page=page if page is not None else -1,
                quote=quote or "",
            )
        )

    def markdown_row(title, source, namespace):
        add(title, source)
        rows[-1].update(document(db, namespace, source))

    if section == "/digest":
        if number:
            report = digest.get(db, number)
            if report:
                markdown_row(
                    report["period"],
                    digest.markdown(config, report["data"], report["summary"] or ""), f"digest/{number}",
                )
        else:
            scope = key or "today"
            data = mobile_home.overview(config, db, scope)
            if data["summary"]:
                markdown_row("已保存的总结", data["summary"]["text"], f"digest/summary/{scope}")
            for group in data["done"]["groups"]:
                for item in group["items"]:
                    url = item.get("url") or ""
                    paper = re.match(r"/(?:reader/|paper/|\?id=)(\d+)", url)
                    add(
                        item["text"],
                        item.get("extra"),
                        paper=int(paper[1]) if paper else 0,
                    )
            for report in digest.history(db):
                add(
                    report["period"]
                    + (" · 周报" if report["kind"] == "week" else " · 月报"),
                    key=report["id"],
                )
    elif section == "/evidence":
        if number:
            q = db.one(
                "SELECT title,judgment FROM evidence_questions WHERE id=? AND status='active'",
                (number,),
            )
            if q:
                markdown_row(q["title"], q["judgment"] or "", f"evidence/{number}")
                for e in evidence.get_entries(db, number):
                    text = "\n".join(
                        filter(None, (e["quote"] or e["region_label"], e["note"]))
                    )
                    add(
                        f"{evidence.STANCES[e['stance']]} · {e['title']} · 第 {e['page'] + 1} 页",
                        text,
                        paper=e["paper_id"],
                        page=e["page"],
                        quote=e["quote"],
                    )
        else:
            for q in evidence.questions(db):
                add(q["title"], f"{q['total']} 条证据", key=q["id"])
    elif section == "/qa":
        qa.ensure_schema(db)
        if number:
            r = db.one(
                "SELECT question,answer,sources_json FROM qa_history WHERE id=?",
                (number,),
            )
            if r:
                markdown_row(r["question"], r["answer"] or "", f"qa/{number}")
                for s in json.loads(r["sources_json"]):
                    add(
                        s.get("title"),
                        s.get("who"),
                        paper=s.get("paper_id"),
                        page=s.get("page"),
                    )
        else:
            for r in db.query(
                "SELECT id,question,created_at FROM qa_history ORDER BY id DESC"
            ):
                add(r["question"], r["created_at"], key=r["id"])
    elif section == "/squads":
        from .squad import store

        if number:
            run = store.get_run(db, number)
            if run:
                markdown_row(run["title"], run["result_md"] or run["goal"] or "", f"squads/{number}")
                for task in db.query(
                    "SELECT member,title,instructions FROM squad_tasks WHERE run_id=? ORDER BY id",
                    (number,),
                ):
                    add(task["member"] + " · " + task["title"], task["instructions"])
        else:
            for run in store.runs(db):
                add(run["title"], run["message"] or run["goal"], key=run["id"])
    elif section == "/clips":
        for r in clips.listing(db):
            add(
                r["title"] or "收藏",
                "\n".join(filter(None, (r["text"], r["note"]))),
                paper=r["paper_id"],
                page=r["page"],
            )
    elif section == "/map":
        from .library_graph import library_graph

        graph = library_graph(db)
        nodes = {n["id"]: n for n in graph["nodes"]}

        def node_row(n, relation=""):
            title = n["title"] if n["kind"] in ("paper", "question") else n["label"]
            add(title, relation or n["label"], key=n["id"])

        if not key:
            for node in nodes.values():
                node_row(node)
        elif key in nodes:
            node = nodes[key]
            if node["kind"] == "paper":
                add(node["title"], node["journal"], paper=int(key[1:]))
            elif node["kind"] == "question":
                add(node["title"], "研究问题")
                for entry in evidence.get_entries(db, int(key[1:])):
                    add(
                        entry["title"],
                        entry["quote"] or entry["note"],
                        paper=entry["paper_id"],
                        page=entry["page"],
                        quote=entry["quote"],
                    )
            else:
                add(node["label"], node["title"])
            for group, outgoing, incoming in (
                ("paper_edges", "所属学科", "论文"),
                ("field_edges", "共同收录论文的学科", "共同收录论文的学科"),
                ("cite_edges", "引用了", "被引用于"),
                ("question_edges", "关联学科", "研究问题"),
            ):
                for edge in graph[group]:
                    if edge["source"] == key and edge["target"] in nodes:
                        node_row(nodes[edge["target"]], outgoing)
                    elif edge["target"] == key and edge["source"] in nodes:
                        node_row(nodes[edge["source"]], incoming)
    elif section == "/fields":
        if key:
            field = db.one("SELECT * FROM fields WHERE id=?", (number,)) if number else db.field_by_slug(key)
            if field:
                add(field["name_zh"], field["description"])
                from . import library_edits
                directory = config.knowledge_dir / "fields"
                mapping = library_edits.edges(db, "fields")
                for slug in library_edits.parts(mapping, library_edits.root(mapping, field["slug"])):
                    path = directory / (slug + ".md")
                    if path.is_file() and path.resolve().parent == directory.resolve():
                        markdown_row("学科笔记", path.read_text("utf-8"), "fields/" + slug)
                for r in db.field_paper_rows(field["id"]):
                    add(r["title"], r["first_author"], paper=r["paper_id"])
        else:
            for f in db.query("SELECT id,name_zh,name_en FROM fields WHERE status IN ('active','retired') "
                              "AND slug NOT IN (SELECT source FROM library_merges WHERE kind='fields') ORDER BY sort_order"):
                add(f["name_zh"], f["name_en"], key=f["id"])
    elif section == "/concepts":
        directory = config.knowledge_dir / "concepts"
        for path in sorted(directory.glob("*.md")):
            if path.resolve().parent != directory.resolve():
                continue
            if key and path.stem == key:
                markdown_row(path.stem, path.read_text("utf-8"), "concepts/" + key)
                break
            if not key:
                add(path.stem, key=path.stem)
    elif section == "/handbooks":
        directory = config.knowledge_dir / "handbooks"
        from . import library_edits
        from .web.app import _split_front
        merged = library_edits.edges(db, "handbooks")
        chapters = library_edits.parts(merged, library_edits.root(merged, key)) if key else []
        paths = {p.stem: p for p in directory.glob("*.md") if p.resolve().parent == directory.resolve()}
        for slug in chapters if key else sorted(paths.keys() - merged.keys()):
            if slug not in paths:
                continue
            source = paths[slug].read_text("utf-8")
            field = db.field_by_slug(slug)
            title = _split_front(source)[0].get("name") or (field["name_zh"] if field else slug)
            if key:
                add(title, source)
                rows[-1].update(document(db, slug, source))
            else:
                add(title, key=slug)
    else:
        raise ValueError("未支持的资料页面")
    return {"rows": rows}
