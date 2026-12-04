"""The phone's first screen over the pairing API: what is waiting (PaperMap's own lists), what was done in
today / this week / this month / everything (by project), the newest saved summary, and — when this pairing
lets the phone use the computer's services — a summary written by the computer's model and saved as a jot
only when the researcher taps save.
"""
from __future__ import annotations

from . import recap, takeaways


def _project(registry, value) -> int | None:
    from . import projects

    try:
        pid = int(value)
    except (TypeError, ValueError):
        return None
    return pid if projects.get(registry, pid) is not None else None


def _scope(value) -> str:
    return value if value in recap.SCOPES else "today"


def overview(config, registry, scope="today", project=None, *, inbox=False, model=False) -> dict:
    scope, pid = _scope(scope), _project(registry, project)
    done = recap.done(config, registry, scope, pid)
    name = recap.project_name(recap.project_index(registry), pid) if pid else ""
    saved = takeaways.latest(config, scope, name)
    recs = takeaways.records(config, registry, scope=scope, project=pid)
    est = takeaways.estimate(config, recs, scope) if model and config.model_ready() else {"calls": 0, "cost": 0.0}
    for g in done["groups"]:
        g["items"] = [{k: i[k] for k in ("kind", "text", "extra", "url")} for i in g["items"]]
    return {
        "v": 1, "scope": scope, "project": pid, "projectName": name,
        # only with "查看新文献和待审核": counts point into those lists
        "pending": [{k: str(w[k]) if k == "text" else w[k] for k in ("kind", "n", "text", "url")}
                    for w in recap.pending(registry)] if inbox else [],
        "done": {"counts": done["counts"], "total": done["total"], "groups": done["groups"]},
        "projects": done["projects"],
        "summary": ({"period": saved["period"], "text": saved["text"], "created": saved["created"], "id": saved["id"]}
                    if saved else None),
        "summarize": {"available": bool(model and config.model_ready()), "records": len(recs),
                      "cost": round(est.get("cost") or 0.0, 4), "subscription": bool(est.get("subscription"))},
    }


def summarize(config, registry, llm, body: dict) -> dict:
    scope, pid = _scope(body.get("scope")), _project(registry, body.get("project"))
    recs = takeaways.records(config, registry, scope=scope, project=pid)
    try:
        res = takeaways.generate(config, llm, recs, scope)
    except Exception as exc:  # noqa: BLE001 - shown on the phone
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "text": res["text"], "dropped": res["dropped"], "model": res["model"]}


def save(config, registry, body: dict) -> dict:
    scope, pid = _scope(body.get("scope")), _project(registry, body.get("project"))
    name = recap.project_name(recap.project_index(registry), pid) if pid else ""
    try:
        jot = takeaways.save(config, str(body.get("text") or ""), None, scope, name)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "id": jot["id"]}
