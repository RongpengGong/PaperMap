from types import SimpleNamespace

import pytest

from papermap import chat, remote_web
from papermap.mobile_lan import MobileLan
from papermap.squad import models

from .test_reader import client
from .test_web import _token


def test_meeting_uses_shared_roles_orders_turns_and_resumes(
    config, registry, pdfs, monkeypatch
):
    monkeypatch.setattr(
        MobileLan, "status", lambda self: {"web": True, "processing": True}
    )
    web, pipe, _ = client(config, registry, pdfs)
    monkeypatch.setattr(
        models,
        "roster",
        lambda c, probe=False: [
            {
                "key": key,
                "model": key,
                "label": key,
                "provider": "custom",
                "billing": "token",
            }
            for key in ("custom|a", "custom|b")
        ],
    )
    monkeypatch.setattr(models, "choices", lambda c: [])
    monkeypatch.setattr(chat, "resolve", lambda c, key, choices, effort="": {"model": key, "reasoning_effort": effort})
    seen = []

    def talk(system, user, purpose, eff):
        seen.append((system, user, eff["model"]))
        return SimpleNamespace(raw="fixture-turn-" + str(len(seen)), model=eff["model"])

    monkeypatch.setattr(pipe.llm, "chat_text", talk)
    csrf = _token(web)
    row = registry.one("SELECT id FROM papers WHERE status='done'")
    page = web.get("/meetings", params={"paper": row["id"]})
    assert page.status_code == 200 and "文献 Seminar" in page.text
    form = web.get("/meetings", params={"space": "seminar", "paper": row["id"]})
    assert "图表解读员" in form.text
    result = web.post(
        "/api/meetings",
        json={
            "csrf": csrf,
            "title": "fixture conference",
            "space": "seminar",
            "paper": row["id"],
            "members": {"figures": "custom|a", "opposition": "custom|b"},
        },
    )
    url = result.json()["url"]
    api = "/api" + url + "/turn"
    after = 0

    def send(action, **args):
        nonlocal after
        result = web.post(
            api, json={"csrf": csrf, "action": action, "after": after, **args}
        )
        assert result.status_code == 200, result.text
        data = result.json()
        if "turns" in data:
            after = data["turns"][-1]["id"]

    send("host", text="请核查图例")
    send("speak", key="figures")
    send("host", text="还有别的解释吗？")
    send("speak", key="opposition")
    assert "fixture-turn-1" in seen[-1][1] and "还有别的解释吗？" in seen[-1][1]
    assert [entry[2] for entry in seen] == ["custom|a", "custom|b"]
    assert "[p.1]" in seen[0][1]
    assert (
        web.post(
            api, json={"csrf": csrf, "after": 0, "action": "speak", "key": "opposition"}
        ).status_code
        == 409
    )
    send("minutes", key="figures")
    send("close")
    assert "fixture-turn-3" in web.get(url).text
    assert (
        web.post(
            api, json={"csrf": csrf, "after": after, "action": "host", "text": "late"}
        ).status_code
        == 409
    )
    remote = {remote_web.HEADER: remote_web.SECRET}
    assert web.get(url, headers=remote).status_code == 403
    remote[remote_web.MEMBER_HEADER] = remote_web.MEMBER_SECRET
    assert web.get(url, headers=remote).status_code == 200

    assert "fixture conference" in web.get("/meetings?space=seminar").text
    assert "fixture conference" not in web.get("/meetings?space=group").text
    send("summary", text="updated consensus")
    details = web.get(url).text
    assert details.index("updated consensus") < details.index('id="meeting-log"')
    assert "updated consensus" not in details.split('id="meeting-log"')[1]
    assert "fixture-turn-3" not in details
    assert registry.one(
        "SELECT ended FROM meetings WHERE id=?", (int(url.split("/")[-1]),)
    )["ended"]
    group = web.post(
        "/api/meetings",
        json={
            "csrf": csrf,
            "space": "group",
            "title": "follow-up",
            "members": {"figures": "custom|a"},
        },
    ).json()["url"]
    after = 0
    api = "/api" + group + "/turn"
    send("host", text="check the new result")
    send("finish", key="figures")
    finished = web.get(group).text
    assert "会议已结束" in finished and "fixture-turn-4" in finished


