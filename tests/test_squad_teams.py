"""The researcher's own squads: a member library, teams built from it with a scope and a lead brief,
runs that keep a snapshot of the team, and single-member chats."""
import time

from papermap.squad import runtime, store, teams

from .test_squad import Script, _with_custom_model, lib, use  # noqa: F401 - fixture
from .test_web import _token

BRIEF = "You check the statistics of ONE paper and cite it as [P#]."


def _wait(registry, rid, until=("done", "error", "stopped")):
    for _ in range(150):
        if store.get_run(registry, rid)["status"] in until:
            return store.get_run(registry, rid)
        time.sleep(0.1)
    raise AssertionError(store.get_run(registry, rid))


def test_member_library_and_team_editor(lib, registry, config):
    web, pipe, pid, qid = lib
    tok = _token(web)
    page = web.get("/squads").text
    assert "成员库" in page and "我的小队" in page and "/squads/team/new?template=review" in page
    assert "检索员" in page  # built-in members are in the library

    bad = web.post("/api/squads/members", json={"csrf": tok, "name": "", "brief": BRIEF, "tools": ["read_card"]}).json()
    assert not bad["ok"] and "名字" in bad["message"]
    bad = web.post("/api/squads/members", json={"csrf": tok, "name": "统计", "brief": BRIEF, "tools": ["rm_rf"]}).json()
    assert not bad["ok"]  # only PaperMap's read and propose tools exist
    r = web.post("/api/squads/members", json={"csrf": tok, "name": "统计审查员", "brief": BRIEF, "max_steps": 99,
                                              "tools": ["read_card", "read_pages", "nope"], "base": "critic"}).json()
    assert r["ok"] and r["key"].startswith("m")
    key = r["key"]
    a = teams.get_agent(registry, key)
    assert a["tools"] == ["read_card", "read_pages"] and a["max_steps"] == 15 and a["base"] == "critic"
    assert "统计审查员" in web.get(f"/squads/member/{key}").text
    builtin = web.get("/squads/member/reader").text
    assert "复制为我的成员" in builtin
    assert not web.post("/api/squads/members", json={"csrf": tok, "key": "reader", "name": "x", "brief": BRIEF,
                                                     "tools": ["read_card"]}).json()["ok"]

    # a team from a template, then edited
    form = web.get("/squads/team/new?template=check").text
    assert "运行环境" in form and "预览" in form
    r = web.post("/api/squads/teams", json={"csrf": tok, "name": "我的核对", "members": ["searcher", key, "writer", "ghost"],
                                            "final_member": "nobody", "scope": f"q:{qid}", "lead_brief": "先检索再审查"}).json()
    assert r["ok"], r
    team = teams.get_team(registry, r["id"])
    assert team["members"] == ["searcher", key, "writer"] and team["final_member"] == "writer"
    assert not web.post("/api/squads/teams", json={"csrf": tok, "name": "x", "members": ["reader"], "scope": "f:nope"}).json()["ok"]
    assert "我的核对" in web.get("/squads").text and "统计审查员" in web.get(f"/squads/team/{team['id']}").text

    # a member in a team cannot be deleted; the team can
    assert not web.post(f"/api/squads/members/{key}/delete", json={"csrf": tok}).json()["ok"]
    assert web.post(f"/api/squads/teams/{team['id']}/delete", json={"csrf": tok}).json()["ok"]
    assert web.post(f"/api/squads/members/{key}/delete", json={"csrf": tok}).json()["ok"]

    from papermap import remote_web

    remote = {remote_web.HEADER: remote_web.SECRET, remote_web.MEMBER_HEADER: remote_web.MEMBER_SECRET}
    assert web.post("/api/squads/members", json={"csrf": tok, "name": "x", "brief": BRIEF, "tools": ["read_card"]},
                    headers=remote).status_code == 403
    assert web.get("/squads", headers=remote).status_code == 200


