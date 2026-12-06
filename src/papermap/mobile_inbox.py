"""What a paired phone may see of the desktop's "new papers" and "to review" lists.

Only titles, venues and the reasons a paper was suggested leave the computer: no PDFs,
cards or notes of papers that were not shared in this session. The phone can file a
suggestion away ("later" / "not interested"). When the share also allows it, the phone can
take a suggestion in (to the trial area or straight into the library) and settle the simple
review items (labels, new-field candidates, gap reminders, version checks, translation gaps, trial
papers waiting for a decision); DOI checks, update cards and squad proposals still need the computer.
"""
from __future__ import annotations

import threading

from . import tracking
from .registry import Registry

_MAX_NEW = 60
_MAX_REVIEW = 40


def _short(text: str | None, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _reason(reason: dict) -> dict | None:
    """One reason, with what it points at in the library (papers, a research question)."""
    text = _reason_text(reason)
    if not text:
        return None
    out: dict = {"kind": str(reason.get("kind") or ""), "text": _short(text, 200)}
    if reason.get("kind") == "cites":
        out["papers"] = [{"id": int(p["id"]), "label": _short(f"{p['first_author'] or ''} {p['year'] or ''}".strip(), 60)}
                         for p in (reason.get("papers") or [])[:6] if p and p["id"]]
    if reason.get("kind") == "gapmatch" and reason.get("qid"):
        out["questionId"] = int(reason["qid"])
        out["question"] = _short(reason.get("question"), 120)
    return out


def _lens_scores(registry: Registry, ids: list[int], config=None) -> tuple[list[dict], dict[int, list[dict]]]:
    """The AI screening lenses and each candidate's current (not stale) score under them."""
    from . import screening

    if not ids:
        return [], {}
    try:
        screening.ensure_schema(registry)
        lenses = [dict(r) for r in registry.query("SELECT * FROM track_lenses ORDER BY id")]
    except Exception:  # noqa: BLE001 - screening is optional; the list still opens
        return [], {}
    out: dict[int, list[dict]] = {}
    listed = []
    for lens in lenses:
        try:
            sig = screening.signature(registry, lens, config)
        except Exception:  # noqa: BLE001 - e.g. a lens whose project was deleted
            continue
        listed.append({"id": int(lens["id"]), "name": _short(lens.get("name"), 60)})
        for cid, sc in screening.scores(registry, {**lens, "sig": sig}, ids).items():
            if not sc["stale"] and sc["score"] is not None:
                out.setdefault(cid, []).append({"lens": int(lens["id"]), "score": round(float(sc["score"]), 1),
                                                "reason": _short(sc.get("reason"), 300)})
    return listed, out


def _reason_text(reason: dict) -> str:
    kind = reason.get("kind")
    if kind == "cites":
        return f"{reason['text']} {reason.get('n', 0)} 篇"
    if kind == "gapmatch":
        return f"{reason['text']}：{_short(reason.get('label'), 60)}"
    label = _short(reason.get("label"), 60)
    return f"{reason['text']}：{label}" if label else str(reason.get("text") or "")


def new_papers(registry: Registry, limit: int = _MAX_NEW, lens_rows: dict | None = None, *, rows=None) -> list[dict]:
    out = []
    from .journal_metrics import impact_label
    if rows is None:
        rows = tracking.candidates(registry, "new", limit)
    if lens_rows is None:
        lens_rows = _lens_scores(registry, [int(c["id"]) for c in rows])[1]
    for c in rows:
        url = f"https://doi.org/{c['doi']}" if c.get("doi") else (c.get("landing") or "")
        authors = [a.get("name", "") if isinstance(a, dict) else str(a) for a in c.get("authors") or []]
        out.append({
            "id": int(c["id"]), "title": _short(c["title"], 400), "journal": _short(c.get("journal"), 120),
            "impact": impact_label(c.get("journal"), c.get("is_preprint")),
            "year": c.get("year"), "date": c.get("pub_date") or "", "doi": c.get("doi") or "", "url": url,
            "authors": [a for a in authors if a][:3], "preprint": bool(c.get("is_preprint")),
            "score": round(float(c.get("score") or 0), 1), "abstract": _short(c.get("abstract"), 900),
            "modelNote": _short(c.get("model_reason"), 300),
            "reasons": [t for t in (_reason_text(r) for r in c.get("reasons") or []) if t][:5],
            "sources": c.get("sources") or [],
            # since desktop 0.2.4: translations, reasons that link into the library, AI screening scores
            "titleTr": _short(c.get("title_tr"), 400), "abstractTr": _short(c.get("abstract_tr"), 1200),
            "reasonLinks": [r for r in (_reason(x) for x in c.get("reasons") or []) if r][:5],
            "ai": lens_rows.get(int(c["id"]), []),
        })
    return out


def review_items(registry: Registry, limit: int = _MAX_REVIEW) -> list[dict]:
    from . import gaps as gapmod, translate, translation_audit, trial, updates as upd, versions
    from .squad import store as squad_store

    items: list[dict] = []

    def add(kind: str, label: str, title: str, detail: str = "", ref: int = 0, actions=(), **extra) -> None:
        if len(items) < limit:
            items.append({"kind": kind, "label": label, "title": _short(title, 300), "detail": _short(detail, 300),
                          "id": int(ref), "actions": list(actions), **extra})

    for p in registry.list_papers(status="doi_unverified", limit=limit):
        add("doi", "DOI 待核对", p["title"] or "", p["journal"] or "", p["id"])
    for p in registry.query("SELECT id, title, journal FROM papers WHERE status='done' AND needs_review=1 "
                            "ORDER BY id DESC LIMIT ?", (limit,)):
        labels = [{"slug": r["slug"], "name": r["name_zh"] or r["name_en"] or r["slug"], "axis": r["axis"],
                   "confidence": round(float(r["confidence"] or 0), 2), "suggested": r["status"] == "suggested"}
                  for r in registry.paper_field_rows(p["id"])]
        add("label", "分类置信度低", p["title"] or "", p["journal"] or "", p["id"],
            ("accept", "keep") if any(x["suggested"] for x in labels) else ("keep",), labels=labels)
    for r in registry.pending_fields("open"):
        add("field", "可能的新学科", r["name_zh"] or r["name_en"] or r["slug"], f"{r['n_papers']} 篇论文", r["id"],
            ("establish", "merge", "reject"), papers=int(r["n_papers"]))
    for u in upd.pending(registry):
        add("update", "更新卡待核对", u.get("paper_title") or "", u.get("question") or "", u.get("id") or 0)
    for h in gapmod.new_hits(registry):
        add("gap", "可能回答了缺口", h.get("paper_title") or "", h.get("gap") or "", h["id"], ("answered", "dismissed"))
    for c in versions.checks(registry, open_only=True):
        add("version", "新版本有改动", c.get("title") or "", c.get("question") or "", c["id"], ("checked",))
    for g in translation_audit.flagged(registry):
        add("translation", "译文可能漏译", g.get("title") or "",
            f"第 {translate.page_ranges(g['pages'])} 页可能漏译",
            g["paper_id"], ("patch", "dismissed"))
    for p in trial.stale(registry):
        add("trial", "试读区待决定", p.get("title") or "", f"放进试读区已超过 {trial.STALE_DAYS} 天", p["id"],
            ("keep", "drop"), evidence=trial.evidence_count(registry, p["id"]))
    for r in squad_store.runs(registry):
        if r["pending"]:
            add("squad", "小队提议待确认", r.get("title") or r.get("goal") or f"小队 #{r['id']}",
                f"{r['pending']} 条提议，请在电脑上确认", r["id"])
    return items


def review_total(registry: Registry) -> int:
    from . import gaps as gapmod, translation_audit, trial, updates as upd, versions
    from .squad.store import pending_count as squad_pending

    row = registry.one("SELECT (SELECT count(*) FROM papers WHERE status='doi_unverified') + "
                       "(SELECT count(*) FROM papers WHERE status='done' AND needs_review=1) AS n")
    return (int(row["n"]) if row else 0) + len(registry.pending_fields("open")) + upd.pending_count(registry) \
        + gapmod.new_count(registry) + versions.open_count(registry) + translation_audit.flagged_count(registry) \
        + len(trial.stale(registry)) + squad_pending(registry)


def overview(registry: Registry, actions: bool = False, config=None) -> dict:
    from . import gaps as gapmod, versions

    gapmod.ensure_schema(registry)  # candidates are matched against evidence gaps
    versions.ensure_schema(registry)
    rows = tracking.candidates(registry, "new", _MAX_NEW)
    lenses, lens_rows = _lens_scores(registry, [int(c["id"]) for c in rows], config)
    out = {"v": 1, "newPapers": new_papers(registry, lens_rows=lens_rows), "review": review_items(registry),
           "lenses": lenses, "takeTo": ("library", "trial"), "actions": actions,
           "totals": {"newPapers": int(tracking.counts(registry).get("new", 0)), "review": review_total(registry)}}
    if actions:  # merge targets for new-field candidates
        out["fields"] = [{"slug": f["slug"], "name": f["name_zh"] or f["name_en"] or f["slug"], "axis": f["axis"]}
                         for f in registry.active_fields()]
    return out


def decide(registry: Registry, candidate_id: int, action: str, pipeline=None, dest: str | None = None) -> dict:
    """File a suggestion away; with ``pipeline`` (the share allows actions) also take it in.

    ``dest``: "trial" or "library"; None uses the computer's setting (older phones send none)."""
    if action == "take" and pipeline is not None:
        if dest not in (None, "trial", "library"):
            raise ValueError("invalid destination")
        return _take(pipeline, candidate_id, dest=dest)
    if action not in ("later", "dismissed"):
        raise ValueError("invalid action")
    row = registry.one("SELECT status FROM track_candidates WHERE id=?", (candidate_id,))
    if row is None:
        raise LookupError("candidate")  # pruned on the computer; a queued phone decision has nothing left to do
    if row["status"] not in ("new", "later", "wanted") or (row["status"] == action):
        # Already taken in or turned down on the computer (perhaps while the phone was offline): that stands.
        return {"ok": True, "state": "already", "status": row["status"]}
    tracking.decide(registry, candidate_id, action)
    return {"ok": True}


def _take(pipeline, candidate_id: int, wait: float = 25.0, dest: str | None = None) -> dict:
    """Look for a legal open-access PDF; a slow publisher site finishes in the background."""
    result: dict = {}

    def run():
        try:
            result.update(tracking.take_in(pipeline, candidate_id, dest))
        except ValueError:
            result.update({"ok": False, "error": "not_found"})
        except Exception:  # noqa: BLE001 - network trouble ends in the computer's own log
            result.update({"ok": False, "error": "download_failed"})

    worker = threading.Thread(target=run, daemon=True, name="papermap-mobile-take")
    worker.start()
    worker.join(wait)
    if worker.is_alive():
        return {"ok": True, "state": "working"}
    if not result.get("ok"):
        if result.get("error") == "not_found":
            raise LookupError("candidate")
        return {"ok": False, "state": "failed"}
    where = {"dest": result.get("dest") or ""}
    if result.get("already"):
        return {"ok": True, "state": "already", **where}
    if result.get("downloaded"):
        return {"ok": True, "state": "importing", **where}
    # Without an open-access copy the paper is filed as "PDF missing" (older phones read needs_pdf).
    return {"ok": True, "state": "needs_pdf", "awaiting": bool(result.get("awaiting")), **where}


def act(pipeline, field_tasks, body: dict) -> dict:
    """One review decision from the phone. Same effects as the buttons on the computer's review page."""
    from . import gaps as gapmod, versions

    registry = pipeline.registry
    kind, action, ref = body.get("kind"), body.get("action"), body.get("id")
    if type(ref) is not int or ref <= 0 or not isinstance(kind, str) or not isinstance(action, str):
        raise ValueError("invalid review action")
    allowed = {item["id"]: item["actions"] for item in review_items(registry, limit=10_000) if item["kind"] == kind}
    if action not in allowed.get(ref, ()):
        raise LookupError("review item")  # settled elsewhere already, or not something the phone may decide
    if kind == "label":
        rows = registry.paper_field_rows(ref)
        for r in rows:
            if r["status"] == "suggested":
                pipeline.set_label(ref, r["slug"], "accept" if action == "accept" else "reject")
        registry.update_paper(ref, needs_review=0)
    elif kind == "field":
        if action == "establish":
            if field_tasks is None:
                raise ValueError("not available")
            field_tasks.establish(ref, {"slug": None, "name_zh": None, "name_en": None, "description": None,
                                        "axis": None}, body.get("handbook") is not False)
            return {"ok": True, "state": "working"}
        if action == "merge":
            target = body.get("target")
            if not isinstance(target, str) or registry.field_by_slug(target) is None:
                raise ValueError("invalid target")
            pipeline.merge_pending(ref, target)
        else:
            pipeline.reject_pending(ref)
    elif kind == "gap":
        gapmod.decide_hit(registry, ref, action)
    elif kind == "version":
        versions.decide(registry, ref)
    elif kind == "translation":
        from . import translation_audit

        if action == "patch":
            if body.get("confirm") is not True:
                raise ValueError("需确认使用电脑的翻译服务")
            pipeline.submit_translation(ref, "", reuse=True)
            return {"ok": True, "state": "working"}
        translation_audit.dismiss(registry, [ref])
    elif kind == "trial":
        from . import trial

        if action == "keep":
            trial.keep(pipeline, ref)
        else:
            trial.drop(pipeline, ref)
    registry.log("info", f"Phone: {action} on review item {kind} #{ref}")
    return {"ok": True, "state": "done"}
