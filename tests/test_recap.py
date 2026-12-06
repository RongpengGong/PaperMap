"""The recap's four scopes: what is waiting, what was done (by project), and note summaries per scope."""
from datetime import datetime, timedelta

from papermap import evidence, notecards, projects, recap, takeaways
from papermap.llm import LLMResult

from .test_digest import _entry, _setup
from .test_web import _token


class FakeLLM:
    def __init__(self):
        self.calls = []

    def chat_text(self, system, user, purpose="", max_tokens=0):
        self.calls.append((system, user, purpose))
        keys = [line.split("]")[0][1:] for line in user.splitlines() if line.startswith("[R")]
        return LLMResult(raw="- a takeaway " + "".join(f"[{k}]" for k in keys[:2]) + "\n- nothing behind this",
                         data=None, model="fake", prompt_tokens=1, completion_tokens=1, cost_usd=0.0)


def test_scopes_pending_done_by_project_and_summaries(config, registry, pdfs, monkeypatch):
    c, pipe, _comp, pid, qid, other = _setup(config, registry, pdfs)
    now = datetime.now().astimezone()
    for scope in recap.SCOPES:
        start, end = recap.span(scope, now)
        assert start <= (now - timedelta(days=1) if scope == "yesterday" else now) < end
    assert recap.span("week", now)[0].weekday() == 0 and recap.span("month", now)[0].day == 1

    proj = projects.create(registry, "Fibroblast niches")
    projects.link(registry, proj, "question", qid)
    _entry(registry, qid, pid, "supports", "Fibroblast niches surround invasive fronts.")
    notecards.add_jot(config.knowledge_dir, f"Idea for [[projects/{proj}|niches]]: stain CAF markers")
    notecards.add_jot(config.knowledge_dir, "Unrelated thought about lab meeting")

    d = recap.done(config, registry, "today")
    names = [g["name"] for g in d["groups"]]
    assert names[0] == "Fibroblast niches" and d["groups"][-1]["project"] is None
    mine = {i["kind"] for i in d["groups"][0]["items"]}
    assert {"excerpt", "jot"} <= mine
    assert all(i["kind"] != "excerpt" for i in d["groups"][-1]["items"])
    only = recap.done(config, registry, "week", proj)
    assert len(only["groups"]) == 1 and all(proj in i["projects"] for i in only["groups"][0]["items"])

    assert all(p["n"] > 0 and p["url"].startswith("/") for p in recap.pending(registry))

    recs = takeaways.records(config, registry, scope="all")
    assert any(r["text"].startswith("[project: Fibroblast niches]") for r in recs)
    assert any("lab meeting" in r["text"] and not r["text"].startswith("[project") for r in recs)
    scoped = takeaways.records(config, registry, scope="month", project=proj)
    assert scoped and all("lab meeting" not in r["text"] for r in scoped)
    llm = FakeLLM()
    res = takeaways.generate(config, llm, recs, "all")
    assert "[" in res["text"] and res["dropped"] == 1
    assert llm.calls[-1][2] == "all_takeaways" and "one ### heading per project" in llm.calls[-1][0]
    takeaways.generate(config, llm, scoped, "week")
    assert llm.calls[-1][2] == "week_takeaways" and "per project" not in llm.calls[-1][0]

    jot = takeaways.save(config, res["text"], scope="week", project_name="Fibroblast niches")
    assert jot and takeaways.latest(config, "week", "Fibroblast niches")["text"].startswith("- a takeaway")
    assert takeaways.latest(config, "week") is None and takeaways.latest(config, "today") is None
    assert all("a takeaway" not in r["text"] for r in takeaways.records(config, registry, scope="week"))

    # the page: four tabs, project chips, waiting / done / summary; old report links still work
    for scope in recap.SCOPES:
        page = c.get(f"/digest?scope={scope}").text
        assert "等你处理" in page and "做了什么" in page and "Fibroblast niches" in page
    assert "整理所有的笔记" in c.get("/digest?scope=all").text
    page = c.get(f"/digest?scope=week&project={proj}").text
    top = page.split('id="dg_today"')[0]
    assert "上次整理" in page and "lab meeting" not in top and "本周的所得" not in top
    assert "组会大纲" in c.get("/digest?scope=week").text and "组会大纲" not in c.get("/digest?scope=today").text
    tok = _token(c)
    monkeypatch.setattr(config, "model_ready", lambda: True)
    monkeypatch.setattr(pipe, "llm", llm)
    r = c.post("/api/digest/takeaways", json={"csrf": tok, "scope": "month", "project": proj}).json()
    assert r["ok"] and llm.calls[-1][2] == "month_takeaways"
    s = c.post("/api/digest/takeaways/save", json={"csrf": tok, "scope": "month", "project": proj, "text": r["text"]}).json()
    assert s["ok"] and takeaways.latest(config, "month", "Fibroblast niches")


def test_yesterday_ends_at_local_midnight():
    from datetime import date, datetime
    from papermap import recap
    now = datetime(2026, 12, 1, 8)
    start, end = recap.span("yesterday", now)
    assert (start.date(), end.date()) == (date(2026, 11, 30), date(2026, 12, 1))
    assert recap.period_key("yesterday", now) == "2026-11-30"
