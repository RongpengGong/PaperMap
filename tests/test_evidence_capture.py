"""Evidence from a conversation: verbatim passages behind a cited page, kept on the researcher's click."""

import json
from types import SimpleNamespace

import pytest

from papermap import remote_web
from papermap.llm import LLMNotConfigured

from .conftest import OWN_DOI
from .test_reader import client
from .test_web import _token

SENTENCE = "We profiled tumours with single-cell RNA sequencing and Visium spatial transcriptomics."


@pytest.fixture
def desk(config, registry, pdfs, monkeypatch):
    web, pipe, _ = client(config, registry, pdfs)
    d = SimpleNamespace(web=web, pid=registry.paper_by_doi(OWN_DOI)["id"], answers=[], asked=[], fails=LLMNotConfigured("none"), csrf=_token(web))

    def answer(system, user, validate, purpose, *a, **k):
        d.asked.append((system, user, purpose))
        if not d.answers:
            raise d.fails
        for _ in range(2):
            data = d.answers.pop(0)
            if not validate(data):
                break
        return SimpleNamespace(data=data, model="m")

    monkeypatch.setattr(pipe.llm, "chat_json", answer)
    d.post = lambda what, **body: web.post("/api/evidence/" + what, json=dict(csrf=d.csrf, **body)).json()
    d.find = lambda claim, pages=(1,): d.post("find", items=[dict(paper=d.pid, pages=list(pages), claim=claim)])["items"][0]
    return d


def test_a_cited_page_becomes_evidence(desk, registry):
    desk.answers = [dict(items=[dict(n=1, quotes=[SENTENCE], dimension="methods")])]
    got = desk.find("作者用单细胞和 Visium 分析了肿瘤")
    assert got["quotes"] == [dict(quote=SENTENCE, page=1, saved="")] and got["dimension"] == "methods" and got["by"] == "model"
    assert "[p.1]" in desk.asked[0][1] and desk.asked[0][2] == "evidence_find" and not registry.query("SELECT 1 FROM evidence_entries")
    item = dict(paper=desk.pid, page=1, quote=SENTENCE, stance="supports", dimension="methods")
    r = desk.post("keep", question_title="空间邻近是否意味着相互作用？", items=[item])
    assert r["ok"] and r["added"] == 1
    row = registry.one("SELECT * FROM evidence_entries")
    assert (row["page"], row["quote"], row["stance"], row["source"], row["note"]) == (0, SENTENCE, "supports", "native", "")
    assert json.loads(row["rects_json"]) and desk.web.get(f"/api/reader/{desk.pid}/evidence/{row['id']}").status_code == 200
    again = desk.post("keep", question_id=r["question_id"], items=[item])
    assert again["added"] == 0 and again["already"] == 1
    assert desk.find(f'原文是 "{SENTENCE}"')["quotes"][0]["saved"] == r["question"]  # quoted in the answer: no model call
    assert len(desk.asked) == 1


def test_made_up_quotes_are_never_offered_or_saved(desk, registry):
    fake = dict(items=[dict(n=1, quotes=["Fibroblasts cause every tumour in the human liver."])])
    desk.answers = [fake, fake]
    got = desk.find("成纤维细胞导致肿瘤")
    assert not got["quotes"] and not got["problem"] and not desk.answers  # asked once more, then given up
    bad = desk.post("keep", question_title="Q", items=[dict(paper=desk.pid, page=1, quote=SENTENCE),
                                                       dict(paper=desk.pid, page=1, quote=fake["items"][0]["quotes"][0])])
    assert not bad["ok"] and not registry.query("SELECT 1 FROM evidence_entries") and not registry.query("SELECT 1 FROM evidence_questions")


def test_without_a_model_shared_terms_find_the_sentence(desk):
    got = desk.find("用了 single-cell RNA sequencing 和 Visium")
    assert got["by"] == "words" and SENTENCE in got["quotes"][0]["quote"]
    desk.fails = ConnectionError("offline")
    assert desk.find("用了 single-cell RNA sequencing 和 Visium")["by"] == "words"
    assert "再试" in desk.post("suggest")["message"]


def test_pages_and_input_are_checked(desk):
    assert "没有这一页" in desk.find("x", [99])["problem"]
    assert desk.post("find", items=[dict(paper=10**6, pages=[1], claim="x")])["items"][0]["problem"]
    for items in ([], "x", [dict(paper="1", pages=[1])], [dict(paper=1, pages=["1"])], [dict(paper=1, pages=[1])] * 5):
        assert desk.post("find", items=items)["ok"] is False
    assert not desk.post("keep", question_id=77, items=[dict(paper=desk.pid, page=1, quote=SENTENCE)])["ok"]
    assert desk.web.post("/api/evidence/find", json=dict(items=[])).status_code == 403
    assert all(remote_web.denied("/api/evidence/" + x) for x in ("find", "keep", "suggest"))


def test_questions_are_only_proposed(desk, registry):
    assert not desk.post("suggest")["ok"]
    desk.answers = [dict(questions=[dict(title="邻近是否等于相互作用？", why="问过两次"), dict(title="邻近是否等于相互作用？"), "bad"])]
    r = desk.post("suggest", passage="共定位", papers=[desk.pid])
    assert r["questions"] == [dict(title="邻近是否等于相互作用？", why="问过两次")]
    assert desk.asked[-1][1].startswith("PASSAGE: 共定位") and not registry.query("SELECT 1 FROM evidence_questions")