def test_team_run_uses_snapshot_scope_and_member_models(lib, registry, config):
    web, pipe, pid, qid = lib
    tok = _token(web)
    custom = _with_custom_model(config)
    key = web.post("/api/squads/members", json={"csrf": tok, "name": "统计审查员", "brief": BRIEF,
                                                "tools": ["list_papers", "search_library", "read_card"],
                                                "models": [{"model": custom, "effort": ""}]}).json()["key"]
    tid = web.post("/api/squads/teams", json={"csrf": tok, "name": "统计小队", "members": [key, "writer"],
                                              "final_member": "writer", "scope": f"q:{qid}",
                                              "lead_brief": "Give the statistics to the reviewer first."}).json()["id"]
    seen = {}

    def stats(task, step, user, s):
        if step == 0:
            return {"actions": [{"tool": "list_papers", "args": {}}, {"tool": "list_papers", "args": {"all": True}}]}
        seen["user"] = user
        return {"done": True, "result": {"summary": f"样本量很小 [P{pid}]。"}}

    def writer(task, step, user, s):
        return {"done": True, "result": {"summary": f"统计上需要谨慎 [P{pid}]。"}}

    plan = {"note": "分工", "add_tasks": [
        {"key": "a1", "member": key, "title": "审统计", "instructions": f"P{pid}", "blocked_by": []},
        {"key": "w1", "member": "writer", "title": "写报告", "instructions": "", "blocked_by": ["a1"], "final": True}]}
    script = Script([plan, {"note": "", "add_tasks": [], "finish": True}], {key: stats, "writer": writer})
    systems = []
    create = script.create

    def record(**kw):
        systems.append(kw["messages"][0]["content"])
        return create(**kw)
    script.create = record
    use(pipe, script)
    # the question has no excerpts yet, so the team's scope is empty
    est = web.post(f"/api/squads/teams/{tid}/estimate", json={"csrf": tok}).json()
    assert est["ok"] and any(r["label"].endswith("deepseek-v4.1-flash") for r in est["by_model"])
    assert not web.post(f"/api/squads/teams/{tid}/start", json={"csrf": tok, "goal": ""}).json()["ok"]

    # members' own models: the runtime asks the member's candidates first (it fails here: nothing listens on
    # the custom URL), then falls back to the main model, which is the script
    r = web.post(f"/api/squads/teams/{tid}/start", json={"csrf": tok, "goal": "这篇的统计站得住吗？", "cap_usd": 0}).json()
    assert r["ok"]
    run = _wait(registry, r["id"])
    assert run["status"] == "done", run["message"]
    assert run["template"] == "team" and run["params"]["team"]["name"] == "统计小队"
    assert run["params"]["team"]["scope_ids"] == []
    lead_system = next(x for x in systems if x.startswith("You lead"))
    assert "Give the statistics to the reviewer first." in lead_system
    assert f"- {key} (统计审查员)" in lead_system and "SCOPE:" in lead_system
    # with an empty scope, list_papers finds nothing unless all=true
    assert "No papers." in seen["user"] and f"[P{pid}]" in seen["user"]
    events = store.events(registry, r["id"])
    assert any(e["kind"] == "fallback" and e["who"] == key for e in events)
    assert "统计上需要谨慎" in run["result_md"]

    # editing the team later does not change the stored run
    web.post("/api/squads/teams", json={"csrf": tok, "id": tid, "name": "改名了", "members": ["writer"]})
    assert store.get_run(registry, r["id"])["params"]["team"]["name"] == "统计小队"
    page = web.get(f"/squad/{r['id']}").text
    assert "统计小队" in page and "sq_events" in page


def test_scope_limits_list_and_search(lib, registry):
    web, pipe, pid, qid = lib
    from papermap.squad import tools as T

    ctx = T.Ctx(pipe, 0, scope_ids=[pid])
    assert f"[P{pid}]" in T.list_papers(ctx, {})
    empty = T.Ctx(pipe, 0, scope_ids=[])
    assert T.list_papers(empty, {}) .startswith("No papers")
    assert f"[P{pid}]" in T.list_papers(empty, {"all": True})
    assert "No hits" in T.search_library(empty, {"query": "fibroblast"})
    assert f"[P{pid}]" in T.search_library(empty, {"query": "fibroblast", "all": True})
    assert teams.scope_ids(registry, "") is None
    assert teams.valid_scope(registry, f"q:{qid}") and not teams.valid_scope(registry, "q:999999")
    assert not teams.valid_scope(registry, "x:1")


def test_single_member_chat(lib, registry, config):
    web, pipe, pid, qid = lib
    tok = _token(web)
    answers = iter([f"这篇用了空间转录组 [P{pid}]。这句话没有出处应该被删掉才对的。",
                    f"第二个回答也有出处 [P{pid}]。"])

    def reader(task, step, user, s):
        if task == "t2":
            assert "CONVERSATION SO FAR" in user and "这篇用了空间转录组" in user
        return {"done": True, "result": {"summary": next(answers)}}

    script = Script([], {"reader": reader})
    use(pipe, script)
    pre = web.post("/api/squads/members/reader/chat", json={"csrf": tok, "text": "这篇用了什么方法？"}).json()
    assert pre["ok"] and pre["preview"] and pre["calls"] >= 2
    r = web.post("/api/squads/members/reader/chat", json={"csrf": tok, "text": "这篇用了什么方法？", "confirm": True,
                                                          "cap_usd": 0}).json()
    assert r["ok"]
    rid = r["id"]
    run = _wait(registry, rid)
    assert run["status"] == "done" and run["template"] == "solo"
    assert not any(role == "lead" for role, _ in script.calls)  # no lead in a single-member chat
    state = web.get(f"/api/squads/{rid}/state").json()
    assert "空间转录组" in state["tasks"][0]["reply_html"] and "删掉才对" not in state["tasks"][0]["reply_html"]
    # the next message becomes the member's next task and sees the conversation
    assert web.post(f"/api/squads/{rid}/message", json={"csrf": tok, "text": "那样本量呢？"}).json()["ok"]
    run = _wait(registry, rid)
    for _ in range(50):
        if len(store.tasks(registry, rid)) == 2 and store.get_run(registry, rid)["status"] == "done":
            break
        time.sleep(0.1)
    tasks = store.tasks(registry, rid)
    assert [t["key"] for t in tasks] == ["t1", "t2"] and tasks[1]["result"]["reply"]
    md = (config.knowledge_dir / store.get_run(registry, rid)["result_path"]).read_text(encoding="utf-8")
    assert "那样本量呢？" in md and "第二个回答" in md
    page = web.get(f"/squad/{rid}").text
    assert 'data-solo="1"' in page and "sq_chat" in page
    assert not web.post("/api/squads/members/ghost/chat", json={"csrf": tok, "text": "x", "confirm": True}).json()["ok"]
    # answering one message at a time
    store.add_task(registry, rid, "t9", "reader", "x", "x", [], True)
    try:
        runtime.ask_member(pipe, rid, "又一个")
        raise AssertionError("should refuse while answering")
    except ValueError:
        pass


