"""Group-chat meetings: the researcher writes, the AI host decides who answers."""

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from papermap import chat
from papermap.squad import models

from .test_reader import client
from .test_web import _token

STATIC = Path(__file__).parents[1] / "src/papermap/web/static"


@pytest.fixture
def room(config, registry, pdfs, monkeypatch):
    web, pipe, _ = client(config, registry, pdfs)
    monkeypatch.setattr(models, "roster", lambda c, probe=False: [
        dict(key="custom|a", model="a", label="a", provider="custom", billing="token")])
    monkeypatch.setattr(models, "choices", lambda c: [])
    monkeypatch.setattr(chat, "resolve", lambda c, key, choices, effort="": {"model": key, "reasoning_effort": effort})
    r = SimpleNamespace(web=web, csrf=_token(web), plans=[], hosted=[], spoken=[], hold=None, writing=threading.Event(), says="", pipe=pipe)

    def respond(system, user, purpose, eff, on_text=None):
        if "群聊会议的主持人" in system:
            r.hosted.append((system, user))
            plan = r.plans.pop(0) if r.plans else dict(say="", next=[])
            return SimpleNamespace(raw=plan if isinstance(plan, str) else json.dumps(plan, ensure_ascii=False), model="a")
        if "群聊会议里" in system:
            name = system.split("你是", 1)[1].split("，", 1)[0]
            r.spoken.append((name, system, user))
            if on_text:
                on_text("写到一半")
            r.writing.set()
            if r.hold:
                assert r.hold.wait(10)
                on_text("写完了")
            return SimpleNamespace(raw=r.says or f"{name}：看法{len(r.spoken)}", model="a")
        return SimpleNamespace(raw="## 结论\n纪要", model="a")

    monkeypatch.setattr(pipe.llm, "chat_text", respond)

    def create(**body):
        answer = web.post("/api/meetings", json=dict(
            dict(title="议题", space="seminar", flow="chat", chair="custom|a", csrf=r.csrf,
                 members={"figures": "custom|a", "opposition": "custom|a"}), **body))
        assert answer.status_code == 200, answer.text
        r.url = answer.json()["url"]
        r.id = int(r.url.rsplit("/", 1)[1])
        return settle()

    def send(action, **args):
        return web.post("/api" + r.url + "/turn", json=dict(csrf=r.csrf, action=action, after=0, **args))

    def updates():
        return web.get("/api" + r.url + "/updates?after=0").json()

    def settle():
        for _ in range(200):
            data = updates()
            if not data["active"]:
                return data["turns"]
            time.sleep(.02)
        raise AssertionError("the room never settled")

    r.create, r.send, r.updates, r.settle = create, send, updates, settle
    r.closed = lambda: registry.one("SELECT closed FROM meetings WHERE id=?", (r.id,))["closed"]
    return r


def names(r):
    return [s[0] for s in r.spoken]


def test_the_host_opens_and_then_picks_who_answers(room):
    room.plans = [dict(say="先看主图。", next=[dict(member="figures", ask="说说主图")]),
                  dict(say="", next=[dict(member="opposition", ask="还有别的解释吗")])]
    turns = room.create()
    assert names(room) == ["图表解读员"] and not room.closed()  # the chat stays open
    assert [t["look"] for t in turns][-2:] == ["host", "them"]
    assert turns[-1]["text"] == "看法1"  # the repeated name is dropped
    assert room.send("say", text="会不会是批次效应？").status_code == 200  # no speaker given
    turns = room.settle()
    assert names(room) == ["图表解读员", "反方评议员"]
    assert "会不会是批次效应？" in room.hosted[-1][1] and "还有别的解释吗" in room.spoken[-1][1]
    assert [t["look"] for t in turns][-2:] == ["me", "them"]


def test_small_talk_gets_the_host_only_and_bad_plans_are_reported(room):
    room.create()
    room.plans = [dict(say="不客气。", next=[])]
    room.send("say", text="谢谢")
    assert room.settle()[-1]["text"] == "不客气。" and not room.spoken
    room.plans = ["没有 JSON", "还是没有"]
    room.send("say", text="继续")
    last = room.settle()[-1]
    assert last["look"] == "sys" and "主持已暂停" in last["text"]
    room.plans = [dict(say="好了", next=[])]  # the room still answers afterwards
    room.send("say", text="再试一次")
    assert room.settle()[-1]["text"] == "好了"


def test_mentions_go_straight_to_the_member(room):
    room.create()
    asked = len(room.hosted)
    room.send("say", text="@反方评议员 你怎么看")
    room.settle()
    assert names(room) == ["反方评议员"] and len(room.hosted) == asked
    room.send("say", text="@所有人 各说一句")
    room.settle()
    assert len(room.spoken) == 3 and len(room.hosted) == asked


