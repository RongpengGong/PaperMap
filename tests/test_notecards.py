"""Note cards in a paper's "My notes", library-wide jots (随笔), and the notes-only search refresh."""
import time

from fastapi.testclient import TestClient

from papermap import chat, library, notecards, search
from papermap.web.app import create_app

from .test_pipeline import make_pipeline
from .test_web import _token

OLD = """# 我的笔记 · A paper

（这个文件完全属于你，PaperMap 永远不会改动它。）

## 与我相关的点

TAM 亚群可能和我们的 CCA 队列有关。

- 要查 SPP1

## 与 AI 讨论 · 2026-11-24

- 第一段讨论

## 与 AI 讨论 · 2026-11-25

- 第二段讨论
"""


def test_old_notes_become_cards_without_losing_text(tmp_path):
    header, cards = notecards.parse(OLD, "2026-11-28T10:00:00")
    assert header.startswith("# 我的笔记 · A paper") and "PaperMap" in header
    assert [c["created"][:10] for c in cards] == ["2026-11-24", "2026-11-24", "2026-11-25"]
    assert cards[0]["body"] == "TAM 亚群可能和我们的 CCA 队列有关。\n\n- 要查 SPP1"
    assert cards[1]["body"].startswith("## 与 AI 讨论 · 2026-11-24") and not any(c["draft"] for c in cards)
    assert notecards.when(cards[1]["created"]) == "2026-11-24"  # old cards only know their day
    # the first save adds markers; parsing again gives the same cards
    path = tmp_path / "x.notes.md"
    path.write_text(OLD, "utf-8")
    notecards.save_card(path, None, "新的一条", title="A paper")
    text = path.read_text("utf-8")
    for piece in ("TAM 亚群可能和我们的 CCA 队列有关。", "- 第一段讨论", "- 第二段讨论", "新的一条"):
        assert piece in text
    again = notecards.parse(text)[1]
    assert [c["body"] for c in again[:3]] == [c["body"] for c in cards] and again[-1]["draft"]
    # an empty template is no card at all
    assert notecards.parse("# 我的笔记 · x\n\n（这个文件完全属于你，PaperMap 永远不会改动它。）\n\n## 与我相关的点\n\n")[1] == []


def test_selection_retry_keeps_one_finished_card_and_the_open_draft(tmp_path):
    path = tmp_path / "paper.notes.md"
    draft = notecards.save_card(path, None, "unfinished thought")
    body = "[译文 · 第 2 页](/?id=1&tab=translation)\n\n> a quote\n\nmy comment"
    for _ in range(2):
        notecards.save_card(path, "1234abcd", body, finish=True)
    cards = notecards.load(path)[1]
    assert [(c["id"], c["draft"], c["body"]) for c in cards] == [
        ("1234abcd", False, body), (draft["id"], True, "unfinished thought")]


def test_write_finish_and_start_a_second_card(tmp_path):
    path = tmp_path / "p.notes.md"
    c1 = notecards.save_card(path, None, "first thought", title="T")
    assert c1["draft"]
    c1 = notecards.save_card(path, c1["id"], "first thought, longer")
    assert notecards.save_card(path, c1["id"], "first thought, longer", finish=True)["draft"] is False
    c2 = notecards.save_card(path, None, "second")
    cards = notecards.load(path)[1]
    assert [c["body"] for c in cards] == ["first thought, longer", "second"] and cards[1]["draft"] and c2["id"] != c1["id"]
    # an AI summary is appended as its own card, before the unfinished one
    notecards.append_card(path, "## 与 AI 讨论 · 2026-11-28\n\n- point")
    assert [c["body"][:6] for c in notecards.load(path)[1]] == ["first ", "## 与 A", "second"]
    # clearing a card removes it; deleting keeps a copy in the trash
    assert notecards.save_card(path, c2["id"], "") is None
    assert notecards.delete_card(path, c1["id"], tmp_path / "trash")
    assert [c["body"][:2] for c in notecards.load(path)[1]] == ["##"]
    assert "first thought, longer" in next((tmp_path / "trash").glob("*.md")).read_text("utf-8")
    assert "pm-note" not in notecards.plain(path.read_text("utf-8")) and "- point" in notecards.plain(path.read_text("utf-8"))


