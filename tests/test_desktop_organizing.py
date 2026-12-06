"""Desktop release paths using isolated libraries and a deterministic meeting model."""

import json
import time
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from papermap import figures, meeting_sync
from papermap.meeting_chair import Chair
from papermap.squad import models
from papermap.web.app import create_app
from .test_figures import figure_pdf
from .test_pipeline import make_pipeline
from .test_web import _token


def setup_web(config, registry):
    pipe, _ = make_pipeline(config, registry)
    pipe.taxonomy()
    web = TestClient(
        create_app(config, registry, pipe), base_url="http://127.0.0.1:8765"
    )
    csrf = _token(web)

    def send(url, **data):
        response = web.post("/api/" + url, json=dict(csrf=csrf, **data))
        assert response.status_code == 200, response.text
        return response.json()

    return pipe, web, send


def test_field_and_book_organization(config, registry):
    pipe, web, send = setup_web(config, registry)
    a, b = [
        send("library/fields/create", name=n, axis="topic")["slug"]
        for n in ("A custom", "B custom")
    ]
    pa = registry.create_paper(title="shared", status="done")
    qa = registry.execute(
        "INSERT INTO evidence_questions(title,created_at) VALUES('Q','')"
    ).lastrowid
    from papermap.kb_writer import write_user_section

    for slug in (a, b):
        fid = registry.field_by_slug(slug)["id"]
        registry.set_paper_field(
            pa, fid, status="accepted", source="user", note=slug, is_primary=0
        )
        registry.execute("INSERT INTO evidence_question_fields VALUES(?,?)", (qa, fid))
        write_user_section(
            config.knowledge_dir / "fields" / (slug + ".md"), slug + " note"
        )
    books = [
        send("library/handbooks/create", name="书 " + s, field=s)["slug"]
        for s in (a, b)
    ]
    for s in books:
        write_user_section(
            config.knowledge_dir / "handbooks" / (s + ".md"), s + " evidence"
        )
    assert send("library/fields/merge", source=a, target=b)["ok"]
    assert a not in pipe.taxonomy().by_slug and a in pipe.taxonomy().by_slug[b].synonyms
    assert (
        len(registry.paper_field_rows(pa))
        == len(registry.query("SELECT * FROM evidence_question_fields"))
        == 1
    )
    page = web.get("/field/" + a)
    assert page.url.path == "/field/" + b and all(
        s in page.text for s in books + [a + " note", b + " note"]
    )
    assert send("library/handbooks/merge", source=books[0], target=books[1])["ok"]
    assert 'href="/handbook/' + books[0] + '"' not in web.get("/handbooks").text
    page = web.get("/handbook/" + books[0])
    assert page.url.path == "/handbook/" + books[1] and all(
        s + " evidence" in page.text for s in books
    )
    assert send("library/handbooks/undo", source=books[0], target=books[1])["ok"]
    assert send("library/fields/undo", source=a, target=b)["ok"]
    assert (
        len(registry.paper_field_rows(pa))
        == len(registry.query("SELECT * FROM evidence_question_fields"))
        == 2
    )


def test_recrop_preserves_refs_and_reindex(config, registry, tmp_path, monkeypatch):
    pipe, web, send = setup_web(config, registry)
    pdf = figure_pdf(tmp_path / "fig.pdf")
    with pymupdf.open(pdf) as doc:
        page = doc.new_page()
        page.draw_rect((60, 60, 180, 180), fill=(1, 0, 0))
        doc.save(tmp_path / "two.pdf")
    pdf = tmp_path / "two.pdf"
    pipe.handle_path(pdf)
    monkeypatch.setattr(pipe, "pdf_for", lambda _: pdf)
    (f,) = web.get("/api/figures/1").json()
    path = "figure/" + str(f["id"])
    send(path + "/ref", on=True, note="my reference")
    old = web.get("/api/" + path + ".png").content
    assert send(
        path + "/crop", revision=f["revision"], page=1, rect=[50, 50, 190, 190]
    )["ok"]
    changed = web.get("/api/" + path + ".png").content
    assert old != changed and changed.startswith(b"\x89PNG")
    registry.execute("UPDATE figures_state SET signature='reindex'")
    figures.sync(registry, 1, pdf)
    (row,) = web.get("/api/figures/1").json()
    assert (
        row["page"] == 1
        and row["rect"] == [50, 50, 190, 190]
        and row["ref_note"] == "my reference"
    )
    assert "data-fig=" in web.get("/figures").text
    assert not send(
        "figure/" + str(row["id"]) + "/crop",
        revision="old",
        page=0,
        rect=[1, 1, 80, 80],
    )["ok"]


