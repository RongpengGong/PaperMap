"""`papermap query`: read-only lookups shared with the MCP server (CLAUDE.md §20)."""
import json
import sqlite3

import pytest

from papermap import cli, evidence, query, resources, search
from papermap import config as cfgmod

from .conftest import make_pdf
from .test_pipeline import make_pipeline


@pytest.fixture
def library(config, registry, tmp_path):
    make_pipeline(config, registry)[0].taxonomy()  # syncs the taxonomy into `fields`
    pdf = make_pdf(tmp_path / "a.pdf", ["Title page of paper A", "Hepatocytes express CYP2E1 near the central vein.",
                                        "References 10.1000/x"])
    card = {"one_sentence": "Zonation is conserved.", "research_question": "Is zonation conserved?",
            "design": {"species": ["human"], "sample_size": "n=16", "platforms": ["Visium"]},
            "methods": ["Spatial transcriptomics"], "tools": ["Space Ranger"],
            "key_findings": ["CYP2E1 is pericentral."], "limitations": ["Small cohort."]}
    a = registry.create_paper(title="Liver zonation atlas", status="done", doi="10.1/a", year=2024,
                              first_author="Smith", journal="Nature", card_json=card)
    registry.upsert_file("a" * 64, str(pdf), pdf.stat().st_size, pdf.stat().st_mtime, paper_id=a)
    b = registry.create_paper(title="Fibrosis cohort", status="done", doi="10.1/b", year=2021,
                              first_author="Lee", journal="Hepatology", card_json={"one_sentence": "Fibrosis rises."})
    registry.create_paper(title="Trial paper", status="done", card_json={}, trial=1)
    registry.create_paper(title="Deleted paper", status="ignored", card_json={})
    field = registry.field_by_slug("spatial-transcriptomics")
    registry.set_paper_field(a, field["id"], status="accepted", source="llm", confidence=0.9, is_primary=1)
    qid = evidence.create_question(registry, "Is CYP2E1 pericentral?")
    evidence.add_entry(registry, qid, "", a, 1, "r" * 64, [[10, 20, 40, 35]],
                       "Hepatocytes express CYP2E1 near the central vein.", "native", "supports", "key")
    evidence.add_entry(registry, qid, "", b, 0, "s" * 64, [[10, 20, 40, 35]], "No zonation seen.", "native",
                       "opposes", "")
    resources.ensure_schema(registry)
    resources.store(registry, a, [{"kind": "geo", "label": "GEO", "accession": "GSE123", "url": "https://x",
                                   "role": "generated", "page": 1, "context": "Data are in GSE123."}])
    search.ensure_schema(registry)
    registry.execute("INSERT INTO search_index(paper_id,kind,page,label,body) VALUES (?,?,?,?,?)",
                     (a, "page", 1, "", "Hepatocytes express CYP2E1 near the central vein."))
    return {"a": a, "b": b, "q": qid, "field": "f:spatial-transcriptomics"}


def run(monkeypatch, capsys, config, *argv):
    monkeypatch.setattr(cfgmod, "load", lambda path=None: config)
    code = cli.main(["query", *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_lookups_cover_the_library_without_trial_or_deleted_papers(config, library):
    base = "http://127.0.0.1:8765"
    with query.open_library(config.db_path) as reg:
        listed = query.papers(reg, base)["items"]
        assert [p["title"] for p in listed] == ["Liver zonation atlas", "Fibrosis cohort"]
        assert listed[0]["one_sentence"] == "Zonation is conserved."
        assert [p["id"] for p in query.papers(reg, base, scope=library["field"])["items"]] == [library["a"]]
        assert query.papers(reg, base, contains="Lee")["items"][0]["id"] == library["b"]
        assert query.scopes(reg)["fields"][0]["scope"].startswith("f:")

        hit = query.search(reg, base, config.knowledge_dir, "CYP2E1")["items"][0]
        assert (hit["paper_id"], hit["page"]) == (library["a"], 2)
        assert hit["url"] == f"{base}/reader/{library['a']}?page=2"

        pages = query.pages(reg, base, config.knowledge_dir, library["a"], start=2, end=2)
        assert pages["page_count"] == 3 and pages["pages"][0]["page"] == 2
        assert "CYP2E1" in pages["pages"][0]["text"]
        cut = query.pages(reg, base, config.knowledge_dir, library["a"], max_chars=30)
        assert len(cut["pages"]) == 1 and cut["next_start"] == 2

        opposing = query.evidence(reg, base, library["q"], "opposes")
        assert [p["paper_id"] for p in opposing["papers"]] == [library["b"]]
        assert opposing["papers"][0]["evidence"][0]["page"] == 1

        table = query.compare(reg, base, [library["a"]])
        assert table["items"][0]["n"] == "n=16" and "GSE123" in table["items"][0]["data"]
        assert "Smith 2024 (paper" in table["markdown"]

        res = query.resources(reg, base, scope=library["field"])["items"]
        assert res[0]["accession"] == "GSE123" and res[0]["page"] == 2
        assert "@article" in query.cite(reg, [library["a"]])
        assert query.cite(reg, scope="star") == ""  # nothing starred

        with pytest.raises(query.NotFound):
            query.card(reg, base, config.knowledge_dir, 999)
        with pytest.raises(ValueError):
            query.papers(reg, base, scope="nonsense")


def test_the_library_cannot_be_changed_through_a_query(config, library):
    with query.open_library(config.db_path) as reg:
        with pytest.raises(PermissionError):
            reg.execute("DELETE FROM papers")
        with pytest.raises(sqlite3.OperationalError):
            reg.conn.execute("DELETE FROM papers")
        with pytest.raises(PermissionError):
            with reg.transaction():
                pass
    with pytest.raises(FileNotFoundError):
        query.ReadOnlyRegistry(config.data_dir / "missing.db")


def test_cli_prints_text_and_json(monkeypatch, capsys, config, library):
    code, out, _ = run(monkeypatch, capsys, config, "papers")
    assert code == 0 and "[paper" in out and "Trial paper" not in out
    code, out, _ = run(monkeypatch, capsys, config, "--json", "search", "CYP2E1")
    assert json.loads(out)["items"][0]["page"] == 2
    code, out, _ = run(monkeypatch, capsys, config, "evidence", str(library["q"]), "--stance", "supports")
    assert "[supports] p.2" in out and "Fibrosis cohort" not in out
    code, out, _ = run(monkeypatch, capsys, config, "pages", str(library["a"]), "--end", "1")
    assert "[p.1]" in out and "Title page" in out
    code, out, _ = run(monkeypatch, capsys, config, "cite", str(library["a"]), "--format", "ris")
    assert out.startswith("TY  -")
    code, _, err = run(monkeypatch, capsys, config, "card", "999")
    assert code == 1 and "not found" in err
