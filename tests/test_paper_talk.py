"""Members invited into a paper's own conversation: the record stays with the paper."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from papermap import chat, remote_web
from papermap.paper_talk import own, pages
from papermap.squad import models

from .conftest import OWN_DOI
from .test_reader import client
from .test_web import _token

PLAN = dict(reply="请两位来看。", plan=[dict(id="critic", name="质疑员", why="核对结论", task="核对因果", level="hard"),
                                   dict(id="", name="空间组学专家", why="懂方法", task="核对空间分析", level="medium")])


@pytest.fixture
def desk(config, registry, pdfs, monkeypatch):
    web, pipe, pid = client(config, registry, pdfs)
    monkeypatch.setattr(models, "roster", lambda c, probe=False: [
        dict(key=k, model=k, label=k, provider="custom", billing="token", efforts=["high"]) for k in ("main", "custom|b")])
    monkeypatch.setattr(models, "choices", lambda c: [])
    monkeypatch.setattr(chat, "resolve", lambda c, key, effort="", choices=None: {"model": key, "reasoning_effort": effort})
    d = SimpleNamespace(web=web, pid=registry.paper_by_doi(OWN_DOI)["id"], plans=[], proposals=[], calls=[], says=[], hold=None,
                        writing=threading.Event(), csrf=_token(web), pipe=pipe)

    def respond(system, user, purpose, eff=None, on_text=None, history=None, paper_id=None, **more):
        d.calls.append(SimpleNamespace(system=system, user=user, purpose=purpose, eff=eff, history=history, paper_id=paper_id))
        raw = "普通回答 [p.1]"
        if "请先拟一份名单" in system:
            raw = json.dumps(d.proposals.pop(0) if d.proposals else PLAN, ensure_ascii=False)
        elif "你在陪用户读一篇论文" in system:
            raw = json.dumps(d.plans.pop(0) if d.plans else {}, ensure_ascii=False)
        elif "正在和用户一起读一篇论文" in system:
            if on_text:
                on_text("写到一半")
            d.writing.set()
            if d.hold:
                assert d.hold.wait(10)
                on_text("写完")
            raw = d.says.pop(0) if d.says else system.split("你是", 1)[1].split("，", 1)[0] + "的看法"
        return SimpleNamespace(raw=raw, model=eff["model"] if eff else "m")

    monkeypatch.setattr(pipe.llm, "chat_text", respond)
    url = f"/api/paper/{d.pid}/chat"
    d.do = lambda action, **body: web.post(url + "/group", json=dict(csrf=d.csrf, action=action, **body)).json()
    d.ask = lambda text: web.post(url, json=dict(csrf=d.csrf, text=text)).json()
    d.post = lambda part, **body: web.post(url + part, json=dict(csrf=d.csrf, **body)).json()
    d.get = lambda after=0: web.get(f"{url}/group?after={after}").json()
    d.page = lambda: web.get(url).json()
    d.stored = lambda: chat.load(chat.chat_path(pipe._paper_files(d.pid)[1]))

    def settle():
        for _ in range(300):
            data = d.get()
            if not data["active"]:
                return data
            time.sleep(.02)
        raise AssertionError("never settled")

    d.settle = settle
    d.spoke = lambda: [c.system.split("你是", 1)[1].split("，", 1)[0] for c in d.calls if "正在和用户一起读一篇论文" in c.system]
    return d


def seat(d, text="结论站得住吗？"):
    assert d.do("invite", text=text, model="main")["ok"]
    card = d.settle()["cards"][-1]
    d.plans = [dict(next=[dict(member="critic", ask="核对结论")])]
    assert d.do("card", card=card["id"], op="start")["ok"]
    return d.settle()


def test_members_join_after_a_yes_and_everything_stays_with_the_paper(desk, registry):
    desk.ask("先问一句")
    assert desk.do("invite", text="结论站得住吗？", model="main", effort="high")["ok"]
    got = desk.settle()
    assert got["waiting"] and not got["members"] and not desk.spoke()  # nobody speaks before the yes
    card = got["cards"][-1]
    assert [m["name"] for m in card["roster"]["members"]] == ["质疑员", "空间组学专家"]
    proposal = next(c for c in desk.calls if "请先拟一份名单" in c.system)
    assert "先问一句" in proposal.user and "结论站得住吗" in proposal.user
    assert desk.do("card", card=card["id"], op="model", key="critic", model="custom|b")["ok"]
    desk.plans = [dict(next=[dict(member="critic", ask="核对结论")])]
    desk.says = [f"站得住 [P{desk.pid} p.1]，但 [P999] 不同。"]
    assert desk.do("card", card=card["id"], op="start")["ok"]
    got = desk.settle()
    last = got["messages"][-1]
    assert last["speaker"] == "质疑员" and last["model"] == "custom|b" and last["face"]
    assert 'class="chat-page" data-page="1"' in last["html"] and "出处未查到" in last["html"]  # own pages turn the PDF
    call = next(c for c in desk.calls if "正在和用户一起读一篇论文" in c.system)
    assert call.paper_id == desk.pid and call.purpose == "chat_group" and "论文全文" in call.user and "[p.1]" in call.user
    assert not registry.query("SELECT 1 FROM meetings") and [m["name"] for m in desk.stored()["members"]] == ["质疑员", "空间组学专家"]
    page = desk.page()
    assert page["messages"][-1]["speaker"] == "质疑员" and page["group"]["members"][0]["name"] == "质疑员"


def test_simple_questions_are_answered_by_the_ai_itself(desk):
    seat(desk)
    desk.calls.clear()
    desk.plans = [dict(self="解释一下", next=[])]
    assert desk.do("say", text="UMAP 是什么？")["ok"]
    last = desk.settle()["messages"][-1]
    assert last["role"] == "assistant" and not last.get("speaker") and desk.spoke() == ["AI 主持"]
    desk.plans = [{}]  # no decision at all still gives an answer
    desk.do("say", text="那图 2 呢？")
    assert desk.settle()["messages"][-1]["content"]
    desk.calls.clear()
    desk.do("say", text="@空间组学专家 你说呢")
    desk.settle()
    assert desk.spoke() == ["空间组学专家"] and len(desk.calls) == 1  # named: nobody decides first


def test_without_members_the_conversation_is_the_ordinary_one(desk):
    assert not desk.do("say", text="你们好")["ok"]
    seat(desk)
    for key in [m["key"] for m in desk.get()["members"]]:
        assert desk.do("member", op="remove", key=key)["ok"]
    assert not desk.get()["members"]
    desk.calls.clear()
    assert desk.ask("继续问")["ok"]
    history = desk.calls[-1].history
    assert any("【质疑员】" in h["content"] for h in history) and not any("离开" in h["content"] for h in history)
    assert all(a["role"] != b["role"] for a, b in zip(history, history[1:]))


def test_close_reading_is_a_card_and_ends_with_a_report(desk, config):
    assert desk.do("deep", text="深读这篇论文")["ok"]
    got = desk.get()
    assert not got["active"] and not desk.calls  # the division of work is fixed: no model call before the yes
    card = got["cards"][-1]["roster"]
    assert card["preset"] == "deep" and [m["key"] for m in card["members"]] == ["reader", "critic", "connector", "writer"]
    desk.do("card", card=got["cards"][-1]["id"], op="remove", key="connector")
    assert desk.do("card", card=got["cards"][-1]["id"], op="start")["ok"]
    got = desk.settle()
    assert desk.spoke() == ["精读员", "质疑员", "执笔员"]
    assert "写一份精读报告" in desk.calls[-1].system and "质疑员的看法" in desk.calls[-1].user
    assert got["messages"][-1]["speaker"] == "执笔员"


def test_a_question_in_the_middle_does_not_cost_the_report(desk):
    desk.do("deep", text="深读这篇论文")
    desk.hold = threading.Event()
    desk.do("card", card=desk.get()["cards"][-1]["id"], op="start")
    assert desk.writing.wait(5)
    now = desk.get()["now"]
    assert now["who"] == "精读员" and now["member"] and "写到一半" in now["html"]
    desk.plans = [dict(self="回答")]
    desk.do("say", text="样本量多少？")
    desk.hold.set()
    desk.settle()
    assert desk.spoke() == ["精读员", "AI 主持", "质疑员", "关联员", "执笔员"]


def test_declining_stopping_and_editing(desk):
    desk.do("invite", text="问题", model="main")
    card = desk.settle()["cards"][-1]
    assert desk.do("card", card=card["id"], op="decline")["ok"]
    got = desk.get()
    assert not got["waiting"] and not got["members"] and got["cards"][-1]["roster"]["status"] == "declined"
    seat(desk)
    desk.hold, _ = threading.Event(), desk.writing.clear()
    desk.do("say", text="@质疑员 再看看", turn="turn-123456")
    assert desk.writing.wait(5)
    r = desk.do("stop")
    assert r["back"]["text"] == "@质疑员 再看看"  # nobody had answered: the question goes back to the input
    desk.hold.set()
    time.sleep(.1)
    assert not any("再看看" in m["content"] for m in desk.get()["messages"])


def test_ending_the_discussion_sends_the_members_home(desk):
    seat(desk)
    assert desk.post("/summary")["ok"]
    assert "质疑员: 质疑员的看法" in desk.calls[-1].user and "一起看的成员" not in desk.calls[-1].user
    page = desk.page()
    assert not page["messages"] and not page["group"]["members"]
    old = page["archive"][0]["messages"]
    assert any(m.get("speaker") == "质疑员" and m["face"] for m in old)


def test_turning_it_into_a_meeting(desk, registry):
    seat(desk)
    talk = desk.web.app.state.paper_talk
    rid = -desk.pid
    work = talk.sources.add(rid, dict(title="Outside", year=2024, doi="10.1/x", authors=[{"name": "Kim Lee"}]))
    desk.plans = [dict(next=[dict(member="critic", ask="x")])]
    reading = talk.sources.open
    talk.sources.open = lambda room, history, searcher=False: _seen(reading(room, history, searcher), work)
    desk.says = [f"别处也有 [W{work}]，见 [p.1]。"]
    desk.do("say", text="还有谁做过")
    assert desk.settle()["messages"][-1]["sources"][0]["title"] == "Outside"
    before = len(desk.get()["messages"])
    url = desk.do("meeting")["url"]
    page = desk.web.get(url).text
    assert "别处也有" in page and "https://doi.org/10.1/x" in page and f"/reader/{desk.pid}?page=1" in page and "空间组学专家" in page
    assert "参会名单" not in page and len(desk.get()["messages"]) == before + 1  # the paper keeps its conversation
    assert registry.one("SELECT count(*) AS n FROM meetings")["n"] == 1


def _seen(reading, work):
    reading.see(f"W{work}", "title")
    return reading


def test_phones_read_but_do_not_start_members(desk):
    seat(desk)
    phone = {remote_web.HEADER: remote_web.SECRET, remote_web.MEMBER_HEADER: remote_web.MEMBER_SECRET}
    url = f"/api/paper/{desk.pid}/chat"
    assert desk.web.post(url + "/group", json=dict(csrf=desk.csrf, action="invite"), headers=phone).status_code == 403
    assert desk.web.get(url, headers=phone).json()["messages"][-1]["speaker"] == "质疑员"


def test_page_marks():
    assert own("a [P1 p.2; P3 p.4] b [P1] c", 1) == "a [p.2][P3 p.4] b  c"
    assert pages("见 [p.5-6]", 7) == "见 [P7 p.5]"