def test_recursive_delegation_and_lifecycle(config, registry, monkeypatch):
    pipe, web, send = setup_web(config, registry)
    monkeypatch.setattr(
        models,
        "roster",
        lambda *a, **kw: [
            dict(key="main", label="Fixture", provider="custom", billing="token")
        ],
    )
    decisions = []

    def talk(self, model, prompt, context, remote, effort=""):
        if "判断是否需要独立核查" in prompt:
            inp = json.loads(context)
            depth = inp["depth"]
            decisions.append(depth)
            answer = dict(
                action="child" if depth < 5 else "task",
                question=f"Investigate {depth + 1}",
                members=["reader"],
            )
            text = json.dumps(answer)
        else:
            text = "Evidence and conclusion 〔资料1〕"
        return SimpleNamespace(raw=text, model=model)

    monkeypatch.setattr(Chair, "generate", talk)

    def create(depth):
        url = send(
            "meetings",
            title="Framework",
            space="general",
            members={},
            chair="main",
            plan=[dict(id="reader", name="reader", task="Inspect evidence")],
            policy={"depth": depth},
        )["url"]
        return int(url.split("/")[-1])

    def wait_until(predicate):
        deadline = time.monotonic() + 8
        while not predicate():
            assert time.monotonic() < deadline
            time.sleep(0.015)

    rid = create(2)
    wait_until(
        lambda: registry.one("SELECT 1 FROM meeting_turns WHERE speaker='队长申请'")
    )
    assert decisions == [0, 1, 2]
    leaf = registry.one("SELECT max(id) FROM meetings")[0]
    wait_until(
        lambda: registry.one(
            "SELECT 1 FROM meeting_turns WHERE room=? AND text LIKE '主持已暂停%'",
            (rid,),
        )
    )
    send(f"meetings/{rid}/work/policy", depth=5)
    after = registry.one("SELECT max(id) FROM meeting_turns WHERE room=?", (leaf,))[0]
    send(f"meetings/{leaf}/turn", action="chair", key="reader", after=after)
    wait_until(
        lambda: registry.one("SELECT closed FROM meetings WHERE id=?", (leaf,))[0]
    )
    deepest = registry.one("SELECT max(id) FROM meetings")[0]
    assert decisions[-4:] == [2, 3, 4, 5]
    assert registry.one(
        "SELECT 1 FROM meeting_tasks WHERE room=? AND official=1", (deepest,)
    )
    assert registry.one(
        "SELECT 1 FROM meeting_turns WHERE room=? AND text LIKE '子会议 #%'", (leaf,)
    )
    send(f"meetings/{deepest}/work/resume")
    send(f"meetings/{deepest}/work/task", member="reader", text="Private question")
    task = registry.one("SELECT id FROM meeting_tasks WHERE official=0")[0]
    send(f"meetings/{deepest}/work/task", task=task, text="Follow up")
    send(f"meetings/{deepest}/work/submit", task=task, index=3)
    assert (
        registry.one(
            "SELECT COUNT(*) FROM meeting_turns WHERE room=? AND text LIKE ?",
            (deepest, f"任务 #{task} ·%"),
        )[0]
        == 1
    )
    send(f"meetings/{deepest}/work/member", member="writer")
    assert (
        "writer"
        in registry.one("SELECT members FROM meetings WHERE id=?", (deepest,))[0]
    )
    token = _token(web)
    assert (
        web.post(
            f"/api/meetings/{deepest}/work/child",
            json=dict(csrf=token, text="Sixth", members=["reader"]),
        ).status_code
        == 400
    )
    assert web.get("/meetings/" + str(rid)).status_code == 200
    send(f"meetings/{rid}/work/delete")
    assert (
        not meeting_sync.index(registry)
        and web.get(f"/meetings/{deepest}").status_code == 404
    )
    sid = registry.one("SELECT sync_id FROM meetings WHERE id=?", (rid,))[0]
    with pytest.raises(HTTPException) as stale:
        meeting_sync.push(registry, {"id": sid, "turns": []}, "phone", {"general"})
    assert stale.value.status_code == 410
    assert "最近删除" in web.get("/meetings?space=general").text
    send(f"meetings/{rid}/work/restore")
    assert web.get(f"/meetings/{deepest}").status_code == 200
    send(f"meetings/{rid}/work/delete", keep=True)
    assert web.get(f"/meetings/{deepest}").status_code == 200
    decisions.clear()
    fresh = create(5)
    wait_until(lambda: registry.one("SELECT closed FROM meetings WHERE id=?", (fresh,))[0])
    assert decisions == [0, 1, 2, 3, 4, 5]
    assert registry.one("SELECT count(*) FROM meeting_turns WHERE room>=? AND speaker LIKE '子会议 ·%'",
                        (fresh,))[0] == 5
