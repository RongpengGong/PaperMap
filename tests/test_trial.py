"""Trial area (试读区) and translated titles / abstracts on the new-literature page."""
import shutil
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from pathlib import Path

import pytest

from papermap import digest, evidence, tracking, tracking_translate, trial
from papermap.registry import now_iso
from papermap.web.app import create_app

from .conftest import OWN_DOI
from .test_pipeline import make_pipeline
from .test_web import _token


def add_candidate(registry, doi=OWN_DOI, title="Spatial atlas of fibroblasts", abstract="We map fibroblasts."):
    tracking.ensure_schema(registry)
    now = now_iso()
    cur = registry.execute(
        "INSERT INTO track_candidates(doi, title, title_key, abstract, oa_urls_json, created_at, updated_at, score) "
        "VALUES (?,?,?,?,?,?,?,5)", (doi.lower(), title, tracking.title_key(title), abstract, '["https://x/a.pdf"]', now, now))
    return cur.lastrowid


def setup(config, registry, pdfs, monkeypatch):
    pipe, comp = make_pipeline(config, registry)
    c = TestClient(create_app(config, registry, pipe), base_url="http://127.0.0.1:8765")

    def fake_download(url, folder, name, timeout=90):
        folder.mkdir(parents=True, exist_ok=True)
        return shutil.copy(pdfs["paper"], folder / name)

    monkeypatch.setattr(tracking, "_download", fake_download)
    # background work runs at once, so a test can look at the result
    real_import, real_keep = tracking._import_then_sync, trial._finish_keep  # noqa: SLF001
    later = []
    monkeypatch.setattr(tracking, "_import_then_sync", lambda *a: later.append((real_import, a)))
    monkeypatch.setattr(trial, "_finish_keep", lambda *a: later.append((real_keep, a)))
    pipe.run_later = lambda: [fn(*a) for fn, a in [later.pop(0) for _ in range(len(later))]]
    return c, pipe, comp


