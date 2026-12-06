"""Translated titles and abstracts on the new-literature page.

After each tracking run (and when the page finds untranslated candidates), the titles and abstracts of
candidates still waiting for a decision are translated in the background with the default translation
service (free bilibili Index-Translate unless the user chose another). Titles and abstracts are public
metadata, so no paper text leaves the computer. Results are stored on the candidate with a signature of
target language + source text, so a later abstract (or another target language) is translated again.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from . import i18n, tracking
from .registry import Registry

log = logging.getLogger(__name__)

_lock = threading.Lock()
WORKERS = 3
MAX_FAILURES = 4  # stop this round after this many failures in a row (service down)
ACTIVE = ("new", "later", "wanted")


def enabled(config) -> bool:
    return (config.raw.get("tracking") or {}).get("translate", True) is not False


def target(config) -> str | None:
    """Target language, or None when titles are already in it (English)."""
    lang = i18n.translation_target(config)
    return None if lang == "en" else lang


def signature(lang: str, title: str, abstract: str) -> str:
    return hashlib.sha1(f"{lang}\n{title}\n{abstract}".encode()).hexdigest()[:16]


def pending(registry: Registry, lang: str, limit: int = 300) -> list:
    tracking.ensure_schema(registry)
    rows = registry.query(
        f"SELECT id, title, abstract, tr_sig FROM track_candidates WHERE status IN ({','.join('?' * len(ACTIVE))}) "
        "ORDER BY status='new' DESC, score DESC, id DESC LIMIT ?", (*ACTIVE, limit * 3))
    return [r for r in rows if r["tr_sig"] != signature(lang, r["title"], r["abstract"])][:limit]


def running() -> bool:
    return _lock.locked()


def _translate_one(tr, lang: str, title: str, abstract: str) -> tuple[str, str]:
    from .translate import parse_numbered

    if abstract.strip():
        answer, _ = tr.translate_text(f"[1] {title}\n\n[2] {abstract}", lang, [], None, numbered=True)
        parsed = parse_numbered(answer, [1, 2])
        if parsed is not None:
            return parsed[1].strip(), parsed[2].strip()
        title_tr = tr.translate_text(title, lang, [], None)[0].strip()
        return title_tr, tr.translate_text(abstract, lang, [], None)[0].strip()
    return tr.translate_text(title, lang, [], None)[0].strip(), ""


def translate_pending(pipeline, limit: int = 300) -> dict:
    """Translate candidates still waiting for a decision. Safe to call repeatedly."""
    from .translate import Translator, service_by_id

    config, registry = pipeline.config, pipeline.registry
    lang = target(config)
    if not enabled(config) or lang is None:
        return {"ok": True, "done": 0, "skipped": True}
    rows = pending(registry, lang, limit)
    if not rows:
        return {"ok": True, "done": 0}
    service = service_by_id(config, None)
    state = {"done": 0, "failures": 0, "error": ""}
    guard = threading.Lock()

    def work(row) -> None:
        with guard:
            if state["failures"] >= MAX_FAILURES:
                return
        tr = Translator(config, registry, pipeline.llm, service)
        try:
            title_tr, abstract_tr = _translate_one(tr, lang, row["title"], row["abstract"] or "")
        except Exception as exc:  # noqa: BLE001 - one failure never stops the page
            with guard:
                state["failures"] += 1
                state["error"] = str(exc)[:200]
            registry.execute("UPDATE track_candidates SET tr_error=? WHERE id=?", (str(exc)[:300], row["id"]))
            return
        finally:
            tr.http.close()
        if not title_tr:
            return
        registry.execute("UPDATE track_candidates SET title_tr=?, abstract_tr=?, tr_sig=?, tr_error=NULL WHERE id=?",
                         (title_tr, abstract_tr, signature(lang, row["title"], row["abstract"] or ""), row["id"]))
        with guard:
            state["done"] += 1
            state["failures"] = 0

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(work, rows))
    if state["error"]:
        registry.log("warning", f"New-literature titles/abstracts: {state['done']} translated; "
                                f"translation service error: {state['error']}")
    return {"ok": not state["error"], "done": state["done"], "error": state["error"]}


def start(pipeline) -> bool:
    """Translate in the background unless a round is already running. Returns True when started."""
    if not enabled(pipeline.config) or target(pipeline.config) is None:
        return False
    if not _lock.acquire(blocking=False):
        return False

    def run() -> None:
        try:
            translate_pending(pipeline)
        except Exception as exc:  # noqa: BLE001
            log.warning("candidate translation failed: %s", exc)
        finally:
            _lock.release()

    if pipeline.registry.start_worker(run, "candidate-translation"):
        return True
    _lock.release()
    return False


def results(registry: Registry, ids: list[int]) -> dict:
    if not ids:
        return {}
    tracking.ensure_schema(registry)
    rows = registry.query(f"SELECT id, title_tr, abstract_tr FROM track_candidates WHERE id IN ({','.join('?' * len(ids))}) "
                          "AND title_tr != ''", tuple(ids))
    return {r["id"]: {"title": r["title_tr"], "abstract": r["abstract_tr"]} for r in rows}
