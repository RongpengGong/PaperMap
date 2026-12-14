"""Papers that stopped moving, each with a fix the status page can run (2026-12-14).

- ``processing``: waiting for a card for over an hour although a model is connected.
- ``awaiting``: marked "PDF missing" but a PDF is attached (e.g. a merge on the review page).
- ``copies``: extra managed copies of the same PDF left in ``imported/`` for a paper in the trash.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from .library import _is_within

KINDS = ("processing", "awaiting", "copies")


def _cutoff(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")


def processing(registry, config) -> list[int]:
    if not config.model_ready():
        return []  # waiting for a model is not stuck: the home page says so
    return [r["id"] for r in registry.query(
        "SELECT id FROM papers WHERE status IN ('new','extracting') AND coalesce(updated_at, created_at) < ?",
        (_cutoff(1),))]


def awaiting(registry) -> list[int]:
    out = []
    for r in registry.query("SELECT DISTINCT p.id FROM papers p JOIN files f ON f.paper_id=p.id "
                            "WHERE p.status='awaiting_pdf'"):
        paths = registry.query("SELECT fp.path FROM file_paths fp JOIN files f ON f.id=fp.file_id WHERE f.paper_id=?",
                               (r["id"],))
        if any(Path(p["path"]).exists() for p in paths):
            out.append(r["id"])
    return out


def copies(registry, config) -> list[tuple[int, str]]:
    """(file id, path) of redundant copies: every managed copy of a trashed paper's file but the first."""
    seen: set[int] = set()
    extra: list[tuple[int, str]] = []
    for r in registry.query("SELECT fp.file_id, fp.path FROM file_paths fp JOIN files f ON f.id=fp.file_id "
                            "JOIN papers p ON p.id=f.paper_id WHERE p.status='ignored' ORDER BY fp.file_id, fp.seen_at, fp.path"):
        p = Path(r["path"])
        if not _is_within(p, config.imported_dir) or not p.exists():
            continue
        if r["file_id"] in seen:
            extra.append((r["file_id"], r["path"]))
        seen.add(r["file_id"])
    return extra


def report(registry, config) -> dict:
    c = copies(registry, config)
    return {"processing": processing(registry, config), "awaiting": awaiting(registry),
            "copies": len(c), "copies_mb": sum(Path(p).stat().st_size for _, p in c) / 1048576}


def fix(pipeline, kind: str) -> int:
    reg, cfg = pipeline.registry, pipeline.config
    if kind == "processing":
        ids = processing(reg, cfg)
        for pid in ids:
            reg.update_paper(pid, status="new", status_detail="Restarted from the status page")
            reg.log("info", "Processing restarted from the status page", pid)
        if ids:
            pipeline.process_pending()
        return len(ids)
    if kind == "awaiting":
        ids = awaiting(reg)
        for pid in ids:
            with pipeline._lock:  # noqa: SLF001 - one paper at a time
                pipeline._resume_if_pending(pid)  # noqa: SLF001
        return len(ids)
    if kind == "copies":
        n = 0
        for fid, path in copies(reg, cfg):
            Path(path).unlink(missing_ok=True)
            reg.execute("DELETE FROM file_paths WHERE file_id=? AND path=?", (fid, path))
            n += 1
        if n:
            reg.log("info", f"Removed {n} redundant PDF copies of deleted papers")
        return n
    raise ValueError(kind)
