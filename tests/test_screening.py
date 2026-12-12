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
    assert c.post("/api/tracking/screen", json={"csrf": tok, "enabled": True, "auto": False, "model": "main"}).json()["ok"]
    # Reading candidates must work even when a subscription provider is unavailable.
    from unittest.mock import Mock
    from papermap import chat
    with monkeypatch.context() as offline:
        catalog = Mock(side_effect=RuntimeError("model provider offline"))
        quote = Mock(side_effect=RuntimeError("model provider offline"))
        offline.setattr(chat, "model_choices", catalog)
        offline.setattr(screening, "estimate", quote)
        assert c.get("/tracking").status_code == 200
        page = c.get(f"/tracking?lens={lid}").text
        catalog.assert_not_called()
        quote.assert_not_called()
    assert c.get("/api/tracking/screen/models").json()["models"][0]["key"] == "main"
    assert c.get(f"/api/tracking/lenses/{lid}/estimate").json()["pending"] == 2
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
    assert registry.one("SELECT COUNT(*) n FROM llm_calls WHERE purpose='tracking_screen'")["n"] >= 1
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
    screening.save_settings(config, {"enabled": True, "auto": True})
    assert screening.after_run(pipe) == 4  # both lenses, both candidates
    assert c.post(f"/api/tracking/lenses/{custom}", json={"csrf": tok, "delete": True}).json()["ok"]
    assert not registry.one("SELECT 1 FROM track_lens_scores WHERE lens_id=?", (custom,))
    est = c.get(f"/api/tracking/lenses/{lid}/estimate").json()
    assert est["ok"] and est["pending"] == 0


def test_phone_drafts_topic_and_filters_all_new_candidates(config, registry, pdfs, monkeypatch):
    import time
    from types import SimpleNamespace
    import pytest
    from papermap import mobile_screening

    _, pipe, _, *_ = setup(config, registry, pdfs, monkeypatch)
    monkeypatch.setattr(type(config), "model_ready", lambda self: True)
    call = lambda op, **kw: mobile_screening.request(config, registry, pipe, {"op": op, **kw})
    tracking.ensure_schema(registry)
    for i in range(72):
        registry.execute("INSERT INTO track_candidates(title,title_key,score,created_at,updated_at,status) VALUES(?,?,?,'now','now',?)",
                         (f"candidate {i}", f"title-{i}", 90-i, "later" if i == 71 else "new"))
    with pytest.raises(PermissionError):
        mobile_screening.request(config, registry, None, {"op": "enable"})
    call("enable")
    assert screening.settings(config)["auto"]
    draft = dict(name="libraries", description="Mobile library interfaces", keywords="library")

    batches = []
    def generate(system, user, validate, purpose, **kwargs):
        import re
        if purpose == "tracking_topic":
            assert user == "我要找适合移动设备的资料库"
            data = draft
        else:
            ids = re.findall(r"^\[(C\d+)\]", user, re.M)
            batches.append(ids)
            assert "Simplified Chinese" in system
            data = {"ranks": [{"id": cid, "score": 9 if cid == ids[-1] else 8.25, "reason": "题目与主题相符"} for cid in ids]}
        assert validate(data) == []
        return SimpleNamespace(data=data)
    monkeypatch.setattr(pipe.llm, "chat_json", generate)
    assert call("draft", description="我要找适合移动设备的资料库") == draft
    lid=call("save",kind="custom",**draft)["lens"]
    def wait_done():
        for _ in range(250):
            if not screening.status(lid)["running"]:
                break
            time.sleep(.02)
        assert not screening.status(lid)["running"]
        assert not screening.status(lid).get("error")

    wait_done()
    assert call("results", lens=lid)["total"] == 30
    assert {int(cid[1:]) for cid in batches[0]} == set(range(42,72))
    assert call("save",kind="custom",**draft)["lens"] == lid
    assert len(batches) == 1
    assert call("score", lens=lid)["total"] == 30
    wait_done()
    assert call("score", lens=lid)["total"] == 11
    wait_done()
    assert call("score", lens=lid)["total"] == 0
    assert [len(ids) for ids in batches] == [30,30,11]
    assert call("results", lens=lid, minimum=8.25)["total"] == 71
    assert len(call("results",lens=lid,minimum=8.25,offset=60)["rows"]) == 11
    high = call("results", lens=lid, minimum=9)
    assert high["pending"] == 0 and high["total"] == 3
    assert all(r["reason"] == "题目与主题相符" for r in high["rows"])
    screening.save_lens(registry,{**draft,"kind":"custom","description":"New scope"},lid)
    assert call("results",lens=lid,minimum=1)["total"] == 0