def test_jots(tmp_path):
    j = notecards.save_jot(tmp_path, None, "idea linking [[papers/x/x|X 2024]]")
    assert j["draft"] and (tmp_path / "notes" / j["file"]).exists()
    notecards.save_jot(tmp_path, j["id"], "idea linking [[papers/x/x|X 2024]] and more", finish=True)
    k = notecards.save_jot(tmp_path, None, "second idea")
    listed = notecards.list_jots(tmp_path)
    assert listed[0]["id"] == k["id"] and listed[0]["draft"]  # the unfinished one first
    assert listed[1]["body"].endswith("and more") and not listed[1]["draft"]
    # a new jot finishes the previous unfinished one
    notecards.save_jot(tmp_path, None, "third")
    assert sum(1 for x in notecards.list_jots(tmp_path) if x["draft"]) == 1
    assert notecards.delete_jot(tmp_path, j["id"], tmp_path / "trash")
    assert all(x["id"] != j["id"] for x in notecards.list_jots(tmp_path))
    assert notecards.get_jot(tmp_path, "../etc") is None


def _paper(config, registry, pdfs):
    pipe, _ = make_pipeline(config, registry)
    config.ensure_dirs()
    c = TestClient(create_app(config, registry, pipe), base_url="http://127.0.0.1:8765")
    tok = _token(c)
    r = c.post("/api/import", data={"csrf": tok}, files=[("files", ("p.pdf", pdfs["paper"].read_bytes(), "application/pdf"))])
    assert r.json()["ok"]
    for _ in range(100):
        rows = registry.list_papers()
        if rows and rows[0]["status"] == "done" and rows[0]["kb_path"]:
            break
        time.sleep(0.05)
    return c, tok, pipe, registry.list_papers()[0]


def test_paper_note_cards_over_the_web(config, registry, pdfs):
    c, tok, pipe, row = _paper(config, registry, pdfs)
    pid = row["id"]
    r = c.post(f"/paper/{pid}/notes/card", json={"csrf": tok, "body": "一条笔记 [[fields/x|X]]"}).json()
    card = r["card"]
    assert r["ok"] and card["draft"] and "<p>" in card["html"]
    assert c.post(f"/paper/{pid}/notes/card", json={"csrf": tok, "id": card["id"], "body": "一条笔记", "finish": True}).json()["card"]["draft"] is False
    second = c.post(f"/paper/{pid}/notes/card", json={"csrf": tok, "body": "第二条还没写完"}).json()["card"]
    panel = c.get(f"/paper/{pid}/panel").text
    assert 'data-note-stream' in panel and f'data-card="{card["id"]}"' in panel
    assert f'data-id="{second["id"]}"' in panel and "没写完的一条" in panel  # the draft waits in the composer
    assert c.post(f"/paper/{pid}/notes/card", json={"csrf": "bad", "body": "x"}).status_code == 403
    # the notes are searchable straight away, without re-reading the PDF
    search.index_notes(config.knowledge_dir, registry, pid)
    assert any(h["kind"] == "notes" for h in search.search(registry, "第二条还没写完"))
    # an AI summary written to notes is its own card
    chat.append_to_notes(config, library.notes_path(config.knowledge_dir, row["kb_path"]), "- summary point")
    assert len(notecards.load(library.notes_path(config.knowledge_dir, row["kb_path"]))[1]) == 3
    assert c.post(f"/paper/{pid}/notes/card/delete", json={"csrf": tok, "id": card["id"]}).json()["ok"]
    assert len(list((config.data_dir / "trash" / "notes").glob("*.md"))) == 1


def test_notes_do_not_trigger_a_full_reindex(config, registry, pdfs):
    c, tok, pipe, row = _paper(config, registry, pdfs)
    pid = row["id"]
    pipe.reindex(pid, force=True)

    def signature():
        return search._signature(config.knowledge_dir, registry, registry.get_paper(pid), pipe.pdf_for(pid))  # noqa: SLF001

    sig = signature()
    for _ in range(50):  # background work after the import (card refresh, PDF filing) may still touch files
        time.sleep(0.1)
        if signature() == sig:
            break
        sig = signature()
    notecards.save_card(library.notes_path(config.knowledge_dir, row["kb_path"]), None, "typing…")
    # the notes file is not part of the signature: maintenance does not re-read the whole PDF for it
    assert signature() == sig


def test_jots_page_drawer_and_backlinks(config, registry, pdfs):
    c, tok, pipe, row = _paper(config, registry, pdfs)
    pid = row["id"]
    link = c.get(f"/api/jots/link/{pid}").json()["insert"]
    j = c.post("/api/jots", json={"csrf": tok, "body": f"跨论文的想法 {link}", "finish": True}).json()["jot"]
    assert j["papers"] and j["papers"][0]["id"] == pid
    page = c.get("/notes").text
    assert "跨论文的想法" in page and f'id="jot-{j["id"]}"' in page
    assert "跨论文的想法" in c.get(f"/notes?paper={pid}").text
    assert "跨论文的想法" not in c.get("/notes?q=nomatch").text
    assert c.get("/api/jots").json()["jots"][0]["id"] == j["id"]
    # the paper lists the jot that links to it
    assert f"/notes#jot-{j['id']}" in c.get(f"/paper/{pid}/panel").text
    assert 'id="jot_drawer"' in c.get("/").text and 'id="jot_drawer"' not in page
    assert c.post("/api/jots/delete", json={"csrf": tok, "id": j["id"]}).json()["ok"]
    assert c.post("/api/jots", json={"csrf": "bad", "body": "x"}).status_code == 403


