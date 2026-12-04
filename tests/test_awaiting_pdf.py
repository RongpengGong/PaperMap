"""Papers taken in without a free PDF wait for one; the user adds it from the paper's panel."""
from papermap import tracking
from papermap.registry import now_iso

from .conftest import OWN_DOI, OWN_TITLE
from .test_trial import setup
from .test_web import _token


def candidate(registry, doi=None, pmid=None, title=OWN_TITLE, status="new", dest=None):
    tracking.ensure_schema(registry)
    now = now_iso()
    return registry.execute(
        "INSERT INTO track_candidates(doi, pmid, title, title_key, abstract, oa_urls_json, created_at, updated_at, "
        "score, status, dest, authors_json) VALUES (?,?,?,?,?,'[]',?,?,5,?,?,?)",
        (doi, pmid, title, tracking.title_key(title), "An abstract.", now, now, status, dest or "library",
         '["Wei Zhang", "Li Chen"]')).lastrowid


def attach(c, tok, pid, path):
    with open(path, "rb") as fh:
        return c.post(f"/paper/{pid}/attach-pdf", data={"csrf": tok}, files={"file": ("x.pdf", fh, "application/pdf")}).json()


def test_attach_checks_the_pdf_belongs_to_the_paper(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    tok = _token(c)
    other = tracking.take_in(pipe, candidate(registry, doi="10.1/other", title="Another study"), "library")
    assert other["awaiting"]
    r = attach(c, tok, other["paper_id"], pdfs["paper"])
    assert not r["ok"] and OWN_DOI in r["message"]
    assert registry.get_paper(other["paper_id"])["status"] == "awaiting_pdf"

    # known only by PMID: the right PDF fills it, and the card is written in the background
    res = tracking.take_in(pipe, candidate(registry, pmid="999"), "library")
    pid = res["paper_id"]
    row = registry.get_paper(pid)
    assert row["status"] == "awaiting_pdf" and row["first_author"] == "Zhang" and row["trial"] == 0
    assert "PubMed" in c.get(f"/paper/{pid}/panel").text and "pubmed.ncbi.nlm.nih.gov/999/" in c.get(f"/paper/{pid}/panel").text
    assert "缺 PDF" in c.get("/?status=awaiting_pdf").text
    r = attach(c, tok, pid, pdfs["paper"])
    assert r["ok"], r
    for _ in range(200):
        if registry.get_paper(pid)["status"] == "done" and registry.get_paper(pid)["kb_path"]:
            break
        import time
        time.sleep(0.02)
    row = registry.get_paper(pid)
    assert row["status"] == "done" and row["doi"] == OWN_DOI and row["kb_path"] and comp.calls == 1
    assert not attach(c, tok, pid, pdfs["paper"])["ok"]  # already has its PDF


def test_old_to_download_list_moves_once(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    a = candidate(registry, doi="10.1/a", title="Waiting one", status="wanted", dest="trial")
    b = candidate(registry, doi="10.1/b", title="Waiting two", status="wanted", dest="library")
    assert tracking.maybe_migrate_wanted(pipe) == 2
    assert tracking.maybe_migrate_wanted(pipe) == 0
    pa = registry.one("SELECT paper_id FROM track_candidates WHERE id=?", (a,))["paper_id"]
    pb = registry.one("SELECT paper_id FROM track_candidates WHERE id=?", (b,))["paper_id"]
    assert registry.get_paper(pa)["trial"] == 1 and registry.get_paper(pb)["trial"] == 0
    assert registry.get_paper(pa)["status"] == "awaiting_pdf" and comp.calls == 0
    assert "正在找 PDF" not in c.get("/tracking").text  # the transient tab hides when empty
