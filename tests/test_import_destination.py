"""Where an imported PDF goes (2026-12-14): the main window imports into the library, only the trial
area keeps trial papers; a PDF for a deleted paper is not swallowed; 最近导入 shows everything new."""
import shutil
import time

from papermap import trash, tracking
from papermap.pipeline import title_similarity

from .conftest import OWN_DOI, BODY, make_pdf
from .test_awaiting_pdf import candidate
from .test_trial import setup
from .test_web import _token


def imported(config, src, name):
    """A PDF dropped onto the window: a managed copy in the imported folder."""
    config.imported_dir.mkdir(parents=True, exist_ok=True)
    return shutil.copy(src, config.imported_dir / name)


def wait_for(fn, tries=300):
    for _ in range(tries):
        if fn():
            return True
        time.sleep(0.02)
    return False


def test_short_title_on_its_own_line_is_recognised():
    page = "DEVELOPMENT AT A GLANCE\nSlit-Robo signaling\nHeike Blockus and Alain Chédotal\nABSTRACT\n..."
    assert title_similarity("Slit-Robo signaling", "DEVELOPMENT AT A GLANCE Heike Blockus", page) == 100
    assert title_similarity("Robo signaling", "DEVELOPMENT AT A GLANCE", "Slit-Robo signaling in axons") < 85


def test_doi_printed_on_the_pdf_fills_the_paper_waiting_for_it(config, registry, pdfs, tmp_path, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    waiting = tracking.take_in(pipe, candidate(registry, doi=OWN_DOI), "trial")["paper_id"]
    assert registry.get_paper(waiting)["trial"] == 1
    # the title on page 1 does not match (a header taken for the title), but the DOI printed there does
    odd = make_pdf(tmp_path / "odd.pdf", [f"#JOURNAL SECTION AT A GLANCE\nhttps://doi.org/{OWN_DOI}\n{BODY}"])
    p = imported(config, odd, "odd.pdf")
    assert pipe.handle_path(p) == "processed"
    row = registry.get_paper(waiting)
    assert row["status"] == "done" and row["trial"] == 0 and comp.classify_calls == 1
    assert registry.one("SELECT count(*) AS n FROM papers WHERE status='doi_unverified'")["n"] == 0


def test_confirming_a_doi_in_review_writes_the_card_of_the_waiting_paper(config, registry, pdfs, tmp_path, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    waiting = tracking.take_in(pipe, candidate(registry, doi=OWN_DOI), "trial")["paper_id"]
    odd = make_pdf(tmp_path / "odd.pdf", [f"#JOURNAL SECTION AT A GLANCE\nhttps://doi.org/10.9999/unknown.1\n{BODY}"])
    assert pipe.handle_path(imported(config, odd, "odd.pdf")) == "doi_unverified"
    unverified = registry.one("SELECT id FROM papers WHERE status='doi_unverified'")["id"]
    assert pipe.resolve_unverified(unverified, OWN_DOI) == "processed"
    row = registry.get_paper(waiting)
    assert row["status"] == "done" and row["kb_path"] and row["trial"] == 0
    assert registry.get_paper(unverified) is None


def test_pdf_of_a_deleted_paper_asks_instead_of_disappearing(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    tok = _token(c)
    assert pipe.handle_path(imported(config, pdfs["paper"], "paper.pdf")) == "processed"
    pid = registry.paper_by_doi(OWN_DOI)["id"]
    trash.delete_paper(pipe, pid)
    # an inbox folder stays silent (a deleted paper is never imported again) ...
    assert pipe.handle_path(pdfs["paper"]) in ("duplicate_file", "known")
    assert not pipe.trash_hits
    # ... but a PDF dropped on the window is reported, and the extra copy is not kept
    with open(pdfs["paper"], "rb") as fh:
        r = c.post("/api/import", data={"csrf": tok}, files={"files": ("paper.pdf", fh, "application/pdf")}).json()
    assert r["ok"] and r["token"] and r["dest"] == "library"
    assert wait_for(lambda: c.get(f"/api/import/{r['token']}").json()["finished"])
    item = c.get(f"/api/import/{r['token']}").json()["items"][0]
    assert item["in_trash"] and item["paper_id"] == pid and item["outcome"] == "in_trash"
    assert not list(config.imported_dir.glob("paper*.pdf"))
    res = c.post(f"/paper/{pid}/restore", json={"csrf": tok, "to_library": True}).json()
    assert res["ok"], res
    assert registry.get_paper(pid)["status"] == "done"


def test_after_the_trash_was_emptied_the_users_import_wins(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    assert pipe.handle_path(imported(config, pdfs["paper"], "paper.pdf")) == "processed"
    pid = registry.paper_by_doi(OWN_DOI)["id"]
    trash.delete_paper(pipe, pid)
    shutil.rmtree(config.data_dir / registry.get_paper(pid)["trash_path"])
    registry.update_paper(pid, trash_path=None, status_detail="Deleted permanently")
    assert pipe.handle_path(imported(config, pdfs["paper"], "again.pdf")) == "processed"
    row = registry.get_paper(pid)
    assert row["status"] == "done" and row["kb_path"] and row["trial"] == 0 and comp.calls == 2


def test_recent_imports_list_shows_library_and_trial_papers(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    tracking.take_in(pipe, candidate(registry, doi="10.1/trial-one", title="A trial study of bile ducts"), "trial")
    assert pipe.handle_path(imported(config, pdfs["paper"], "paper.pdf")) == "processed"
    page = c.get("/?c=recent").text
    assert "最近导入" in page and "A trial study of bile ducts" in page and "试读区" in page and "缺 PDF" in page
    assert "A trial study of bile ducts" not in c.get("/").text.split('id="paper_list"', 1)[1]
    nav = c.get("/papers/navigation").text
    assert 'data-cid="recent"' in nav


def test_drop_in_the_trial_area_stays_in_the_trial_area(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    tok = _token(c)
    with open(pdfs["paper"], "rb") as fh:
        r = c.post("/api/import", data={"csrf": tok, "dest": "trial"},
                   files={"files": ("paper.pdf", fh, "application/pdf")}).json()
    assert r["dest"] == "trial"
    assert wait_for(lambda: c.get(f"/api/import/{r['token']}").json()["finished"])
    item = c.get(f"/api/import/{r['token']}").json()["items"][0]
    assert item["trial"] and registry.get_paper(item["paper_id"])["trial"] == 1