def test_notestream_loads_before_the_paper_panel_is_built():
    """A page opened with ?id= builds the panel while app.js runs: the note stream must already exist."""
    from pathlib import Path

    base = (Path(__file__).parents[1] / "src/papermap/web/templates/base.html").read_text("utf-8")
    assert base.index("/static/notestream.js") < base.index("/static/app.js")


def test_search_jots_and_title(tmp_path):
    notecards.save_jot(tmp_path, None, "## SPP1 巨噬细胞\n\nSPP1+ TAM 和 CCA 侵袭有关？", finish=True)
    notecards.save_jot(tmp_path, None, "unrelated idea", finish=True)
    hits = notecards.search_jots(tmp_path, ["SPP1", "CCA"])
    assert len(hits) == 1 and hits[0]["score"] == 3 and "SPP1" in hits[0]["snippet"]
    assert notecards.search_jots(tmp_path, ["SPP1", "nothing"]) == []
    assert len(notecards.search_jots(tmp_path, ["SPP1", "unrelated"], any_term=True)) == 2
    assert notecards.jot_title(hits[0]["body"]) == "SPP1 巨噬细胞"
    assert notecards.jot_title("[[papers/a/a|Smith 2024]] says **x**") == "Smith 2024 says x"


def test_old_file_hint_is_replaced_on_save(tmp_path):
    path = tmp_path / "x.notes.md"
    path.write_text(OLD, "utf-8")
    notecards.save_card(path, None, "new")
    text = path.read_text("utf-8")
    assert "永远不会改动它" not in text and notecards.HINTS["zh"] in text and "TAM 亚群" in text


def test_jots_link_questions_and_fields_and_become_questions(config, registry, pdfs):
    from papermap import evidence, gaps, qa

    c, tok, pipe, row = _paper(config, registry, pdfs)
    j = c.post("/api/jots", json={"csrf": tok, "body": "SPP1 niches might explain invasion", "finish": True}).json()["jot"]
    # a jot becomes a research question; the jot then links to it and the question lists the jot
    r = c.post("/api/jots/promote", json={"csrf": tok, "id": j["id"], "as": "question", "text": "SPP1 niches and invasion?"}).json()
    assert r["ok"] and r["url"] == f"/evidence?question={r['question']}"
    assert f"[[questions/{r['question']}|" in r["jot"]["body"] and any(x["kind"] == "question" for x in r["jot"]["links"])
    assert [q["title"] for q in evidence.questions(registry)] == ["SPP1 niches and invasion?"]
    page = c.get(f"/evidence?question={r['question']}").text
    assert "提到这里的随笔" in page and f"/notes#jot-{j['id']}" in page
    # ... or a gap under an existing question
    g = c.post("/api/jots/promote", json={"csrf": tok, "id": j["id"], "as": "gap", "question": r["question"],
                                          "text": "no spatial data in CCA"}).json()
    assert g["ok"] and gaps.get_gap(registry, g["gap"])["text"] == "no spatial data in CCA"
    assert c.post("/api/jots/promote", json={"csrf": tok, "id": j["id"], "as": "gap", "question": 999, "text": "x"}).json()["ok"] is False
    assert [x["id"] for x in c.get("/api/jots/questions").json()["questions"]] == [r["question"]]
    # [[questions/..]] links render as links, and the link menu offers questions
    assert f'href="/evidence?question={r["question"]}"' in c.get("/notes").text
    assert any(s["kind"] == "question" for s in c.get("/api/link-suggest?q=SPP1").json())
    # a field page lists jots that link to it
    slug = registry.one("SELECT slug FROM fields WHERE status='active' LIMIT 1")["slug"]
    k = c.post("/api/jots", json={"csrf": tok, "body": f"field idea [[fields/{slug}|F]]", "finish": True}).json()["jot"]
    assert f"/notes#jot-{k['id']}" in c.get(f"/field/{slug}").text
    # full-text search lists jots above papers
    s = c.get("/search?q=SPP1+niches").text
    assert f"/notes#jot-{j['id']}" in s
    assert f"/notes#jot-{j['id']}" in c.get("/search?q=SPP1&kind=jot").text
    # Q&A: a matching jot is offered as the user's own idea, with its own link
    hits = qa.retrieve_jots(config.knowledge_dir, ["SPP1", "invasion"])
    sources, blocks = [], []
    qa.add_jot_sources(sources, blocks, hits, ["SPP1", "invasion"])
    assert sources[0]["kind"] == "jot" and sources[0]["url"] == f"/notes#jot-{j['id']}" and "NOT evidence" in blocks[0]