def test_take_in_goes_to_trial_then_keep(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    tok = _token(c)
    cid = add_candidate(registry)
    from .test_tracking import take_via_page

    r = take_via_page(c, tok, cid, "trial")
    assert r["ok"] and r["downloaded"] and r["dest"] == "trial"
    pipe.run_later()
    row = registry.paper_by_doi(OWN_DOI)
    pid = row["id"]
    # a card to read, but no classification, no field hub entry, no map node
    assert row["trial"] == 1 and row["status"] == "done" and row["kb_path"]
    assert comp.calls == 1 and comp.classify_calls == 0
    assert not registry.paper_field_rows(pid)
    assert f"p{pid}" not in [n["id"] for n in c.get("/api/graph").json()["nodes"]]
    # apart from the library: only in the trial list
    assert f'data-id="{pid}"' not in c.get("/").text
    trial_page = c.get("/?c=trial").text
    assert "从「新文献」收进来的论文先放在这里" in trial_page and f'data-id="{pid}"' in trial_page
    assert trial.count(registry) == 1
    panel = c.get(f"/paper/{pid}/panel").text
    assert "收录到文献库" in panel and "data-trial-bar" in panel
    # the candidate shows where the paper is
    assert "在试读区打开" in c.get("/tracking?status=imported").text
    # keep: classification runs now, notes etc. stay
    assert c.post(f"/api/trial/{pid}/keep", json={"csrf": tok}).json()["ok"]
    pipe.run_later()
    row = registry.get_paper(pid)
    assert row["trial"] == 0 and comp.classify_calls == 1 and registry.paper_field_rows(pid)
    assert trial.count(registry) == 0
    assert f"p{pid}" in [n["id"] for n in c.get("/api/graph").json()["nodes"]]
    assert "data-trial-bar" not in c.get(f"/paper/{pid}/panel").text


def test_drop_trashes_and_is_not_recommended_again(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    tok = _token(c)
    cid = add_candidate(registry)
    tracking.take_in(pipe, cid)  # the default destination is the trial area
    pipe.run_later()
    pid = registry.paper_by_doi(OWN_DOI)["id"]
    assert registry.get_paper(pid)["trial"] == 1
    qid = evidence.create_question(registry, "q")
    registry.execute("INSERT INTO evidence_entries(question_id, paper_id, page, revision, rects_json, quote, source, "
                     "stance, note, anchor_key, created_at) VALUES (?,?,0,'r','[]','x','text','supports','','a',?)",
                     (qid, pid, now_iso()))
    r = c.post(f"/api/trial/{pid}/drop", json={"csrf": tok}).json()
    assert not r["ok"] and r["confirm"] and r["evidence"] == 1  # asks first when there are excerpts
    assert c.post(f"/api/trial/{pid}/drop", json={"csrf": tok, "confirm": True}).json()["ok"]
    row = registry.get_paper(pid)
    assert row["status"] == "ignored" and row["trash_path"]
    tracking.sync_library(registry)
    assert registry.one("SELECT status FROM track_candidates WHERE id=?", (cid,))["status"] == "dismissed"
    # found again by a source: not a new candidate; the same PDF again: not re-imported
    lib = tracking._library_keys(registry)  # noqa: SLF001
    assert tracking.upsert(registry, {"doi": OWN_DOI, "title": "Spatial atlas of fibroblasts"}, 1, "openalex", lib) == (None, False)
    assert pipe.handle_path(pdfs["paper"]) in ("duplicate_file", "known")
    assert registry.get_paper(pid)["status"] == "ignored"


def test_direct_and_setting_and_dragged_later(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    # "直接收录": classified at once
    cid = add_candidate(registry)
    tracking.take_in(pipe, cid, "library")
    pipe.run_later()
    row = registry.paper_by_doi(OWN_DOI)
    assert row["trial"] == 0 and comp.classify_calls == 1
    with pytest.raises(ValueError):  # a library paper is deleted the normal way
        trial.drop(pipe, row["id"])


def test_pdf_for_a_waiting_trial_paper_from_the_main_window_joins_the_library(config, registry, pdfs, monkeypatch):
    """Rule (2026-12-14): only the trial area keeps trial papers; a PDF the user imports from the
    main window for a paper waiting in the trial area brings that paper into the library."""
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    cid = add_candidate(registry)
    registry.execute("UPDATE track_candidates SET oa_urls_json='[]', doi=? WHERE id=?", (OWN_DOI.lower(), cid))
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    r = tracking.take_in(pipe, cid)
    assert not r["downloaded"] and r["awaiting"] and r["dest"] == "trial"
    waiting = registry.paper_by_doi(OWN_DOI)
    assert waiting["status"] == "awaiting_pdf" and waiting["trial"] == 1 and comp.calls == 0
    assert pipe.handle_path(pdfs["paper"]) == "processed"  # the user drags the PDF in
    row = registry.paper_by_doi(OWN_DOI)
    assert row["id"] == waiting["id"] and row["status"] == "done" and row["kb_path"]
    assert row["trial"] == 0 and comp.classify_calls == 1


def test_pdf_dropped_in_the_trial_area_stays_there(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    cid = add_candidate(registry)
    registry.execute("UPDATE track_candidates SET oa_urls_json='[]', doi=? WHERE id=?", (OWN_DOI.lower(), cid))
    monkeypatch.setattr(tracking, "expand_urls", lambda urls: [])
    tracking.take_in(pipe, cid)
    pipe.import_dest[str(Path(pdfs["paper"]).resolve())] = "trial"
    assert pipe.handle_path(pdfs["paper"]) == "processed"
    row = registry.paper_by_doi(OWN_DOI)
    assert row["status"] == "done" and row["trial"] == 1 and comp.classify_calls == 0
    assert not pipe.import_dest


def test_setting_all_imports(config, registry, pdfs):
    config.raw["tracking"] = {"trial_all_imports": True}
    pipe, comp = make_pipeline(config, registry)
    pipe.handle_path(pdfs["paper"])
    assert registry.paper_by_doi(OWN_DOI)["trial"] == 1
    assert pipe.classify_papers("all") == {"skipped": 1}
    assert pipe.process_pending() == {}
    assert comp.classify_calls == 0


def test_stale_trial_reminder_in_review(config, registry, pdfs):
    pipe, _ = make_pipeline(config, registry)
    pipe.take_in_paths[str(pdfs["paper"].resolve())] = (0, "trial")
    pipe.handle_path(pdfs["paper"])
    pid = registry.paper_by_doi(OWN_DOI)["id"]
    assert digest.todo(registry)["trial_stale"] == 0
    old = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat(timespec="seconds")
    registry.update_paper(pid, trial_at=old)
    assert digest.todo(registry)["trial_stale"] == 1 and trial.stale(registry)[0]["id"] == pid


def test_candidate_titles_and_abstracts_translated(config, registry, pdfs, monkeypatch):
    config.raw["translation"]["default"] = "main"
    config.raw["translation"]["target_language"] = "zh"
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    cid = add_candidate(registry, doi="10.1/x")
    bare = add_candidate(registry, doi="10.1/y", title="A title with no abstract", abstract="")
    res = tracking_translate.translate_pending(pipe)
    assert res["done"] == 2
    row = registry.one("SELECT * FROM track_candidates WHERE id=?", (cid,))
    assert row["title_tr"] == "主模型译文1" and row["abstract_tr"] == "主模型译文2"
    assert registry.one("SELECT title_tr, abstract_tr FROM track_candidates WHERE id=?", (bare,))["title_tr"] == "主模型译文"
    # nothing left: a second round makes no call; a new abstract is translated again
    calls = comp.translate_calls
    assert tracking_translate.translate_pending(pipe)["done"] == 0 and comp.translate_calls == calls
    registry.execute("UPDATE track_candidates SET abstract='Now with an abstract.' WHERE id=?", (bare,))
    assert tracking_translate.translate_pending(pipe)["done"] == 1
    page = c.get("/tracking").text
    assert "主模型译文1" in page and "tr-abs-orig" in page and "We map fibroblasts." in page
    assert c.get(f"/api/tracking/translations?ids={cid},{bare}").json()["items"][str(cid)]["title"] == "主模型译文1"
    # English target: titles are already in it
    config.raw["translation"]["target_language"] = "en"
    assert tracking_translate.translate_pending(pipe)["skipped"]
    assert "data-tr-title" not in c.get("/tracking").text


def test_candidate_without_doi_is_linked_and_dropped(config, registry, pdfs, monkeypatch):
    c, pipe, comp = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(tracking, "_download",
                        lambda url, folder, name, timeout=90: shutil.copy(pdfs["nodoi"], folder / name))
    cid = add_candidate(registry, doi="", title="Doctoral thesis on hepatic stellate cell activation")
    registry.execute("UPDATE track_candidates SET doi=NULL WHERE id=?", (cid,))
    tracking.take_in(pipe, cid)
    pipe.run_later()
    cand = registry.one("SELECT status, paper_id FROM track_candidates WHERE id=?", (cid,))
    assert cand["status"] == "imported" and registry.get_paper(cand["paper_id"])["trial"] == 1
    trial.drop(pipe, cand["paper_id"])
    assert registry.one("SELECT status FROM track_candidates WHERE id=?", (cid,))["status"] == "dismissed"