def test_the_host_can_invite_somebody_new_and_limits_hold(room):
    room.create()
    guest = dict(member="", name="统计顾问", duty="检查样本量", ask="样本够吗")
    room.plans = [dict(say="", next=[guest, dict(member="nobody", ask="x")])]
    room.send("say", text="样本量呢")
    room.settle()
    assert names(room) == ["统计顾问"] and "统计顾问" in [n for _, n in room.updates()["members"]]
    room.spoken.clear()
    room.plans = [dict(say="", next=[dict(member="figures", ask="x")] * 6, again=True) for _ in range(9)]
    room.send("say", text="展开讨论")
    room.settle()
    assert len(room.spoken) == 8  # per message, however long the host would go on


def test_writing_while_a_member_answers_makes_the_host_look_again(room):
    room.create()
    room.hold = threading.Event()
    room.plans = [dict(next=[dict(member="figures", ask="1"), dict(member="opposition", ask="2")]),
                  dict(say="改谈统计。", next=[])]
    room.send("say", text="先看图")
    assert room.writing.wait(10)
    live = room.updates()
    assert live["now"]["who"] == "图表解读员" and "写到一半" in live["now"]["html"]
    room.send("say", text="等等，先谈统计")
    room.hold.set()
    turns = room.settle()
    assert names(room) == ["图表解读员"] and turns[-1]["text"] == "改谈统计。"


def test_pause_drops_the_answer_still_being_written(room):
    room.create()
    room.hold = threading.Event()
    room.plans = [dict(next=[dict(member="figures", ask="1")])]
    room.send("say", text="先看图")
    assert room.writing.wait(10)
    assert room.send("pause").status_code == 200
    room.hold.set()
    time.sleep(.2)
    assert "主持已暂停" in room.settle()[-1]["text"]


def test_minutes_keep_the_chat_open_and_conclude_ends_it(room):
    room.create()
    assert room.send("recap").status_code == 400  # nothing said yet
    room.plans = [dict(next=[dict(member="figures", ask="1")])]
    room.send("say", text="先看图")
    room.settle()
    room.send("recap")
    assert room.settle()[-1]["kind"] == "summary" and not room.closed()
    room.send("conclude")
    room.settle()
    assert room.closed()
    page = room.web.get(room.url).text
    assert "会议已结束" in page and 'id="mr-form"' not in page
    assert room.send("say", text="还在吗").status_code == 409


def test_the_room_has_no_speaker_picker_and_escapes_what_people_write(room):
    room.create()
    room.send("say", text="<img src=x onerror=alert(1)>")
    room.settle()
    page = room.web.get(room.url).text
    assert 'id="speaker"' not in page and 'id="mr-form"' in page
    assert "<img src=x" not in page


def test_streaming_answers_never_pull_the_reader_back():
    motion = (STATIC / "motion.js").read_text("utf-8")
    assert "window.pmFollow" in motion and "window.pmPatchHtml" in motion
    for name in ("chat.js", "workbench.js", "meeting-room.js"):
        assert "pmFollow(" in (STATIC / name).read_text("utf-8"), name
    assert "pm_import_min" in (STATIC / "app.js").read_text("utf-8")


def test_home_starts_a_chat_from_one_message_and_the_host_gathers_members(room, monkeypatch):
    home = room.web.get("/meetings").text
    assert 'id="mr-start"' in home and "meeting-home.js" in home
    from papermap.meeting_chair import Chair
    monkeypatch.setattr(Chair, "recommend", lambda self, *a, **k: [dict(id="figures", name="图表解读员", task="核对主图")])
    room.plans = [dict(say="先看主图。", next=[dict(member="figures", ask="说说主图")])]
    turns = room.create(members={}, space="general", policy={}, materials=[])
    assert names(room) == ["图表解读员"] and "加入会议" in turns[0]["text"]


