"""The AI that operates PaperMap (CLAUDE.md §21): commands, operation sheets, undo, the planner, rules."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from papermap import evidence
from papermap.assistant import batches, planner
from papermap.assistant.core import COMMANDS, CmdError, Ctx, catalog
from papermap.llm import LLMClient

from .conftest import OWN_DOI
from .test_reader import client
from .test_web import _token

SENTENCE = "We profiled tumours with single-cell RNA sequencing and Visium spatial transcriptomics."


class Fake:
    """Replies in order; every prompt is kept."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def create(self, **kw):
        self.prompts.append(kw["messages"][-1]["content"])
        out = self.replies.pop(0) if self.replies else {"reply": "ok"}
        usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=200, prompt_cache_hit_tokens=0)
        msg = SimpleNamespace(content=json.dumps(out, ensure_ascii=False))
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=usage, model=kw["model"])


def use(pipe, fake):
    pipe.llm = LLMClient(pipe.config, pipe.registry, client=SimpleNamespace(chat=SimpleNamespace(completions=fake)))


@pytest.fixture
def lib(config, registry, pdfs, monkeypatch):
    from papermap import chat

    monkeypatch.setattr(chat, "_subscription_ready", lambda config, pid: False)
    web, pipe, _ = client(config, registry, pdfs)
    pid = registry.paper_by_doi(OWN_DOI)["id"]
    qid = evidence.create_question(registry, "成纤维细胞小生境是否促进肿瘤进展？")
    pipe.reindex(pid)
    return web, pipe, pid, qid


def ctx_of(pipe, **page):
    return Ctx(pipe, lambda s, **kw: s, page=page)


def test_every_command_is_documented_and_read_commands_run(lib):
    web, pipe, pid, qid = lib
    assert len(COMMANDS) >= 95
    for c in COMMANDS.values():
        assert c.doc and c.level in ("read", "open", "change", "costly", "propose")
        assert (c.run is not None) == (c.level in ("read", "open"))
        if c.level not in ("read", "open"):
            assert c.preview is not None
    assert "set_star" in catalog(False) and "set_star" not in catalog(True)
    ctx = ctx_of(pipe, paper_id=pid)
    args = {"list_papers": {"area": "all"}, "paper_info": {"paper_id": pid}, "search_library": {"query": "fibroblast"},
            "read_card": {"paper_id": pid}, "read_pages": {"paper_id": pid, "pages": "1"},
            "find_in_paper": {"paper_id": pid, "query": "Visium"}, "question_evidence": {"question_id": qid},
            "compare_papers": {"paper_ids": [pid]}, "check_ids": {"text": f"{OWN_DOI}\n10.9999/nothing"},
            "guide": {"query": "试读区"}, "reading_position": {"paper_id": pid}, "search_jots": {"query": "x"},
            "citations": {"paper_id": pid}, "find_excerpts": {"query": "x"}, "list_labels": {"kind": "groups"}}
    for name, c in COMMANDS.items():
        if c.level != "read":
            continue
        try:
            out = c.run(ctx, dict(args.get(name, {})))
        except CmdError:
            continue  # a clear refusal (e.g. nothing to show) is fine; crashes are not
        assert isinstance(out, (str, dict, list)), name
    for name in ("open_paper", "open_reader", "open_page", "export_refs"):
        a = {"open_page": {"name": "review"}}.get(name, {"paper_id": pid, "paper_ids": [pid]})
        out = COMMANDS[name].run(ctx, a)
        assert out["url"].startswith("/"), name