def test_legacy_meeting_migrates_to_general(config, registry, pdfs):
    registry.execute(
        "CREATE TABLE meetings(id INTEGER PRIMARY KEY,title TEXT,source TEXT,members TEXT,closed INTEGER,created TEXT)"
    )
    registry.execute(
        "CREATE TABLE meeting_turns(id INTEGER PRIMARY KEY,room INTEGER,speaker TEXT,model TEXT,text TEXT,created TEXT)"
    )
    registry.execute(
        "INSERT INTO meetings VALUES(1,'legacy discussion','','[]',1,'2026-10-01')"
    )
    for index, (who, msg) in enumerate(
        [("主持人", "original speech"), ("会议纪要", "original summary")], 1
    ):
        registry.execute(
            "INSERT INTO meeting_turns VALUES(?,1,?,'',?,'2026-10-01')",
            (index, who, msg),
        )
    web, _, _ = client(config, registry, pdfs)
    assert "legacy discussion" in web.get("/meetings?space=general").text
    detail = web.get("/meetings/1").text
    assert (
        detail.index("original summary")
        < detail.index('id="meeting-log"')
        < detail.index("original speech")
    )


def test_native_meetings_share_old_and_new_records_over_paired_tls(
    config, registry, pdfs, monkeypatch
):
    import ipaddress
    import time
    from papermap import mobile_lan
    from .test_mobile_lan import client as paired_client

    capture = []

    def sharing(*args):
        instance = MobileLan(*args)
        capture.append(instance)
        return instance

    monkeypatch.setattr(mobile_lan, "MobileLan", sharing)
    monkeypatch.setattr(
        mobile_lan,
        "_networks",
        lambda: {"127.0.0.1": ipaddress.ip_network("127.0.0.0/8")},
    )
    registry.execute(
        "CREATE TABLE meetings(id INTEGER PRIMARY KEY,title TEXT,source TEXT,members TEXT,closed INTEGER,created TEXT)"
    )
    registry.execute(
        """INSERT INTO meetings VALUES(7,'old desktop','','[]',1,'2026-11-01')"""
    )
    web, pipe, _ = client(config, registry, pdfs)
    monkeypatch.setattr(
        models,
        "roster",
        lambda c, probe=False: [
            {
                "key": "custom|test",
                "label": "Test",
                "model": "test",
                "provider": "custom",
                "billing": "token",
            }
        ],
    )
    monkeypatch.setattr(models, "choices", lambda c: [])
    monkeypatch.setattr(chat, "resolve", lambda *a, **kw: {"model": "test"})
    generated = []

    def reply(system, prompt, **kw):
        generated.append(prompt)
        return SimpleNamespace(raw="desktop answer", model="test")

    monkeypatch.setattr(pipe.llm, "chat_text", reply)
    service = capture[0]
    csrf = _token(web)
    try:
        with paired_client(
            service.start("127.0.0.1", processing=True, web=True)
        ) as phone:

            def post(op, **body):
                return phone.post(
                    "/v1/meetings",
                    json={
                        "device": "test-phone",
                        "memberUntil": int(time.time() * 1000) + 60000,
                        "op": op,
                        **body,
                    },
                )

            assert post("index", memberUntil=0).status_code == 403
            legacy = post("index").json()["rooms"][0]
            assert post("read", id=legacy["id"]).json()["title"] == "old desktop"
            roster = post("roster").json()
            assert roster["options"][0]["key"] == "custom|test"
            rid = "new-desktop"
            draft = dict(
                id=rid,
                title="Paired meeting",
                space="group",
                source="paper context",
                members={"critic": "custom|test"},
            )
            assert post("create", **draft).json()["owner"] == "desktop"
            assert post("create", **draft).json()["id"] == rid
            human = post(
                "turn", id=rid, action="host", text="phone text", after=0
            ).json()
            action = dict(id=rid, action="speak", key="critic", after=human["cursor"])
            answer = post("turn", **action).json()
            assert answer["turns"][-1]["text"] == "desktop answer"
            assert post("turn", **action).status_code == 409
            assert (
                len(generated) == 1
                and "paper context" in generated[0]
                and "phone text" in generated[0]
            )

            local = dict(
                id="123456-legacy",
                title="Old phone meeting",
                space="general",
                source="",
                created="2026-11-02",
                members=[
                    dict(id="member", name="Member", duty="Review", model="phone")
                ],
                closed=False,
                turns=[
                    dict(
                        uid="legacy-0",
                        who="主持人",
                        model="",
                        text="old turn",
                        kind="speech",
                    )
                ],
            )
            synced = post("push", id=local["id"], room=local).json()
            assert len(post("push", id=local["id"], room=local).json()["turns"]) == 1
            assert (
                post(
                    "push", id=local["id"], room=local, device="wrong-owner"
                ).status_code
                == 409
            )
            dbid = registry.one(
                "SELECT id FROM meetings WHERE sync_id=?", (local["id"],)
            )["id"]
            route = f"/api/meetings/{dbid}/turn"
            assert web.post(
                route,
                json=dict(
                    csrf=csrf, action="speak", key="member", after=synced["cursor"]
                ),
            ).json()["queued"]
            job = post("read", id=local["id"]).json()["jobs"][0]
            local["turns"] = [
                dict(
                    uid=job["id"],
                    who="Member",
                    model="phone",
                    text="phone answer",
                    kind="speech",
                )
            ]
            pulled = post("push", id=local["id"], room=local).json()
            assert post("ack", id=local["id"], job=job["id"]).json()["jobs"] == []
            assert len(generated) == 1
            edited = web.post(
                route,
                json=dict(
                    csrf=csrf,
                    action="summary",
                    text="desktop summary",
                    after=pulled["cursor"],
                ),
            ).json()
            local["turns"] = [
                dict(
                    uid="offline-edit",
                    who="主持人",
                    model="",
                    text="offline summary",
                    kind="summary",
                )
            ]
            local["closed"] = True
            combined = post(
                "push", id=local["id"], room=local, cursor=pulled["cursor"]
            ).json()
            assert [t["text"] for t in combined["turns"]] == [
                "desktop summary",
                "offline summary",
            ]
            assert (
                combined["turns"][0]["seq"] == edited["turns"][-1]["id"]
                and combined["closed"]
            )
            assert "old turn" in web.get(f"/meetings/{dbid}").text
            assert len(post("index").json()["rooms"]) == 3
    finally:
        service.stop()