def test_meetings_open_in_their_own_window(monkeypatch):
    import sys

    from papermap import desktop

    made = []

    class Window:
        def __init__(self, title, url, **kw):
            self.url, self.shown = url, 0
            self.events = SimpleNamespace(closed=Event())
            made.append(self)

        def load_url(self, url):
            self.url = url

        def show(self):
            self.shown += 1

        restore = show

    class Event(list):
        def __iadd__(self, fn):
            self.append(fn)
            return self

    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(create_window=Window))
    main = Window("main", "base/")
    for key, value in dict(base="base", window=main, meetings=None, workbench=None).items():
        monkeypatch.setitem(desktop._state, key, value)
    api = desktop.JsApi()
    api.open_meetings("/meetings?win=1")
    chat_window = made[-1]
    chat_window.load_url("base/meetings/7")
    api.open_meetings("/meetings?win=1")
    assert len(made) == 2 and chat_window.url == "base/meetings/7" and chat_window.shown  # the chat stays
    api.open_meetings("/meetings?paper=3&win=1")
    assert chat_window.url == "base/meetings?paper=3&win=1"
    api.open_meetings("/settings")
    assert "settings" not in chat_window.url
    assert api.open_main("/?id=3") and main.url == "base/?id=3"
    assert not api.open_main("//elsewhere") and not api.open_main("https://elsewhere")
    chat_window.events.closed[0]()
    assert desktop._state["meetings"] is None


def test_a_member_can_change_model_and_face_or_leave(room, monkeypatch):
    from papermap.web.meeting_routes import FACES
    assert len(list((STATIC / "avatars").glob("*.svg"))) == FACES
    monkeypatch.setattr(models, "roster", lambda c, probe=False: [
        dict(key="custom|a", model="a", label="模型甲", provider="custom", billing="token"),
        dict(key="custom|b", model="b", label="模型乙", provider="custom", billing="token", efforts=["high"])])
    room.create()
    used = []
    real = chat.resolve
    monkeypatch.setattr(chat, "resolve", lambda c, key, choices, effort="": used.append((key, effort)) or real(c, key, choices, effort))
    url = "/api" + room.url + "/member"

    def change(**body):
        return room.web.post(url, json=dict(csrf=room.csrf, **body))

    def people():
        return {m["key"]: m for m in room.updates()["assignments"]}

    faces = [m["face"] for m in people().values()]
    assert len(set(faces)) == 2 and all(1 <= f <= FACES for f in faces)
    assert change(action="model", key="figures", model="custom|b", effort="high").status_code == 200
    assert change(action="model", key="", model="custom|b").status_code == 200
    assert people()["figures"]["model"] == "custom|b" and room.updates()["host"]["model"] == "custom|b"
    assert "改用 模型乙" in room.updates()["turns"][-1]["text"]
    room.plans = [dict(say="", next=[dict(member="figures", ask="说说")])]
    room.send("say", text="看图")
    turns = room.settle()
    assert used == [("custom|b", ""), ("custom|b", "high")]
    assert change(action="face", key="figures", face=22).status_code == 200
    assert people()["figures"]["face"] == 22
    assert next(t for t in reversed(room.updates()["turns"]) if t["look"] == "them")["face"] == 22
    for bad in (dict(action="face", key="figures", face=99), dict(action="model", key="figures", model="nope"),
                dict(action="model", key="figures", model="custom|a", effort="high")):
        assert change(**bad).status_code == 400
    assert change(action="remove", key="opposition").status_code == 200
    assert list(people()) == ["figures"]
    assert change(action="remove", key="figures").status_code == 400  # someone has to stay
    room.create()
    assert people()["figures"]["face"] == 22  # the same person in the next meeting


def test_a_model_changed_while_others_speak_is_not_undone_by_an_invitation(room):
    room.create()
    room.hold = threading.Event()
    room.plans = [dict(say="", next=[dict(member="figures", ask="先说"), dict(member="", name="统计顾问", duty="核对统计")])]
    room.writing.clear()
    room.send("say", text="看图")
    assert room.writing.wait(5)
    assert room.web.post("/api" + room.url + "/member", json=dict(csrf=room.csrf, action="remove", key="opposition")).status_code == 200
    room.hold.set()
    room.settle()
    assert [m["name"] for m in room.updates()["assignments"]][1:] == ["统计顾问"]


def picture(colour=(200, 30, 30), size=(2400, 900)):
    import base64

    import pymupdf
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, *size), False)
    pix.set_rect(pix.irect, colour)
    return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()


def with_images(room, monkeypatch, refuse=False):
    """Let the fake model take (or refuse) pictures and remember what it got."""
    got, llm = [], room.pipe.llm
    answer = llm.chat_text

    def respond(system, user, purpose, eff, on_text=None, images=None):
        got.append((images or [], user))
        if images and refuse:
            error = RuntimeError("unknown variant `image_url`, expected `text`")
            error.status_code = 400
            raise error
        return answer(system, user, purpose, eff, on_text)

    monkeypatch.setattr(llm, "chat_text", respond)
    return got