def test_sheet_runs_and_undoes_star_group_and_metadata(lib):
    web, pipe, pid, qid = lib
    reg = pipe.registry
    ctx = ctx_of(pipe)
    sheet, problems = batches.make(ctx, "star it, group it, fix the title", [
        {"cmd": "set_star", "args": {"paper_ids": [pid], "on": True}},
        {"cmd": "group_papers", "args": {"paper_ids": [pid], "collection": "AI 新分组", "on": True}},
        {"cmd": "edit_meta", "args": {"paper_id": pid, "title": "A corrected title"}},
    ])
    assert not problems, problems
    assert sheet["status"] == "pending" and len(sheet["steps"]) == 3
    assert reg.get_paper(pid)["starred"] in (0, None)            # nothing changes before 执行
    done = batches.run(ctx, sheet["id"])
    assert done["status"] == "done", done["results"]
    p = reg.get_paper(pid)
    assert p["starred"] and p["title"] == "A corrected title" and "title" in json.loads(p["locked_fields"] or "[]")
    assert reg.one("SELECT 1 FROM collections WHERE name='AI 新分组'")
    with pytest.raises(CmdError):
        batches.run(ctx, sheet["id"])                             # a sheet runs once
    undone = batches.undo(ctx, sheet["id"])
    assert undone["status"] == "undone" and not undone["not_undone"]
    p = reg.get_paper(pid)
    assert not p["starred"] and p["title"] != "A corrected title"
    assert "title" not in json.loads(p["locked_fields"] or "[]")
    assert not reg.one("SELECT 1 FROM collections WHERE name='AI 新分组'")  # the empty group it made is gone


def test_bad_steps_are_refused_with_reasons(lib):
    web, pipe, pid, qid = lib
    ctx = ctx_of(pipe)
    sheet, problems = batches.make(ctx, "x", [{"cmd": "list_papers", "args": {}},
                                              {"cmd": "set_star", "args": {"paper_ids": [99999], "on": True}}])
    assert sheet is None and len(problems) == 2
    remote = Ctx(pipe, lambda s, **kw: s, remote=True)
    sheet, problems = batches.make(remote, "x", [{"cmd": "set_star", "args": {"paper_ids": [pid], "on": True}}])
    assert sheet is None and "phone" in problems[0]


def test_excerpts_and_highlights_need_the_verbatim_sentence(lib):
    web, pipe, pid, qid = lib
    ctx = ctx_of(pipe)
    _, problems = batches.make(ctx, "x", [{"cmd": "add_excerpt", "args": {
        "question_id": qid, "paper_id": pid, "quote": "Fibroblasts cure every tumour in mice.", "stance": "supports"}}])
    assert problems and "verbatim" in problems[0].lower() or "找不到" in problems[0] or "not found" in problems[0].lower()
    sheet, problems = batches.make(ctx, "x", [
        {"cmd": "add_excerpt", "args": {"question_id": qid, "paper_id": pid, "quote": SENTENCE, "stance": "supports"}},
        {"cmd": "highlight", "args": {"paper_id": pid, "quote": SENTENCE}}])
    assert not problems, problems
    assert batches.run(ctx, sheet["id"])["status"] == "done"
    reg = pipe.registry
    assert reg.one("SELECT count(*) n FROM evidence_entries WHERE question_id=?", (qid,))["n"] == 1
    assert reg.one("SELECT count(*) n FROM annotations WHERE paper_id=?", (pid,))["n"] == 1
    batches.undo(ctx, sheet["id"])
    assert reg.one("SELECT count(*) n FROM evidence_entries WHERE question_id=?", (qid,))["n"] == 0
    assert reg.one("SELECT count(*) n FROM annotations WHERE paper_id=?", (pid,))["n"] == 0