@pytest.mark.parametrize("preview", [False, True])
def test_auto_chair_accepts_interruption_and_finishes_without_polling(config, registry, pdfs, monkeypatch, preview):
    import json
    import threading
    import time

    web, pipe, _ = client(config, registry, pdfs)
    probes = []
    def roster(config, probe=False):
        probes.append(probe)
        assert probe
        return [dict(key="chatgpt_plan|signed", model="signed", label="signed", provider="chatgpt_plan", billing="plan", efforts=["low","high"])]
    monkeypatch.setattr(models, "roster", roster)
    monkeypatch.setattr(models, "choices", lambda c: [])
    monkeypatch.setattr(chat, "resolve", lambda c, key, choices, effort="": {"model": key, "reasoning_effort": effort})
    speaking, resume = threading.Event(), threading.Event()
    calls = []
    efforts = []

    def respond(system, user, purpose, eff):
        calls.append(user)
        efforts.append(eff["reasoning_effort"])
        if len(calls) == 1:
            raw = json.dumps([dict(id="critic", name="审阅员", task="判断依据"), dict(id="", name="档案员", task="检查出处")])
        elif len(calls) == 2:
            speaking.set()
            assert resume.wait(10)
            raw = "第一位成员的意见"
        else:
            assert "关注缺失数据" in user and "第一位成员的意见" in user
            raw = "汇总" if len(calls) == 4 else "补充证据"
        return SimpleNamespace(raw=raw, model="signed")

    monkeypatch.setattr(pipe.llm, "chat_text", respond)
    csrf = _token(web)
    body = dict(title="自动组会", chair="chatgpt_plan|signed", chair_effort="high", csrf=csrf, members={})
    if preview:
        assert "data-desktop-planner" in web.get("/meetings?space=general").text
        assert not probes
        assert web.get("/api/meetings/models").json()[0]["efforts"] == ["low", "high"]
        assert web.post("/api/meetings/recommend", json={**body, "chair_effort": "invalid"}).status_code == 400
        assert web.post("/api/meetings", json={**body, "chair_effort": "invalid"}).status_code == 400
        assert web.post("/api/meetings/recommend", json={**body, "csrf": ""}).status_code in (400, 403)
        proposed = web.post("/api/meetings/recommend", json=body)
        assert proposed.status_code == 200, proposed.text
        body["plan"] = proposed.json()["plan"]
        assert [m["id"] for m in body["plan"]] == ["critic", ""]
        assert body["plan"][1].items() >= dict(id="", name="档案员", task="检查出处").items()
        assert not registry.one("SELECT 1 FROM meetings")
    url = web.post("/api/meetings", json=body).json()["url"]
    rid = int(url.rsplit("/", 1)[1])
    try:
        assert speaking.wait(10)
        assert web.post("/api"+url+"/turn", json=dict(action="host", text="关注缺失数据", after=0, csrf=csrf)).status_code == 200
    finally:
        resume.set()
    for _ in range(200):
        if registry.one("SELECT closed FROM meetings WHERE id=?", (rid,))["closed"]:
            break
        time.sleep(.05)
    from papermap.meeting_sync import snapshot
    result = snapshot(registry, rid)
    assert result["closed"] and result["turns"][-1]["kind"] == "summary"
    assert result["members"][1]["id"].startswith("guest-")
    assert "检查出处" in result["members"][1]["duty"]
    assert len(calls) == 4
    assert efforts == ["high", "", "", "high"]