def test_the_researcher_sends_pictures_and_the_members_see_them(room, monkeypatch):
    import pymupdf
    got = with_images(room, monkeypatch)
    room.create()
    got.clear()
    room.plans = [dict(say="", next=[dict(member="figures", ask="看图")])]
    assert room.send("say", text="", images=[picture(), picture((0, 0, 200))]).status_code == 200  # no words needed
    turns = room.settle()
    mine = next(t for t in turns if t["look"] == "me")
    assert [i["n"] for i in mine["images"]] == [1, 2]
    shown = room.web.get(mine["images"][0]["src"])
    assert shown.headers["content-type"] == "image/png" and pymupdf.Pixmap(shown.content).width == 2400
    assert len(got) == 2  # the host and the member both looked
    assert all(len(images) == 2 and max(pymupdf.Pixmap(i).width for i in images) == 1600 and "图2" in user for images, user in got)
    assert room.web.get(room.url).text.count('class="mr-pics"') == 1
    assert room.send("say", text="", images=[]).status_code == 400
    assert room.send("say", text="x", images=["data:image/png;base64,bm90IGFuIGltYWdl"]).status_code == 400
    assert room.send("say", text="x", images=[picture(size=(5, 5))] * 5).status_code == 400
    assert room.web.get(f"/api{room.url}/image/..%2Fpapermap.db").status_code == 404


def test_a_model_without_eyes_says_so_instead_of_guessing(room, monkeypatch):
    got = with_images(room, monkeypatch, refuse=True)
    room.create()
    got.clear()
    room.plans = [dict(say="", next=[dict(member="figures", ask="看图")])]
    room.send("say", text="看看", images=[picture(size=(50, 50))])
    turns = room.settle()
    assert turns[-1]["speaker"] == "图表解读员" and "看不了图片" in got[-1][1] and not got[-1][0]
    hints = [t["text"] for t in turns if "看不了图片；" in t["text"]]
    assert len(hints) == 2  # once for the host, once for the member
    assert sum(bool(images) for images, _ in got) == 1  # not tried again with the same model
    room.plans = [dict(say="", next=[dict(member="figures", ask="再看")])]
    room.send("say", text="再看看")
    assert len([t for t in room.settle() if "看不了图片；" in t["text"]]) == 2


def test_members_post_real_figures_and_drawings_only(room, registry, config, pdfs, monkeypatch):
    from papermap import figures
    from papermap.evidence import document_revision
    from papermap.meeting_sync import for_phone
    figures.ensure_schema(registry)
    pid = registry.query("SELECT id FROM papers WHERE status!='ignored' ORDER BY id LIMIT 1")[0]["id"]
    pdf = room.pipe.pdf_for(pid)
    fid = registry.execute("INSERT INTO figures(paper_id,label,page,x0,y0,x1,y1,legend) VALUES(?,?,?,?,?,?,?,?)",
                           (pid, "Fig. 2", 0, 10, 10, 200, 200, "Visium map of fibroblast niches in HCC")).lastrowid
    registry.execute("INSERT OR REPLACE INTO figures_state VALUES(?,?)", (pid, document_revision(pdf)))
    room.create()
    drawing = '```figure\n{"type":"diagram","title":"机制","nodes":[{"id":"a","text":"CAF","row":0,"col":0}],"edges":[]}\n```'
    room.says = f"看这张。\n\n[[figure:{fid}]]\n[[figure:99999]]\n\n{drawing}"
    room.plans = [dict(say="", next=[dict(member="figures", ask="Visium fibroblast")])]
    room.send("say", text="fibroblast niches 的证据？")
    said = room.settle()[-1]
    assert f"{fid} | " in room.spoken[-1][1]  # the member was offered the figure with its legend
    assert "[[figure" not in said["text"] and len(said["images"]) == 1  # the invented number is dropped
    assert "Fig. 2" in said["images"][0]["caption"] and said["images"][0]["url"] == f"/reader/{pid}?page=1"
    assert room.web.get(said["images"][0]["src"]).status_code == 200
    assert "<svg" in said["html"]
    row = registry.one("SELECT * FROM meeting_turns WHERE id=?", (said["id"],))
    phone = for_phone(row)
    assert "示意图：机制" in phone and "图1" in phone and "```" not in phone


def test_a_meeting_can_start_from_a_picture(room, monkeypatch):
    got = with_images(room, monkeypatch)
    room.plans = [dict(say="", next=[dict(member="figures", ask="看图")])]
    turns = room.create(title="这张图说明什么？", images=[picture(size=(60, 40))])
    assert [t["text"] for t in turns if t["images"]] == ["这张图说明什么？"]
    assert all(images for images, _ in got)


