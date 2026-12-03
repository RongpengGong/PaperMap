"""AI screening lenses on the new-literature page."""
from papermap import projects, screening, tracking

from .test_tracking import setup
from .test_web import _token


def test_lenses_score_sort_filter_and_go_stale(config, registry, pdfs, monkeypatch):
    c, pipe, comp, pid, qid, a, b = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(type(config), "model_ready", lambda self: True)
    config.raw["tracking"] = {"model_rank": False}
    tracking.run(pipe)
    tok = _token(c)
    assert len(tracking.candidates(registry)) == 2
    # off by default: no lens scoring during runs, and scoring by hand is refused
    assert not screening.settings(config)["enabled"]

    proj = projects.create(registry, "肝癌成纤维细胞", "成纤维细胞小生境驱动免疫排斥")
    projects.link(registry, proj, "question", str(qid))
    assert not c.post("/api/tracking/lenses", json={"csrf": tok, "kind": "project"}).json()["ok"]
    lid = c.post("/api/tracking/lenses", json={"csrf": tok, "kind": "project", "project_id": proj}).json()["id"]
    text, qmap = screening.profile(registry, screening.get(registry, lid))
    assert "肝癌成纤维细胞" in text and f"[Q{qid}]" in text and "OPEN EVIDENCE GAPS" in text
    assert not c.post(f"/api/tracking/lenses/{lid}/score", json={"csrf": tok}).json()["ok"]  # switched off
    assert c.post("/api/tracking/screen", json={"csrf": tok, "enabled": True, "auto": True, "model": "main"}).json()["ok"]
    page = c.get(f"/tracking?lens={lid}").text
    assert "2</b> 篇候选没有打分" in page and "全部打分" in page

    r = c.post(f"/api/tracking/lenses/{lid}/score", json={"csrf": tok, "n": 0}).json()
    assert r["ok"] and r["total"] == 2
    for _ in range(200):
        if not c.get(f"/api/tracking/lenses/{lid}/status").json()["running"]:
            break
        import time
        time.sleep(0.02)
    assert comp.screen_calls == 1  # 30 per call
    lens = next(x for x in screening.lenses(registry) if x["id"] == lid)
    ranked = tracking.candidates(registry, lens=lens)
    assert "Fibroblast" in ranked[0]["title"] and screening.scores(registry, lens, [ranked[0]["id"]])[ranked[0]["id"]]["score"] == 9
    only = tracking.candidates(registry, lens=lens, min_score=6)
    assert [x["id"] for x in only] == [ranked[0]["id"]]
    page = c.get(f"/tracking?lens={lid}&min=6").text
    other = next(x["id"] for x in ranked if x["id"] != ranked[0]["id"])
    assert "AI 9" in page and "成纤维细胞小生境？" in page and f'id="cand-{other}"' not in page
    assert registry.one("SELECT purpose FROM llm_calls ORDER BY id DESC")["purpose"] == "tracking_screen"
    # nothing was decided for the researcher
    assert {x["status"] for x in tracking.candidates(registry)} == {"new"}

    # editing the lens makes the old scores out of date
    assert c.post(f"/api/tracking/lenses/{lid}", json={"csrf": tok, "kind": "project", "project_id": proj,
                                                       "keywords": "CAF"}).json()["ok"]
    lens = next(x for x in screening.lenses(registry) if x["id"] == lid)
    assert lens["pending"] == 2 and screening.scores(registry, lens, [ranked[0]["id"]])[ranked[0]["id"]]["stale"]
    assert not tracking.candidates(registry, lens=lens, min_score=6)

    # new candidates are scored after the daily run when the lens is on auto
    custom = c.post("/api/tracking/lenses", json={"csrf": tok, "kind": "custom", "name": "CAF",
                                                  "description": "fibroblasts in liver cancer"}).json()["id"]
    assert screening.after_run(pipe) == 4  # both lenses, both candidates
    assert c.post(f"/api/tracking/lenses/{custom}", json={"csrf": tok, "delete": True}).json()["ok"]
    assert not registry.one("SELECT 1 FROM track_lens_scores WHERE lens_id=?", (custom,))
    est = c.get(f"/api/tracking/lenses/{lid}/estimate").json()
    assert est["ok"] and est["pending"] == 0