def test_planner_reads_then_makes_a_sheet_and_the_web_runs_and_undoes_it(lib):
    web, pipe, pid, qid = lib
    fake = Fake([
        {"read": [{"cmd": "list_papers", "args": {"area": "library"}}]},
        {"plan": [{"cmd": "set_read_status", "args": {"paper_ids": [pid], "status": "reading"}}],
         "summary": "标为在读", "reply": "找到 1 篇，操作单会把它标为在读。"},
    ])
    use(pipe, fake)
    tok = _token(web)
    j = web.post("/api/assistant", json={"csrf": tok, "text": "把库里的论文都标成在读", "key": "/", "store": "page",
                                         "path": "/", "title": "全部论文"}).json()
    assert j["ok"] and j["reply"]["sheet"]["steps"][0]["count"] == 1, j
    assert f"P{pid}" in fake.prompts[1]                               # the read result went back to the model
    assert pipe.registry.get_paper(pid)["read_status"] in (None, "", "unread")
    bid = j["reply"]["sheet"]["id"]
    r = web.post(f"/api/assistant/sheet/{bid}/run", json={"csrf": tok}).json()
    assert r["ok"] and r["sheet"]["status"] == "done"
    assert pipe.registry.get_paper(pid)["read_status"] == "reading"
    # the chat keeps the sheet with the reply
    msgs = web.get("/api/page-chat?key=/").json()["messages"]
    assert msgs[-1]["assistant"] and msgs[-1]["sheet"]["status"] == "done"
    r = web.post(f"/api/assistant/sheet/{bid}/undo", json={"csrf": tok}).json()
    assert r["ok"] and pipe.registry.get_paper(pid)["read_status"] in (None, "", "unread")
    assert "AI 操作记录" in web.get("/assistant").text


def test_questions_go_back_to_the_normal_chat_and_navigation_is_returned(lib):
    web, pipe, pid, qid = lib
    use(pipe, Fake([{"question": True}, {"open": {"cmd": "open_page", "args": {"name": "review"}}, "reply": "打开待审核。"}]))
    tok = _token(web)
    j = web.post("/api/assistant", json={"csrf": tok, "text": "这篇为什么用 Visium", "key": "/"}).json()
    assert j == {"ok": True, "question": True}
    j = web.post("/api/assistant", json={"csrf": tok, "text": "打开待审核", "key": "/"}).json()
    assert j["navigate"] and j["reply"]["open"]["url"] == "/review"


def test_planner_corrects_a_refused_plan(lib):
    web, pipe, pid, qid = lib
    fake = Fake([{"plan": [{"cmd": "set_star", "args": {"paper_ids": [424242], "on": True}}], "reply": "x"},
                 {"plan": [{"cmd": "set_star", "args": {"paper_ids": [pid], "on": True}}], "reply": "好"}])
    use(pipe, fake)
    res = planner.plan(ctx_of(pipe), pipe.llm, "给这篇加星")
    assert res["sheet"]["steps"][0]["preview"]["count"] == 1
    assert "refused" in fake.prompts[1]


def test_command_words():
    assert planner.looks_like_command("把这周导入的论文标成待精读")
    assert planner.looks_like_command("打开待审核")
    assert not planner.looks_like_command("这篇为什么用 Visium？")
    assert not planner.looks_like_command("")


def test_automatic_rules_run_on_new_papers_as_undoable_sheets(lib):
    web, pipe, pid, qid = lib
    ctx = ctx_of(pipe)
    sheet, problems = batches.make(ctx, "rule", [{"cmd": "create_rule", "args": {
        "label": "空间组学自动加星", "when": {"keyword": "spatial"}, "steps": [{"cmd": "set_star", "args": {"on": True}}]}}])
    assert not problems, problems
    batches.run(ctx, sheet["id"])
    _, bad = batches.make(ctx, "rule", [{"cmd": "create_rule", "args": {
        "label": "x", "when": {"keyword": "a"}, "steps": [{"cmd": "delete_papers", "args": {}}]}}])
    assert bad and "cannot run automatically" in bad[0]
    ran = batches.on_new_paper(pipe, pid)
    assert len(ran) == 1 and pipe.registry.get_paper(pid)["starred"]
    b = batches.get(pipe.registry, ran[0])
    assert b["source"] == "rule"
    batches.undo(ctx, ran[0])
    assert not pipe.registry.get_paper(pid)["starred"]