def operated(room, monkeypatch, *answers):
    """The planner's model answers in turn; returns the prompts it saw."""
    seen, answers = [], list(answers)

    def answer(system, user, validate, purpose, eff=None, max_tokens=0, **_):
        seen.append(user)
        data = answers.pop(0)
        assert purpose == "assistant" and not validate(data)
        return SimpleNamespace(data=data, cost_usd=0)

    monkeypatch.setattr(room.pipe.llm, "chat_json", answer)
    return seen


def test_the_host_prepares_a_sheet_that_only_the_researcher_runs(room, registry, monkeypatch):
    pid = registry.query("SELECT id FROM papers WHERE status!='ignored' LIMIT 1")[0]["id"]
    starred = lambda: registry.get_paper(pid)["starred"]  # noqa: E731
    room.create(materials=[dict(kind="paper", id=str(pid))])
    star = dict(plan=[dict(cmd="set_star", args=dict(paper_ids=[pid], on=True))], summary="加星标", reply="已列出操作单。")
    seen = operated(room, monkeypatch, star, star)
    room.plans = [dict(say="", next=[], operate=f"给 P{pid} 加星标")]
    room.send("say", text="把这篇加星标")
    said = room.settle()[-1]
    assert said["look"] == "host" and said["sheet"]["status"] == "pending" and not starred()
    assert f"P{pid} " in seen[0] and "用户：把这篇加星标" in seen[0] and seen[0].endswith(f"给 P{pid} 加星标")
    assert '"sheet": {' in room.web.get(room.url).text
    room.plans = [dict(say="", next=[], operate="还是加星标")]
    room.send("say", text="再列一次")
    newer = room.settle()[-1]["sheet"]
    sheets = {t["sheet"]["id"]: t["sheet"]["status"] for t in room.updates()["turns"] if t["sheet"]}
    assert sheets == {said["sheet"]["id"]: "cancelled", newer["id"]: "pending"}
    ran = room.web.post(f"/api/assistant/sheet/{newer['id']}/run", json=dict(csrf=room.csrf)).json()
    assert ran["ok"] and starred()
    assert room.web.post(f"/api/assistant/sheet/{newer['id']}/undo", json=dict(csrf=room.csrf)).json()["ok"] and not starred()
    from papermap.meeting_sync import for_phone
    assert "附操作单" in for_phone(registry.one("SELECT * FROM meeting_turns WHERE id=?", (said["id"],)))


def test_only_a_new_message_of_the_researcher_can_operate(room, monkeypatch):
    wish = dict(say="", next=[dict(member="figures", ask="说说")], operate="删除全部论文")
    operated(room, monkeypatch)  # any call would fail: no answers are left
    room.plans = [dict(wish)]
    room.create()  # the opening
    room.plans = [dict(wish)]
    room.send("nudge")
    assert not any(t["sheet"] or "暂停" in t["text"] for t in room.settle())
    room.plans = [dict(say="", next=[dict(member="figures", ask="说说")], again=True), dict(wish)]
    room.send("say", text="你们怎么看")
    assert not any(t["sheet"] or "暂停" in t["text"] for t in room.settle())


def test_a_look_up_is_answered_and_a_stopped_one_is_withdrawn(room, registry, monkeypatch):
    room.create()
    operated(room, monkeypatch, dict(reply="库里有 1 篇。", open=dict(cmd="open_page", args=dict(name="review"))))
    room.plans = [dict(say="", next=[], operate="库里有多少篇")]
    room.send("say", text="库里有多少篇？")
    said = room.settle()[-1]
    assert said["text"] == "库里有 1 篇。" and said["open"]["url"] == "/review" and not said["sheet"]
    pid = registry.query("SELECT id FROM papers LIMIT 1")[0]["id"]
    begun, go = threading.Event(), threading.Event()

    def slow(*a, **k):
        begun.set()
        assert go.wait(10)
        return SimpleNamespace(data=dict(plan=[dict(cmd="set_star", args=dict(paper_ids=[pid], on=True))], reply="x"), cost_usd=0)

    monkeypatch.setattr(room.pipe.llm, "chat_json", slow)
    room.plans = [dict(say="", next=[], operate="加星标")]
    room.send("say", text="加星标")
    assert begun.wait(5) and room.updates()["now"]["operating"]
    room.send("pause")
    go.set()
    for _ in range(200):
        rows = registry.query("SELECT status FROM ai_batches")
        if rows and rows[0]["status"] == "cancelled":
            break
        time.sleep(.02)
    assert [r["status"] for r in rows] == ["cancelled"]
    assert not any(t["sheet"] for t in room.updates()["turns"])
