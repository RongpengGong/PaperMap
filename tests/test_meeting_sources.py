"""Members of a meeting look literature up, and every citation is checked against what they saw."""

import json
from types import SimpleNamespace

import pytest

from papermap import meeting_sources, tracking
from papermap.meeting_sync import for_phone

from .conftest import OWN_DOI
from .test_meeting_talk import names, room  # noqa: F401


def look(*calls, lead=""):
    return lead + json.dumps({"look": [dict(tool=t, args=a) for t, a in calls]}, ensure_ascii=False)


@pytest.fixture
def lab(room, registry, monkeypatch):  # noqa: F811
    work = dict(doi="10.1/outside", title="Outside paper", abstract="Niches in tumours.", year=2023, journal="Cell",
                authors=[{"name": "Lee"}], oa_urls=[], openalex_id="W9")
    room.asked = []
    monkeypatch.setattr(tracking.OpenAlexSource, "_get", lambda self, flt, *a: room.asked.append(flt) or [dict(work)])
    monkeypatch.setattr(tracking.PubMedSource, "search", lambda *a, **k: [])
    room.pid = registry.paper_by_doi(OWN_DOI)["id"]
    return room


def stored(registry):
    return registry.query("SELECT * FROM meeting_turns ORDER BY id DESC LIMIT 1")[0]


def test_a_member_searches_reads_and_cites_pages(lab, registry):
    lab.create()
    p = f"P{lab.pid}"
    lab.says = [look(("find_in_paper", dict(paper_id=lab.pid, query="fibroblast")), ("external_search", dict(query="tumour niche")), lead="先查一下。"),
                f"库内看到生境 [{p} p.1]，别处也有 [W1]。编造的 [P999] 和 [W77]，错页 [{p} p.40]。"]
    lab.send("say", text="@图表解读员 有文献支持吗")
    last = lab.settle()[-1]
    assert names(lab) == ["图表解读员"] * 2 and "你查到的资料" in lab.spoken[1][2] and "Outside paper" in lab.spoken[1][2]
    assert last["text"].count(meeting_sources.UNKNOWN) == 2 and "P999" not in last["text"] and "W77" not in last["text"]
    assert last["text"].endswith(f"错页 [{p}]。")  # the page nobody saw is dropped, the paper stays
    assert f"/reader/{lab.pid}?page=1" in last["html"] and "https://doi.org/10.1/outside" in last["html"]
    mine, outside = last["sources"]
    assert (mine["read"], mine["pages"], mine["outside"]) == ("snippet", [1], False)
    assert (outside["read"], outside["label"], outside["paper"]) == ("abstract", "Lee 2023", 0)
    assert [s["where"] for s in last["searched"]] == ["paper", "outside"]
    assert len(lab.asked) == 1 and "tumour niche" in lab.asked[0] and "有文献支持吗" not in lab.asked[0]
    page = lab.web.get(lab.url).text
    assert "Outside paper" in page and "[W1]" not in page.split('id="mr-live"')[0].split('class="mr-op"')[0]
    text = for_phone(stored(registry))
    assert "Lee 2023, doi:10.1/outside" in text and "[W1]" not in text
    # who speaks later knows what the markers mean and may use them without searching again
    lab.says = "我同意 [W1]。"
    lab.send("say", text="@反方评议员 你呢")
    last = lab.settle()[-1]
    assert "[W1] Lee 2023《Outside paper》（只看过摘要）" in lab.spoken[-1][2]
    assert last["sources"][0]["mark"] == "W1" and last["searched"] == []


def test_reading_the_pages_counts_more_than_a_passage(lab):
    lab.create()
    lab.says = [look(("search_library", dict(query="fibroblast"))), look(("read_pages", dict(paper_id=lab.pid, start=1, end=1))), f"见 [P{lab.pid} p.1; P{lab.pid}, p.2]。"]
    lab.send("say", text="@图表解读员 查查")
    last = lab.settle()[-1]
    assert (last["sources"][0]["read"], last["sources"][0]["pages"]) == ("pages", [1])