def test_page_discussion_summary_becomes_a_jot_and_keeps_the_draft(config, registry, pdfs):
    c, tok, pipe, row = _paper(config, registry, pdfs)
    draft = notecards.save_jot(config.knowledge_dir, None, "an idea I am still writing")
    r = c.post("/api/page-chat/notes", json={"csrf": tok, "key": "/digest", "title": "回顾", "text": "- 要点一\n- 要点二"}).json()
    assert r["ok"] and r["where"] == "jot" and r["url"].startswith("/notes#jot-")
    jots = notecards.list_jots(config.knowledge_dir)
    saved = next(j for j in jots if j["id"] == r["jot"])
    assert "要点一" in saved["body"] and "(/digest)" in saved["body"] and not saved["draft"]
    assert next(j for j in jots if j["id"] == draft["id"])["draft"]  # the jot being written stays open
    assert not (config.knowledge_dir / "discussions").exists()


def test_old_discussion_files_are_imported_once(tmp_path):
    d = tmp_path / "discussions"
    d.mkdir()
    (d / "digest.md").write_text("# 回顾\n\n## 与 AI 讨论 · 2026-11-28\n\n- 第一次\n\n## 与 AI 讨论 · 2026-11-29\n\n- 第二次\n", "utf-8")
    assert notecards.import_discussions(tmp_path) == 2
    jots = notecards.list_jots(tmp_path)
    assert sorted(j["created"][:10] for j in jots) == ["2026-11-28", "2026-11-29"]
    assert all("回顾" in j["body"] and "discussions/digest.md" in j["body"] for j in jots)
    assert notecards.import_discussions(tmp_path) == 0  # once
    with (d / "digest.md").open("a", encoding="utf-8") as f:
        f.write("\n## 与 AI 讨论 · 2026-11-30\n\n- 第三次\n")
    assert notecards.import_discussions(tmp_path) == 1  # only the new summary
    assert (d / "digest.md").exists()  # the file stays


def test_todays_takeaways(config, registry, pdfs):
    from types import SimpleNamespace

    from papermap import takeaways

    c, tok, pipe, row = _paper(config, registry, pdfs)
    notes = library.notes_path(config.knowledge_dir, row["kb_path"])
    notecards.save_card(notes, None, "SPP1+ TAM 只在侵袭前沿出现", finish=True, title=row["title"] or "")
    notecards.save_jot(config.knowledge_dir, None, "也许可以和我们的 CCA 队列比较", finish=True)
    recs = takeaways.records(config, registry)
    assert {r["kind"] for r in recs} >= {"note", "jot"}
    note = next(r for r in recs if r["kind"] == "note")
    jot = next(r for r in recs if r["kind"] == "jot")
    reply = (f"- SPP1+ TAM 集中在侵袭前沿 [{note['key']}]\n- 想和 CCA 队列对照 [{jot['key']}][R99]\n"
             "- 一条没有出处的总结\n\n### 还没解决的问题\n\n- 前沿以外有没有？ [R1]")
    llm = SimpleNamespace(chat_text=lambda system, user, **kw: SimpleNamespace(raw=reply, model="m", cost_usd=0.001))
    res = takeaways.generate(config, llm, recs)
    assert res["dropped"] == 1 and "没有出处" not in res["text"] and "R99" not in res["text"]
    assert f"]({note['url']})" in res["text"] and f"]({jot['url']})" in res["text"]
    jot_saved = takeaways.save(config, res["text"])
    assert jot_saved["body"].startswith("## 今天的所得 · ")
    # the takeaways jot is not itself a record for the next round
    assert not any(r["url"] == f"/notes#jot-{jot_saved['id']}" for r in takeaways.records(config, registry))
    info = c.get("/api/digest/takeaways").json()
    assert info["records"] >= 2 and info["kinds"]["note"] == 1
    assert "data-today-go" in c.get("/digest").text
    r = c.post("/api/digest/takeaways/save", json={"csrf": tok, "text": "- 手写的所得"}).json()
    assert r["ok"] and notecards.get_jot(config.knowledge_dir, r["jot"])["body"].startswith("## 今天的所得")
    assert c.post("/api/digest/takeaways/save", json={"csrf": tok, "text": "  "}).json()["ok"] is False