def test_desktop_meeting_search_sources_and_large_plan(config, registry, pdfs, monkeypatch):
    import json
    from papermap.web import meeting_materials

    web, pipe, _ = client(config, registry, pdfs)
    selected = registry.one("SELECT id,title FROM papers WHERE status='done'")
    other = registry.create_paper(title="Outside the group")
    grouped = registry.create_collection("Parent")
    sub = registry.create_collection("Nested", grouped)
    registry.add_to_collection(sub, [selected["id"]])
    docs = {"tool": ("concepts", "tool-abc"), "handbook": ("handbooks", "notes-abc")}
    for kind, (folder, slug) in docs.items():
        directory = config.knowledge_dir / folder
        directory.mkdir(exist_ok=True, parents=True)
        (directory / f"{slug}.md").write_text(f"---\nname: Name {kind}\n---\n# Name {kind}\n\nCitable excerpt for {kind}.", encoding="utf-8")
    def items(kind, **params):
        return web.get("/api/meetings/materials", params=dict(kind=kind, **params)).json()["items"]
    assert [r["id"] for r in items("paper", group=grouped)] == [str(selected["id"])]
    assert str(other) in [r["id"] for r in items("paper", group="ungrouped", q="Outside")]
    field = items("field")[0]
    assert items("field", q=field["id"])
    refs = [field, items("tool", q="Name tool")[0], items("handbook", q="notes-abc")[0],
            items("paper", group=sub)[0]]
    monkeypatch.setattr(models, "roster", lambda *a, **kw: [dict(key="main", efforts=["high"])])
    monkeypatch.setattr(models, "choices", lambda c: [])
    monkeypatch.setattr(chat, "resolve", lambda *a, **kw: {})
    contexts = []
    def talk(prompt, context, **kw):
        contexts.append(context)
        if "JSON 数组" in prompt:
            text = json.dumps([dict(id="", name=f"Guest {i}",task=f"Review point {i}") for i in range(9)])
        else:
            text = "Review based on 〔资料3〕."
        return SimpleNamespace(raw=text, model="fixture")
    monkeypatch.setattr(pipe.llm, "chat_text", talk)
    body = dict(title="Cross-source review", csrf=_token(web), chair="main", members={}, materials=refs)
    rec = web.post("/api/meetings/recommend", json=body)
    assert rec.status_code == 200, rec.text
    plan = rec.json()["plan"]
    assert len(plan) == 9 and "Citable excerpt for handbook." in contexts[0]
    url = web.post("/api/meetings", json={**body, "plan":plan}).json()["url"]
    import time
    for _ in range(150):
        row = registry.one("SELECT * FROM meetings WHERE id=?", (int(url.split("/")[-1]),))
        if row["closed"]:
            break
        time.sleep(.02)
    assert row["closed"] and len(json.loads(row["members"])) == 9
    assert len(contexts) == 11 and all("〔资料3〕" in ctx and "Citable excerpt for tool." in ctx for ctx in contexts)
    assert [r["url"] for r in json.loads(row["material_refs"])] == [r["url"] for r in refs]
    assert 'data-source-index="3"' in web.get(url).text
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as err:
        meeting_materials.source_packet(config, registry, pipe, [{"kind":"tool","id":"../bad"}], None)
    assert err.value.status_code == 400
