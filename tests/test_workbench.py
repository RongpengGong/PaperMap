"""工作台: snapshots and undo, the ACP session runner with a fake agent, permission policy, web routes (§20)."""
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from papermap import remote_web
from papermap.web.app import create_app
from papermap.workbench import engines, snapshot, store
from papermap.workbench.runner import Workbench, inside, request_paths

from .test_pipeline import make_pipeline
from .test_web import _token

FAKE = Path(__file__).parent / "fixtures" / "fake_acp_agent.py"


@pytest.fixture
def folders(tmp_path):
    a, b = tmp_path / "manuscript", tmp_path / "rawdata"
    a.mkdir()
    b.mkdir()
    (a / "draft.md").write_text("first draft\n", "utf-8")
    (a / "notes.txt").write_text("keep\n", "utf-8")
    (b / "table.csv").write_text("x,y\n1,2\n", "utf-8")
    return [str(a), str(b)]


@pytest.fixture
def bench(config, registry):
    config.raw["workbench"] = {"custom_command": f"{sys.executable} {FAKE}"}
    config.save()
    wb = Workbench(config, registry)
    yield wb
    wb.shutdown()


def wait_idle(wb, sid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if not wb.status(sid)["running"]:
            return
        time.sleep(0.05)
    raise AssertionError("turn did not finish")


def texts(registry, sid, kind="agent"):
    return [e["data"]["text"] for e in store.events(registry, sid) if e["kind"] == kind]


def test_snapshot_finds_changes_and_restores(tmp_path, folders):
    snap = tmp_path / "snap"
    m = snapshot.take(folders, snap)
    assert m["files"] == 3
    a = Path(folders[0])
    (a / "draft.md").write_text("second draft\n", "utf-8")
    (a / "new.md").write_text("added\n", "utf-8")
    (a / "notes.txt").unlink()
    got = {(c["rel"], c["change"]) for c in snapshot.changes(snap)}
    assert got == {("draft.md", "modified"), ("new.md", "added"), ("notes.txt", "deleted")}
    snapshot.restore(snap, [(0, "draft.md")])
    assert (a / "draft.md").read_text("utf-8") == "first draft\n"
    snapshot.restore(snap)
    assert (a / "notes.txt").read_text("utf-8") == "keep\n" and not (a / "new.md").exists()
    assert (snap / "undone" / "0" / "new.md").read_text("utf-8") == "added\n"  # not lost
    assert snapshot.changes(snap) == []


def test_snapshot_refuses_huge_folders(tmp_path, monkeypatch):
    big = tmp_path / "big"
    big.mkdir()
    for i in range(5):
        (big / f"{i}.txt").write_text("x")
    monkeypatch.setattr(snapshot, "MAX_FILES", 3)
    with pytest.raises(snapshot.TooLarge):
        snapshot.take([str(big)], tmp_path / "snap")


def test_projects_need_existing_folders(registry, folders, tmp_path):
    store.ensure_schema(registry)
    with pytest.raises(ValueError):
        store.create_project(registry, "x", [str(tmp_path / "missing")])
    with pytest.raises(ValueError):
        store.create_project(registry, "x", [])
    pid = store.create_project(registry, "", folders + [folders[0]])
    p = store.project(registry, pid)
    assert p["name"] == "manuscript" and p["folders"] == folders and p["auto_approve"]


def test_permission_paths_and_policy(folders):
    params = {"toolCall": {"locations": [{"path": folders[1] + "/out.csv"}],
                           "rawInput": {"file_path": folders[0] + "/a.md", "command": "rm -rf /"}}}
    assert request_paths(params) == sorted([str(Path(folders[1] + "/out.csv")), str(Path(folders[0] + "/a.md"))])
    assert inside(request_paths(params), folders)
    assert not inside(["/etc/hosts"], folders)
    assert not inside([folders[0] + "/../escape.txt"], folders)


def test_turn_writes_files_records_steps_and_undoes(config, registry, bench, folders):
    pid = store.create_project(registry, "paper", folders, engine="custom")
    sid = store.create_session(registry, pid, "custom")
    options = bench.connect(sid)
    assert options["agent"] == "fake-agent" and options["config"][0]["currentValue"] == "small"
    assert bench.set_option(sid, "model", "big")["choices"] == {"model": "big"}

    tid = bench.send(sid, "WRITE result.md hello")
    wait_idle(bench, sid)
    first = texts(registry, sid)[0]
    assert "PaperMap's workbench" in first  # the working rules go with the first request only
    t = store.turn(registry, tid)
    assert t["status"] == "done" and [(c["rel"], c["change"]) for c in t["changes"]] == [("result.md", "added")]
    tool = next(e for e in store.events(registry, sid) if e["kind"] == "tool")
    assert tool["data"]["status"] == "completed" and tool["data"]["output"] == "written"
    assert store.session(registry, sid)["title"] == "WRITE result.md hello"

    tid2 = bench.send(sid, "WRITE draft.md changed")
    wait_idle(bench, sid)
    assert any(x.startswith("ECHO:WRITE draft.md") for x in texts(registry, sid))  # no preamble the second time
    assert (Path(folders[0]) / "draft.md").read_text() == "changed"
    bench.undo(tid2, [(0, "draft.md")])
    assert (Path(folders[0]) / "draft.md").read_text() == "first draft\n"
    bench.undo(tid)  # back to before the first request
    assert not (Path(folders[0]) / "result.md").exists()
    with pytest.raises(ValueError):
        bench.send(sid, "   ")

    # A restarted agent hears a recap of the conversation.
    bench.close(sid)
    bench.send(sid, "WRITE again.md x")
    wait_idle(bench, sid)
    assert any("Earlier in this conversation" in e["data"].get("text", "") or "ECHO:You are working" in
               e["data"].get("text", "") for e in store.events(registry, sid) if e["kind"] == "agent")
    assert store.session(registry, sid)["options"]["choices"] == {"model": "big"}  # re-applied


def test_permissions_inside_are_automatic_outside_ask_the_user(config, registry, bench, folders, tmp_path):
    pid = store.create_project(registry, "p", folders, engine="custom")
    sid = store.create_session(registry, pid, "custom")
    target = Path(folders[1]) / "second-folder.txt"
    bench.send(sid, f"ASK {target}")
    wait_idle(bench, sid)
    perm = next(e for e in store.events(registry, sid) if e["kind"] == "permission")
    assert perm["data"]["auto"] and target.read_text() == "asked"

    outside = tmp_path / "outside.txt"
    bench.send(sid, f"ASK {outside}")
    end = time.time() + 10
    while not bench.status(sid)["pending"] and time.time() < end:
        time.sleep(0.05)
    eid = bench.status(sid)["pending"][0]
    assert bench.answer(sid, eid, "no")
    wait_idle(bench, sid)
    assert not outside.exists() and texts(registry, sid)[-1] == "refused"
    perm = store.events(registry, sid)
    assert any(e["kind"] == "permission" and e["data"].get("decision") == "no" for e in perm)

    store.update_project(registry, pid, auto_approve=False)  # now even inside asks
    bench.send(sid, f"ASK {Path(folders[0]) / 'x.txt'}")
    while not bench.status(sid)["pending"]:
        time.sleep(0.05)
    bench.answer(sid, bench.status(sid)["pending"][0], "yes")
    wait_idle(bench, sid)
    assert (Path(folders[0]) / "x.txt").exists()


def test_stop_cancels_the_turn(config, registry, bench, folders):
    pid = store.create_project(registry, "p", folders, engine="custom")
    sid = store.create_session(registry, pid, "custom")
    tid = bench.send(sid, "SLOW")
    time.sleep(0.3)
    with pytest.raises(ValueError):
        bench.send(sid, "again")  # one request at a time
    bench.stop(sid)
    wait_idle(bench, sid)
    assert store.turn(registry, tid)["status"] == "cancelled"


def test_agent_can_query_the_library(config, registry, bench, folders):
    registry.create_paper(title="A paper", status="done", card_json={})
    pid = store.create_project(registry, "p", folders, engine="custom")
    sid = store.create_session(registry, pid, "custom")
    bench.send(sid, "QUERY")
    try:
        wait_idle(bench, sid, timeout=60)
    except AssertionError:
        raise AssertionError("turn did not finish: %r" % [dict(e) for e in store.events(registry, sid)][-6:])
    assert texts(registry, sid)[-1].endswith("papers=1")


def test_missing_engine_is_reported(config, registry, folders):
    config.raw["workbench"] = {"custom_command": ""}
    wb = Workbench(config, registry)
    pid = store.create_project(registry, "p", folders, engine="custom")
    sid = store.create_session(registry, pid, "custom")
    wb.send(sid, "hello")
    wait_idle(wb, sid)
    assert any(e["kind"] == "error" for e in store.events(registry, sid))
    wb.shutdown()


def test_engine_environment(config):
    env = engines.environment(config, "dsh")
    shim = engines.shim_dir(config)
    shim_name = "papermap.cmd" if os.name == "nt" else "papermap"
    assert env["PATH"].split(os.pathsep)[0] == str(shim) and (shim / shim_name).exists()
    config.raw["llm"] = {"provider": "deepseek", "api_key": "sk-test"}
    assert engines.environment(config, "dsh")["DEEPSEEK_API_KEY"] in ("sk-test", __import__("os").environ.get("DEEPSEEK_API_KEY"))
    assert "DEEPSEEK_API_KEY" not in engines.environment(config, "agy") or __import__("os").environ.get("DEEPSEEK_API_KEY")


def test_web_routes_and_phone_is_kept_out(config, registry, folders):
    config.raw["workbench"] = {"custom_command": f"{sys.executable} {FAKE}"}
    pipe, _ = make_pipeline(config, registry)
    app = create_app(config, registry, pipe)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        assert "wb_project" in c.get("/workbench").text
        tok = _token(c)
        assert not c.post("/api/workbench/projects", json={"csrf": tok, "folders": ["/no/such/dir"]}).json()["ok"]
        pid = c.post("/api/workbench/projects", json={"csrf": tok, "folders": folders, "engine": "custom"}).json()["id"]
        files = c.get(f"/api/workbench/projects/{pid}/files?folder=0").json()["items"]
        assert {f["name"] for f in files} == {"draft.md", "notes.txt"}
        assert c.get(f"/api/workbench/projects/{pid}/files?folder=0&dir=..").status_code == 404
        sid = c.post(f"/api/workbench/projects/{pid}/sessions", json={"csrf": tok}).json()["id"]
        assert c.post(f"/api/workbench/sessions/{sid}/connect", json={"csrf": tok}).json()["ok"]
        assert c.post(f"/api/workbench/sessions/{sid}/send", json={"csrf": tok, "text": "WRITE draft.md v2"}).json()["ok"]
        bench = app.state.workbench
        wait_idle(bench, sid)
        data = c.get(f"/api/workbench/sessions/{sid}").json()
        tid = data["turns"][0]["id"]
        diff = c.get(f"/api/workbench/turns/{tid}/diff?folder=0&rel=draft.md").json()
        assert diff["kind"] == "text" and "-first draft" in diff["diff"] and "+v2" in diff["diff"]
        assert c.get(f"/api/workbench/sessions/{sid}?after={data['rev']}").json()["events"] == []
        assert c.post(f"/api/workbench/turns/{tid}/undo", json={"csrf": tok}).json()["restored"] == 1
        assert c.post("/api/workbench/projects", json={"folders": folders}).status_code in (400, 403)  # no csrf
        assert c.post(f"/api/workbench/projects/{pid}/delete", json={"csrf": tok}).json()["ok"]
        assert Path(folders[0], "draft.md").exists()  # deleting a project never touches the folders
    for path in ("/workbench", "/api/workbench/projects", "/api/workbench/sessions/1/send"):
        assert remote_web.denied(path)


DSH_MODELS = [{"id": "model", "type": "select", "currentValue": '["deepseek-official","deepseek-v4-flash"]', "options": [
    {"group": "deepseek-official", "name": "DeepSeek", "options": [{"value": '["deepseek-official","deepseek-v4-flash"]', "name": "flash"}]},
    {"group": "deepseek-account", "name": "DeepSeek Account", "options": [{"value": '["deepseek-account","deepseek-flash"]', "name": "Flash"}]}]}]


def test_engine_defaults_avoid_the_keyless_official_route():
    assert engines.defaults("dsh", DSH_MODELS, {}) == {"model": '["deepseek-account","deepseek-flash"]'}
    assert engines.defaults("dsh", DSH_MODELS, {"DEEPSEEK_API_KEY": "sk"}) == {}
    assert engines.defaults("agy", DSH_MODELS, {}) == {}


def test_project_model_choice_is_listed_saved_and_applied(config, registry, bench, folders):
    listed = bench.engine_options("custom", folders[0])
    assert [o["id"] for o in listed["config"]] == ["model"] and listed["defaults"] == {}
    assert bench.engine_options("custom") is listed  # cached
    pid = store.create_project(registry, "p", folders, engine="custom", choices={"model": "big", "": "x"})
    assert store.project(registry, pid)["choices"] == {"model": "big"}
    sid = store.create_session(registry, pid, "custom")
    assert bench.connect(sid)["config"][0]["currentValue"] == "big"
    store.update_project(registry, pid, choices={"model": "small"})
    sid2 = store.create_session(registry, pid, "custom")
    assert bench.connect(sid2)["config"][0]["currentValue"] == "small"
    bench.set_option(sid2, "model", "big")  # this conversation's own pick wins after a restart
    bench.close(sid2)
    assert bench.connect(sid2)["config"][0]["currentValue"] == "big"