def test_ask_ai_squad_mode_can_use_my_own_squad(lib, registry, config):
    """The confirm bar of the page drawer and the paper chat lists the researcher's squads; a chosen
    one runs with the page (or paper) as context and its report joins that conversation."""
    web, pipe, pid, qid = lib
    from papermap import chat

    tok = _token(web)
    tid = web.post("/api/squads/teams", json={"csrf": tok, "name": "我的精读队", "members": ["reader", "writer"]}).json()["id"]
    systems_users = []

    def reader(task, step, user, s):
        systems_users.append(user)
        return {"done": True, "result": {"summary": f"读完了 [P{pid}]。"}}

    def writer(task, step, user, s):
        return {"done": True, "result": {"summary": f"报告：方法可靠 [P{pid}]。"}}

    def plan():
        return {"note": "分工", "add_tasks": [
            {"key": "r1", "member": "reader", "title": "读", "instructions": f"P{pid}", "blocked_by": []},
            {"key": "w1", "member": "writer", "title": "写", "instructions": "", "blocked_by": ["r1"], "final": True}]}

    script = Script([plan(), {"note": "", "add_tasks": [], "finish": True},
                     plan(), {"note": "", "add_tasks": [], "finish": True}], {"reader": reader, "writer": writer})
    use(pipe, script)

    # the page drawer: automatic choice first, the squad list comes with it
    body = {"csrf": tok, "key": "/map", "search": "", "title": "知识地图", "page_text": "地图页面文字",
            "text": "比较这些研究的方法"}
    auto = web.post("/api/page-chat/squad", json=body).json()
    assert auto["ok"] and auto["template"] == "review" and auto["team_id"] is None
    assert auto["teams"] == [{"id": tid, "name": "我的精读队", "n": 2}] and auto["auto_label"] == "课题综述"
    mine = web.post("/api/page-chat/squad", json={**body, "team_id": str(tid)}).json()
    assert mine["template"] == "team" and mine["team_id"] == tid and mine["label"] == "我的精读队"
    assert mine["members"] == ["队长", "精读员", "执笔员"] and mine["auto_label"] == "课题综述"
    gone = web.post("/api/page-chat/squad", json={**body, "team_id": "99999"}).json()
    assert gone["template"] == "review" and gone["team_id"] is None  # a deleted squad falls back to the automatic one
    assert not store.runs(registry)
    r = web.post("/api/page-chat/squad", json={**body, "team_id": tid, "confirm": True, "cap_usd": 0}).json()
    run = _wait(registry, r["id"])
    assert run["status"] == "done" and run["template"] == "team" and run["params"]["page_context"] == "地图页面文字"
    lead_user = [u for role, u in script.calls if role == "lead"][0]
    assert "地图页面文字" in lead_user
    msgs = chat.load(chat.page_store(config.data_dir, "/map"))["messages"]
    assert msgs[-1]["role"] == "squad" and "方法可靠" in msgs[-1]["content"]

    # the paper chat: the paper becomes the lead's context
    prev = web.post(f"/api/paper/{pid}/chat/squad", json={"csrf": tok, "text": "这篇站得住吗？", "team_id": tid}).json()
    assert prev["template"] == "team"
    r = web.post(f"/api/paper/{pid}/chat/squad", json={"csrf": tok, "text": "这篇站得住吗？", "team_id": tid,
                                                       "confirm": True, "cap_usd": 0}).json()
    run = _wait(registry, r["id"])
    assert run["status"] == "done" and f"[P{pid}]" in run["params"]["page_context"]
    assert run["params"]["chat_paper"] == pid
    page = web.get("/squads").text
    assert "我的精读队" in page