def test_phone_cannot_run_sheets():
    from papermap.remote_web import DENIED

    for path in ("/api/assistant/sheet/3/run", "/api/assistant/sheet/3/undo", "/api/assistant/saved/1/delete", "/api/assistant/rules/2"):
        assert DENIED.match(path), path
    assert not DENIED.match("/api/assistant")


def test_change_commands_preview_apply_and_undo(lib):
    """Each everyday change command, end to end, on the test library."""
    web, pipe, pid, qid = lib
    reg = pipe.registry
    ctx = ctx_of(pipe)
    from papermap import gaps, projects

    gaps.ensure_schema(reg)
    gid = gaps.add_gap(reg, qid, "缺少人体队列证据", ["cohort"])
    proj = projects.create(reg, "测试项目", "")
    proj = proj["id"] if isinstance(proj, dict) else proj
    steps = [
        ("set_star", {"paper_ids": [pid], "on": True}),
        ("set_read_status", {"paper_ids": [pid], "status": "read"}),
        ("set_purpose", {"paper_ids": [pid], "tag": "methods", "on": True}),
        ("group_create", {"name": "顶层分组"}),
        ("project_papers", {"paper_ids": [pid], "project_id": proj, "on": True}),
        ("project_create", {"name": "AI 建的项目", "goal": "看看"}),
        ("project_update", {"project_id": proj, "goal": "新的目标"}),
        ("project_link", {"project_id": proj, "kind": "question", "ref": qid, "on": True}),
        ("add_jot", {"text": "记一下：Visium 分辨率不够单细胞。"}),
        ("add_note_card", {"paper_id": pid, "text": "这篇的方法值得借鉴。"}),
        ("add_clip", {"paper_id": pid, "text": SENTENCE}),
        ("gap_terms", {"gap_id": gid, "terms": ["cohort", "patients"]}),
        ("add_goal", {"text": "读完三篇空间组学论文"}),
        ("follow_author", {"name": "Jane Smith", "author_id": "A5023888391", "on": True}),
        ("save_lens", {"name": "肝癌微环境", "description": "HCC tumour microenvironment", "keywords": ["HCC", "fibroblast"]}),
        ("save_command", {"label": "本周整理", "text": "把这周导入的论文标成待精读"}),
        ("set_appearance", {"mode": "white"}),
        ("add_gap", {"question_id": qid, "text": "还缺干预实验"}),
        ("create_question", {"title": "CAF 亚群能否预测免疫治疗反应？", "project_id": proj}),
        ("set_judgment", {"question_id": qid, "text": "目前证据有限 [P1]。"}),
    ]
    for name, args in steps:
        sheet, problems = batches.make(ctx, name, [{"cmd": name, "args": args}])
        assert not problems, (name, problems)
        done = batches.run(ctx, sheet["id"])
        assert done["status"] == "done", (name, done["results"])
        undone = batches.undo(ctx, sheet["id"])
        assert undone["status"] == "undone" and not undone["not_undone"], (name, undone["not_undone"])
    p = reg.get_paper(pid)
    assert not p["starred"] and p["read_status"] in (None, "", "unread")
    assert reg.one("SELECT judgment FROM evidence_questions WHERE id=?", (qid,))["judgment"] in (None, "")


