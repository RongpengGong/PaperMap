"""The user's own corrections win (2026-12-14): edited metadata is locked against automatic updates,
and a PDF the user picks by hand replaces the shown one after a confirmation instead of a refusal."""
import json

import pytest
from fastapi.testclient import TestClient

from papermap import paper_meta, tracking, versions
from papermap.pipeline import NeedsConfirm
from papermap.web.app import create_app

from .conftest import BODY, OWN_DOI, OWN_TITLE, REF_DOIS, make_pdf
from .test_awaiting_pdf import candidate
from .test_import_destination import imported, wait_for
from .test_pipeline import make_pipeline
from .test_trial import setup
from .test_web import _token

NEW_DOI = "10.5555/corrected.2025.7"


def app_with_paper(config, registry, pdfs):
    pipe, comp = make_pipeline(config, registry)
    c = TestClient(create_app(config, registry, pipe), base_url="http://127.0.0.1:8765")
    assert pipe.handle_path(pdfs["paper"]) == "processed"
    return c, pipe, comp, registry.paper_by_doi(OWN_DOI)["id"]


def test_edited_fields_are_locked_and_shown_everywhere(config, registry, pdfs):
    c, pipe, comp, pid = app_with_paper(config, registry, pdfs)
    tok = _token(c)
    form = c.get(f"/paper/{pid}/meta-edit").json()
    assert form["values"]["title"] == OWN_TITLE and form["locked"] == []
    r = c.post(f"/paper/{pid}/meta-edit", json={"csrf": tok, "values": {
        "title": "Fibroblast niches in hepatocellular carcinoma: a spatial atlas",
        "authors": "Zhang, Wei\nLi Chen", "year": "2025", "doi": NEW_DOI, "pmid": "PMID: 4242", "type": "review"}}).json()
    assert r["ok"] and set(r["changed"]) == {"title", "authors", "year", "doi", "pmid", "type"}
    row = registry.get_paper(pid)
    assert row["title"].startswith("Fibroblast niches") and row["year"] == 2025 and row["doi"] == NEW_DOI
    assert row["first_author"] == "Zhang" and json.loads(row["meta_json"])["pmid"] == "4242"
    # the wrong DOI no longer matches PDFs to this paper; the new one does
    dois = {d["doi"] for d in registry.paper_dois(pid)}
    assert NEW_DOI in dois and OWN_DOI not in dois
    # the card's front matter follows; the folder keeps its name
    card = (config.knowledge_dir / row["kb_path"]).read_text("utf-8")
    assert "Fibroblast niches in hepatocellular carcinoma" in card and NEW_DOI in card
    assert "10-1234-demo-2024-001" in row["kb_path"]
    assert "Fibroblast niches in hepatocellular carcinoma" in c.get("/").text
    # an automatic update (metadata service, new version) cannot change what the user edited ...
    registry.update_paper(pid, title="Machine title", year=2024, journal="J Auto",
                          meta_json={"title": "Machine title", "year": 2024, "journal": "J Auto", "pmid": "1"})
    row = registry.get_paper(pid)
    meta = json.loads(row["meta_json"])
    assert row["title"].startswith("Fibroblast niches") and row["year"] == 2025 and meta["pmid"] == "4242"
    assert row["journal"] == "J Auto" and meta["journal"] == "J Auto"  # not edited: still updated
    # ... until the user unlocks the field
    assert c.post(f"/paper/{pid}/meta-unlock", json={"csrf": tok, "field": "year"}).json()["locked"] == \
        ["authors", "doi", "pmid", "title", "type"]
    registry.update_paper(pid, year=2023)
    assert registry.get_paper(pid)["year"] == 2023
    # a big title change offers a fresh card; nothing changed = nothing to do
    assert r["suggest_recard"]
    assert c.post(f"/paper/{pid}/meta-edit", json={"csrf": tok, "values": {"title": row["title"]}}).json()["changed"] == []


def test_bad_values_and_doi_conflicts(config, registry, pdfs):
    c, pipe, comp, pid = app_with_paper(config, registry, pdfs)
    tok = _token(c)
    other = registry.create_paper(doi="10.7777/other.1", title="Another paper", status="done")
    registry.add_doi(other, "10.7777/other.1")
    for values, word in (({"doi": "not a doi"}, "DOI"), ({"year": "25"}, "年份"), ({"title": " "}, "题目")):
        r = c.post(f"/paper/{pid}/meta-edit", json={"csrf": tok, "values": values}).json()
        assert not r["ok"] and word in r["message"]
    r = c.post(f"/paper/{pid}/meta-edit", json={"csrf": tok, "values": {"doi": "https://doi.org/10.7777/OTHER.1"}}).json()
    assert not r["ok"] and r["conflict"]["id"] == other and "Another paper" in r["message"]
    assert registry.get_paper(pid)["doi"] == OWN_DOI


def test_lookup_by_doi_fills_the_comparison(config, registry, pdfs):
    c, pipe, comp, pid = app_with_paper(config, registry, pdfs)
    tok = _token(c)
    r = c.post(f"/paper/{pid}/meta-lookup", json={"csrf": tok, "doi": f"https://doi.org/{OWN_DOI}"}).json()
    assert r["ok"] and r["values"]["title"] == OWN_TITLE and r["values"]["doi"] == OWN_DOI
    assert not c.post(f"/paper/{pid}/meta-lookup", json={"csrf": tok, "doi": "10.1/none"}).json()["ok"]


