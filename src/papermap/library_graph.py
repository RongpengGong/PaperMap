"""Shared knowledge-map nodes and relationships for desktop and mobile views."""


def library_graph(registry, english_labels=False):
    fields = {
        f["id"]: f
        for f in registry.query(
            "SELECT * FROM fields WHERE status IN ('active','retired')"
        )
    }
    links = registry.query(
        "SELECT pf.paper_id, pf.field_id, pf.is_primary, p.title, p.year, p.first_author, p.journal "
        "FROM paper_fields pf JOIN papers p ON p.id=pf.paper_id "
        "WHERE pf.status='accepted' AND p.status='done'"
    )
    counts: dict[int, int] = {}
    papers: dict[int, dict] = {}
    by_paper: dict[int, list[int]] = {}
    for ln in links:
        counts[ln["field_id"]] = counts.get(ln["field_id"], 0) + 1
        by_paper.setdefault(ln["paper_id"], []).append(ln["field_id"])
        papers[ln["paper_id"]] = {
            "id": f"p{ln['paper_id']}",
            "kind": "paper",
            "url": f"/paper/{ln['paper_id']}",
            "label": f"{ln['first_author'] or '?'} {ln['year'] or ''}",
            "title": ln["title"] or "",
            "journal": ln["journal"] or "",
        }
    nodes = [
        {
            "id": f"f{fid}",
            "kind": f["axis"],
            "url": f"/field/{f['slug']}",
            "label": f["name_en"] if english_labels else f["name_zh"],
            "title": f["name_zh"] if english_labels else f["name_en"],
            "count": counts.get(fid, 0),
            "retired": f["status"] == "retired",
        }
        for fid, f in fields.items()
        if counts.get(fid) or f["status"] == "active"
    ]
    edges = [
        {
            "source": f"p{ln['paper_id']}",
            "target": f"f{ln['field_id']}",
            "primary": bool(ln["is_primary"]),
        }
        for ln in links
    ]
    co: dict[tuple[int, int], int] = {}
    for fids in by_paper.values():
        for i, a in enumerate(sorted(fids)):
            for b in sorted(fids)[i + 1 :]:
                co[(a, b)] = co.get((a, b), 0) + 1
    field_edges = [
        {"source": f"f{a}", "target": f"f{b}", "weight": w} for (a, b), w in co.items()
    ]
    from . import citations as ci

    cite_edges = [
        {"source": f"p{a}", "target": f"p{b}"}
        for a, b in ci.library_edges(registry)
        if a in papers and b in papers
    ]
    from . import questions as qmod

    q_nodes, q_edges = qmod.graph_parts(registry)
    shown = {n["id"] for n in nodes}
    q_edges = [e for e in q_edges if e["target"] in shown]
    q_nodes = [n for n in q_nodes if any(e["source"] == n["id"] for e in q_edges)]
    return {
        "nodes": nodes + list(papers.values()) + q_nodes,
        "paper_edges": edges,
        "field_edges": field_edges,
        "cite_edges": cite_edges,
        "question_edges": q_edges,
    }