def test_groups_trial_trash_excerpts_and_costly_previews(lib, pdfs):
    web, pipe, pid, qid = lib
    reg = pipe.registry
    ctx = ctx_of(pipe)

    def go(name, args, undo=True):
        sheet, problems = batches.make(ctx, name, [{"cmd": name, "args": args}])
        assert not problems, (name, problems)
        done = batches.run(ctx, sheet["id"])
        assert done["status"] == "done", (name, done["results"])
        if undo:
            u = batches.undo(ctx, sheet["id"])
            assert not u["not_undone"], (name, u["not_undone"])
        return done

    go("group_create", {"name": "甲"}, undo=False)
    go("group_create", {"name": "乙"}, undo=False)
    go("group_papers", {"paper_ids": [pid], "collection": "甲", "on": True}, undo=False)
    go("group_rename", {"collection": "甲", "name": "甲二"})
    assert reg.one("SELECT 1 FROM collections WHERE name='甲'")
    go("group_move", {"collection": "乙", "parent_id": "甲"})
    go("group_merge", {"source": "甲", "target": "乙"})
    assert reg.one("SELECT count(*) n FROM paper_collections pc JOIN collections c ON c.id=pc.collection_id WHERE c.name='甲'")["n"] == 1

    # trial area: keep, and drop into the trash (undo brings it back)
    reg.execute("UPDATE papers SET trial=1 WHERE id=?", (pid,))
    go("trial_keep", {"paper_ids": [pid]})
    assert reg.get_paper(pid)["trial"] == 1
    go("trial_drop", {"paper_ids": [pid]})
    assert reg.get_paper(pid)["status"] == "done" and reg.get_paper(pid)["trial"] == 1
    reg.execute("UPDATE papers SET trial=0 WHERE id=?", (pid,))

    # delete (costly, needs confirmation) and restore
    sheet, _ = batches.make(ctx, "delete", [{"cmd": "delete_papers", "args": {"paper_ids": [pid]}}])
    assert sheet["confirm"]
    batches.run(ctx, sheet["id"])
    assert reg.get_paper(pid)["status"] == "ignored"
    go("restore_papers", {"paper_ids": [pid]}, undo=False)
    assert reg.get_paper(pid)["status"] == "done"

    # excerpts: file, re-file under another question, change the stance
    sheet, problems = batches.make(ctx, "x", [{"cmd": "add_excerpt", "args": {
        "question_id": qid, "paper_id": pid, "quote": SENTENCE, "stance": "pending"}}])
    batches.run(ctx, sheet["id"])
    eid = reg.one("SELECT id FROM evidence_entries")["id"]
    q2 = evidence.create_question(reg, "第二个问题")
    go("excerpt_edit", {"entry_id": eid, "stance": "supports"})
    assert reg.one("SELECT stance FROM evidence_entries WHERE id=?", (eid,))["stance"] == "pending"
    go("excerpt_reuse", {"entry_id": eid, "question_id": q2, "stance": "opposes"})

    go("set_label", {"paper_id": pid, "field": reg.query("SELECT slug FROM fields LIMIT 1")[0]["slug"], "action": "primary"})

    # costly ones only preview here (they would call the model); every preview names its cost
    for name, args in [("translate_papers", {"paper_ids": [pid]}), ("regenerate_cards", {"paper_ids": [pid]}),
                       ("reclassify", {"paper_ids": [pid]}), ("update_card", {"paper_id": pid, "question_id": qid}),
                       ("ask_library", {"question": "CAF 的作用？"}), ("write_paragraph", {"topic": "CAF", "paper_ids": [pid]}),
                       ("import_ids", {"text": "10.1038/s41586-020-0000-1"}), ("run_tracking", {})]:
        sheet, problems = batches.make(ctx, name, [{"cmd": name, "args": args}])
        assert not problems, (name, problems)
        assert sheet["confirm"] and sheet["steps"][0]["level"] == "costly", name
        batches.cancel(reg, sheet["id"])
        assert batches.get(reg, sheet["id"])["status"] == "cancelled"


def test_purpose_tags_map_to_the_presets(lib):
    web, pipe, pid, qid = lib
    ctx = ctx_of(pipe)
    from papermap import purposes

    for said in ("close_read", "toread", "待精读"):
        sheet, problems = batches.make(ctx, "x", [{"cmd": "set_purpose", "args": {"paper_ids": [pid], "tag": said, "on": True}}])
        assert not problems and "待精读" in sheet["steps"][0]["preview"]["title"]
        batches.run(ctx, sheet["id"])
        assert purposes.of_paper(pipe.registry, pid) == ["toread"]
        batches.undo(ctx, sheet["id"])