def test_correct_doi_for_an_unverified_paper_processes_it(config, registry, pdfs, tmp_path, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    tok = _token(c)
    odd = make_pdf(tmp_path / "odd.pdf", [f"#JOURNAL SECTION AT A GLANCE\nhttps://doi.org/10.9999/unknown.1\n{BODY}"])
    assert pipe.handle_path(imported(config, odd, "odd.pdf")) == "doi_unverified"
    pid = registry.one("SELECT id FROM papers WHERE status='doi_unverified'")["id"]
    assert c.post(f"/paper/{pid}/meta-edit", json={"csrf": tok, "values": {"doi": OWN_DOI}}).json()["ok"]
    assert wait_for(lambda: registry.get_paper(pid)["status"] == "done")
    assert registry.get_paper(pid)["doi"] == OWN_DOI


def test_recard_after_an_edit_is_queued_and_not_reachable_from_the_phone(config, registry, pdfs):
    from papermap import remote_web

    c, pipe, comp, pid = app_with_paper(config, registry, pdfs)
    submitted = []
    pipe._jobs = type("J", (), {"submit": lambda self, *a, **k: submitted.append(a)})()  # noqa: SLF001
    assert c.post(f"/paper/{pid}/recard", json={"csrf": _token(c)}).json()["ok"]
    assert submitted[0][0] == "recard_meta" and submitted[0][1] == pid
    assert remote_web.denied(f"/paper/{pid}/recard") and not remote_web.denied(f"/paper/{pid}/meta-edit")


def test_replacing_asks_instead_of_refusing_and_the_users_pick_is_shown(config, registry, pdfs):
    c, pipe, comp, pid = app_with_paper(config, registry, pdfs)
    tok = _token(c)
    other = make_pdf(pdfs["paper"].parent.parent / "other.pdf", [f"#Some cited work {REF_DOIS[0]}\ndoi: {REF_DOIS[0]}\n{BODY}"])

    def send(force=False):
        data = {"csrf": tok, **({"force": "1"} if force else {})}
        return c.post(f"/paper/{pid}/replace-pdf", data=data,
                      files={"file": ("other.pdf", other.read_bytes(), "application/pdf")}).json()

    r = send()
    assert not r["ok"] and r["confirm"] and r["kind"] == "doi" and REF_DOIS[0] in r["message"]
    r = send(force=True)
    assert r["ok"], r
    shown = pipe.pdf_for(pid)
    from papermap.evidence import document_revision
    assert document_revision(shown) == document_revision(other)
    # the user said it is this paper: the paper keeps its DOI and does not take the PDF's
    assert registry.get_paper(pid)["doi"] == OWN_DOI
    assert REF_DOIS[0] not in {d["doi"] for d in registry.paper_dois(pid)}
    # the same file again is still refused (nothing to do)
    again = send(force=True)
    assert not again["ok"] and not again.get("confirm")


def test_pdf_of_a_stray_record_moves_to_the_paper_the_user_chose(config, registry, pdfs, tmp_path, monkeypatch):
    """The Slit-Robo case: a PDF became a 'DOI to confirm' record instead of filling the waiting paper."""
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    tok = _token(c)
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    waiting = tracking.take_in(pipe, candidate(registry, doi="10.4444/waiting.1", title="A waiting study"), "library")["paper_id"]
    odd = make_pdf(tmp_path / "odd.pdf", [f"#JOURNAL SECTION AT A GLANCE\nhttps://doi.org/10.9999/unknown.1\n{BODY}"])
    assert pipe.handle_path(imported(config, odd, "odd.pdf")) == "doi_unverified"
    stray = registry.one("SELECT id FROM papers WHERE status='doi_unverified'")["id"]

    def attach(force=False):
        return c.post(f"/paper/{waiting}/attach-pdf", data={"csrf": tok, **({"force": "1"} if force else {})},
                      files={"file": ("odd.pdf", odd.read_bytes(), "application/pdf")}).json()

    r = attach()
    assert not r["ok"] and r["confirm"] and r["kind"] == "move"
    assert attach(force=True)["ok"]
    assert wait_for(lambda: registry.get_paper(waiting)["status"] == "done")
    assert registry.get_paper(stray) is None  # the stray record is folded into the paper


def test_replace_on_a_paper_waiting_for_its_pdf_adds_it(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    pid = tracking.take_in(pipe, candidate(registry, doi=OWN_DOI), "library")["paper_id"]
    r = c.post(f"/paper/{pid}/replace-pdf", data={"csrf": _token(c)},
               files={"file": ("p.pdf", pdfs["paper"].read_bytes(), "application/pdf")}).json()
    assert r["ok"], r
    assert wait_for(lambda: registry.get_paper(pid)["status"] == "done")


def test_preprint_chosen_over_the_published_version_is_shown(config, registry, pdfs):
    from .test_versions import PRE
    from .conftest import FakeMetadata

    meta = FakeMetadata()
    meta.works[PRE] = {"doi": PRE, "title": OWN_TITLE, "authors": [], "year": 2026, "journal": "bioRxiv",
                       "type": "posted-content", "relations": {"is-preprint-of": [OWN_DOI]}, "abstract": ""}
    pipe, comp = make_pipeline(config, registry, meta=meta)
    assert pipe.handle_path(pdfs["paper"]) == "processed"
    pid = registry.paper_by_doi(OWN_DOI)["id"]
    pre_pdf = make_pdf(pdfs["paper"].parent.parent / "pre.pdf", [f"#{OWN_TITLE}\ndoi: https://doi.org/{PRE}\n{BODY}"])
    with pytest.raises(NeedsConfirm) as exc:
        pipe.replace_pdf(pid, pre_pdf)
    assert exc.value.kind == "preprint"
    res = pipe.replace_pdf(pid, pre_pdf, force=True)
    assert versions.versions(config.knowledge_dir, registry, pid)[0]["file_id"] == res["file_id"]
    assert paper_meta.locked(registry.get_paper(pid)) == []