def test_searching_without_a_result_is_said(lab, monkeypatch):
    lab.create()
    monkeypatch.setattr(tracking.OpenAlexSource, "_get", lambda *a: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(tracking.PubMedSource, "search", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    lab.says = [look(("external_search", dict(query="x"))), "没有查到文献支持。"]
    lab.send("say", text="@图表解读员 查查")
    last = lab.settle()[-1]
    assert last["sources"] == [] and last["searched"][0]["failed"] and "ERROR" in lab.spoken[1][2]


def test_a_site_that_hangs_does_not_hold_up_the_other(lab, monkeypatch):
    import threading

    from papermap.squad import tools

    free = threading.Event()
    monkeypatch.setattr(tools, "SEARCH_SECONDS", .3)
    monkeypatch.setattr(tracking.PubMedSource, "search", lambda *a, **k: free.wait(20) and [])
    lab.create()
    lab.says = [look(("external_search", dict(query="niche"))), "见 [W1]。"]
    lab.send("say", text="@图表解读员 查查")
    last = lab.settle()[-1]
    free.set()
    assert last["sources"][0]["mark"] == "W1" and last["searched"][0]["missed"] == ["PubMed"]


def test_a_used_up_quota_is_reported_at_once(registry, monkeypatch):
    import httpx

    from papermap.metadata import MetadataClient, MetadataUnavailable

    md = MetadataClient(registry)
    monkeypatch.setattr(md, "http", SimpleNamespace(get=lambda *a, **k: httpx.Response(429, headers={"Retry-After": "38000"})))
    with pytest.raises(MetadataUnavailable, match="429"):
        md._get_json("https://api.openalex.org/works", cache=False)


def test_look_ups_are_limited_and_read_only(lab, registry):
    lab.create()
    before = registry.one("SELECT count(*) AS n FROM squad_proposals")["n"] if registry.one("SELECT 1 FROM sqlite_master WHERE name='squad_proposals'") else 0
    lab.says = look(("propose_question", dict(title="新问题")), *[("library_overview", {})] * 5, lead="还想查。")
    lab.send("say", text="@图表解读员 查查")
    last = lab.settle()[-1]
    assert len(lab.spoken) == meeting_sources.ROUNDS + 1 and "不能再查" in lab.spoken[-1][1]
    assert last["text"] == "还想查。" and "not available to you" in lab.spoken[1][2]
    assert "还可以查 3 轮" in lab.spoken[0][1]
    after = registry.one("SELECT count(*) AS n FROM squad_proposals")["n"] if registry.one("SELECT 1 FROM sqlite_master WHERE name='squad_proposals'") else 0
    assert before == after


def test_searchers_search_first(lab):
    lab.create(members={"searcher": "custom|a", "figures": "custom|a"})
    lab.send("say", text="@检索员 找找")
    lab.settle()
    assert meeting_sources.SEARCHER in lab.spoken[0][1] and "还可以查 5 轮" in lab.spoken[0][1]
    lab.send("say", text="@图表解读员 看看")
    lab.settle()
    assert meeting_sources.SEARCHER not in lab.spoken[1][1]


def test_an_outside_work_goes_to_the_trial_area_on_a_click(lab, registry, monkeypatch):
    taken = []
    monkeypatch.setattr(tracking, "take_in_background", lambda pipe, cid, dest=None: taken.append((cid, dest)) or dict(ok=True, pending=True))
    lab.create()
    lab.says = [look(("external_search", dict(query="niche"))), "见 [W1]。"]
    lab.send("say", text="@图表解读员 查查")
    lab.settle()
    post = lambda work: lab.web.post("/api" + lab.url + "/collect", json=dict(csrf=lab.csrf, work=work))  # noqa: E731
    assert not taken  # only the researcher decides
    assert post(1).json()["ok"] and taken[0][1] == "trial"
    assert registry.one("SELECT title FROM track_candidates WHERE id=?", (taken[0][0],))["title"] == "Outside paper"
    assert post(55).status_code == 400 and post("1").status_code == 400
    registry.execute("UPDATE papers SET doi='10.1/outside' WHERE id=?", (lab.pid,))
    assert post(1).json()["paper"] == lab.pid and len(taken) == 1
    assert lab.updates()["turns"][-1]["sources"][0]["paper"] == lab.pid
    # works belong to their meeting
    lab.create()
    assert post(1).status_code == 400


def test_minutes_keep_only_known_citations(lab, monkeypatch):
    lab.create()
    lab.says = [look(("external_search", dict(query="niche"))), "见 [W1]。"]
    lab.send("say", text="@图表解读员 查查")
    lab.settle()
    plain = lab.pipe.llm.chat_text
    monkeypatch.setattr(lab.pipe.llm, "chat_text", lambda system, *a, **k: SimpleNamespace(raw="结论 [W1]，另见 [P888]。", model="a")
                        if "写会议纪要" in system else plain(system, *a, **k))
    lab.send("recap")
    last = lab.settle()[-1]
    assert last["kind"] == "summary" and "[P888]" not in last["text"] and "doi.org/10.1/outside" in last["html"]
    r = lab.web.post("/api" + lab.url + "/turn", json=dict(csrf=lab.csrf, action="summary", text="我改过：[W1]", after=last["id"]))
    assert r.status_code == 200 and lab.updates()["turns"][-1]["sources"][0]["mark"] == "W1"


def test_text_helpers():
    assert meeting_sources.visible('{"look":[{"to') == "" and meeting_sources.visible("```json\n{") == ""
    assert meeting_sources.visible("结论 [P12 p.3] 成立 [P1") == "结论  成立 "
    assert meeting_sources.wanted("普通发言") is None and meeting_sources.wanted('{"look": [oops') == []
    assert meeting_sources.wanted('{"look":[{"tool":"search_library","query":"caf"}]}') == [dict(tool="search_library", args=dict(query="caf"))]
    for text in ("[P12; W3]", "[P12, p. 5]", "[P12 第5页]", "[P12 p.5-6，W3]", "[E5]"):
        assert meeting_sources.MARK.fullmatch(text), text
    for text in ("[p.5]", "[P2Y receptor]", "[P12](/paper/12)", "[12]"):
        assert not meeting_sources.MARK.search(text), text