def test_upgrade_keeps_compatible_feedback_and_language_changes_invalidate_it(config, registry):
    import hashlib
    from papermap import mobile_screening

    screening.ensure_schema(registry)
    lid = screening.save_lens(registry, {"kind": "custom", "name": "ROBO1", "description": "肝癌研究"})
    lens = screening.get(registry, lid)
    text, _ = screening.profile(registry, lens)
    legacy = hashlib.sha1(("screen_v1\n" + text).encode()).hexdigest()[:16]
    for i, reason in enumerate(("涉及本主题", "Different topic"), 1):
        registry.execute("INSERT INTO track_candidates(id,title,title_key,created_at,updated_at) VALUES(?,?,?,'now','now')",
                         (i, f"paper {i}", f"title{i}"))
        registry.execute("INSERT INTO track_lens_scores VALUES(?,?,8,?,'',?,'now')", (lid, i, reason, legacy))
    config.raw["output_language"] = "zh"
    body = {"op": "results", "lens": lid, "minimum": 6}
    result = mobile_screening.request(config, registry, None, body)
    assert result["total"] == 1 and result["rows"][0]["reason"] == "涉及本主题"
    config.raw["output_language"] = "de"
    assert mobile_screening.request(config, registry, None, body)["total"] == 0


def test_low_scores_previews_exact_new_selection_and_reader_uses_same_lens(config, registry, pdfs, monkeypatch):
    from papermap import mobile_screening
    c, pipe, _, pid, *_ = setup(config, registry, pdfs, monkeypatch)
    tok = _token(c)
    tracking.run(pipe)
    lid = screening.save_lens(registry, {"kind": "custom", "name": "ROBO1", "description": "Liver research"})
    other = screening.save_lens(registry, {"kind": "custom", "name": "Other", "description": "Other"})
    sig = screening.signature(registry, screening.get(registry, lid), config)
    ids = [r["id"] for r in registry.query("SELECT id FROM track_candidates ORDER BY id")]
    for cid, value in zip(ids, [0, 4]):
        registry.execute("INSERT INTO track_lens_scores VALUES(?,?,?,'评分理由','',?,'now')", (lid, cid, value, sig))
    api = f"/api/tracking/lenses/{lid}/low-scores"
    body = {"csrf": tok, "threshold": 4}
    preview = c.post(api, json=body).json()
    assert preview["count"] == 1
    assert all(r["status"] == "new" for r in tracking.candidates(registry))
    assert not c.post(api, json={**body, "preview": "obsolete"}).json()["ok"]
    assert c.post(api, json={**body, "preview": preview["preview"]}).json()["count"] == 1
    cards = mobile_screening.request(config, registry, pipe, {"op":"results", "cards":True, "lens":lid})["cards"]
    assert [r["id"] for r in cards] == [ids[1]] and cards[0]["ai"][0]["score"] == 4 and cards[0]["impact"]
    registry.execute("UPDATE track_candidates SET paper_id=?,status='imported' WHERE id=?", (pid,ids[1]))
    view = screening.paper_view(registry, config, pid)
    assert view["selected"] == lid and view["rating"]["score"] == 4
    for choice in [other, 0, lid]:
        reply = c.post(f"/api/papers/{pid}/screen-lens",json={"csrf":tok,"lens":choice}).json()
        assert reply["ok"] and reply["selected"] == choice
        assert bool(reply["rating"]) == (choice == lid)
        assert screening.paper_view(registry,config,pid)["selected"] == choice
    assert not c.post(f"/api/papers/{pid}/screen-lens",json={"csrf":tok,"lens":99999}).json()["ok"]
    from papermap.journal_metrics import impact_label
    assert "4.9（2025）" in impact_label("Scientific Reports")
    assert "不适用" in impact_label("bioRxiv")
    assert "待核实" in impact_label("Unlisted")
