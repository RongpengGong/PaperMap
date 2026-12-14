"""Library queries shared by incremental browsing, reference exports and comparisons."""
from __future__ import annotations

from ..registry import Registry

PAGE_SIZE = 80
_COLUMNS = "id, title, first_author, year, journal, status, read_status, starred, trial, created_at"
RECENT_DAYS = 14


def recent_cutoff(days: int = RECENT_DAYS) -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def _filter(registry: Registry, q: str = "", status: str = "", c: str = ""):
    sql, params = ("FROM papers WHERE status = 'ignored'" if status == "ignored"
                   else "FROM papers WHERE status != 'ignored'"), []
    if c == "recent":  # 最近导入: everything that came in lately, wherever it went (library or trial area)
        sql += " AND created_at >= ?"
        params.append(recent_cutoff())
    elif status != "ignored":  # the trial area (试读区) is apart from the library
        sql += " AND trial=1" if c == "trial" else " AND trial=0"
    if c == "none":
        sql += " AND id NOT IN (SELECT paper_id FROM paper_collections)"
    elif c == "star":
        sql += " AND starred=1"
    elif c.startswith("u:"):  # a purpose tag
        sql += " AND id IN (SELECT paper_id FROM paper_purposes WHERE tag=?)"
        params.append(c[2:])
    elif c.isdigit():  # a group shows its own papers and those of its subgroups
        ids = registry.collection_descendants(int(c))
        sql += f" AND id IN (SELECT paper_id FROM paper_collections WHERE collection_id IN ({','.join('?' * len(ids))}))"
        params += ids
    if status == "starred":
        sql += " AND starred=1"
    elif status.startswith("r:"):
        sql += " AND read_status=?"
        params.append(status[2:])
    elif status and status != "ignored":
        sql += " AND status=?"
        params.append(status)
    if q.strip():
        like = f"%{q.strip()}%"
        sql += (" AND (title LIKE ? OR authors_json LIKE ? OR journal LIKE ? OR doi LIKE ? OR first_author LIKE ?"
                " OR tags_json LIKE ?)")
        params += [like] * 6
    return sql, params


def _facets(registry: Registry, q: str, status: str, c: str) -> dict:
    """Count each filter against the current search and collection, before paging."""
    sql, params = _filter(registry, q, "", c)
    grouped = registry.query("SELECT status, read_status, count(*) AS n, sum(starred) AS starred "
                             + sql + " GROUP BY status, read_status", tuple(params))
    counts, reading = {}, {"starred": 0}
    for row in grouped:
        state, progress = row["status"], row["read_status"]
        counts[state] = counts.get(state, 0) + row["n"]
        reading[progress] = reading.get(progress, 0) + row["n"]
        reading["starred"] += row["starred"] or 0
    total = sum(counts.values())
    # Deleted papers are accessible in a separate filter, outside the active library total.
    deleted, params = _filter(registry, q, "ignored", c)
    ignored = registry.one("SELECT count(*) AS n " + deleted, tuple(params))["n"]
    if ignored:
        counts["ignored"] = ignored
    if status == "starred" or status.startswith("r:"):
        matches = reading.get(status.removeprefix("r:"), 0)
    elif status:
        matches = counts.setdefault(status, 0)  # Keep a now-empty filter selected until cleared.
    else:
        matches = total
    return dict(counts=counts, rcounts=reading, scope_total=total, list_total=matches, status=status)


def completed_ids(registry: Registry, collection: str) -> list[int]:
    """Export the entire scope, independently of how far the user has scrolled."""
    sql, params = _filter(registry, status="done", c=collection)
    return [r["id"] for r in registry.query("SELECT id " + sql + " ORDER BY id DESC", tuple(params))]


def library_page(registry: Registry, q: str, status: str, c: str, *, focus: int | None = None,
                 before: int | None = None, after: int | None = None, size: int = PAGE_SIZE) -> dict:
    """Exclusive ID cursors stay stable when a new import arrives between two requests."""
    sql, params = _filter(registry, q, status, c)
    extending = before is not None or after is not None
    facets = {} if extending else _facets(registry, q, status, c)

    def fetch(bounds: str = "", *ids: int, ascending: bool = False):
        order = "ASC" if ascending else "DESC"
        return registry.query(f"SELECT {_COLUMNS} {sql} {bounds} ORDER BY id {order} LIMIT ?",
                              (*params, *ids, size + 1))

    if after is not None:
        batch = fetch("AND id > ?", after, ascending=True)
        rows = batch[:size][::-1]
        newer, older = len(batch) > size, False
    else:
        batch = fetch("AND id < ?", before) if before is not None else fetch()
        newer = False
        # A link from search, notes or a previous session can point beyond the initial batch.
        if focus and len(batch) > size and focus < batch[size - 1]["id"]:
            around = fetch("AND id <= ?", focus)
            if around and around[0]["id"] == focus:
                batch, newer = around, True
        rows, older = batch[:size], len(batch) > size

    labels: dict[int, list] = {}
    for start in range(0, len(rows), 500):
        ids = tuple(r["id"] for r in rows[start:start + 500])
        for r in registry.query(
                "SELECT pf.paper_id, f.name_zh, f.name_en, f.axis FROM paper_fields pf JOIN fields f ON f.id=pf.field_id "
                f"WHERE pf.paper_id IN ({','.join('?' * len(ids))}) AND pf.status='accepted' "
                "ORDER BY pf.is_primary DESC, pf.confidence DESC", ids):
            values = labels.setdefault(r["paper_id"], [])
            if len(values) < 3:
                values.append(r)
    return dict(papers=rows, labels=labels, newer=newer, older=older, extending=extending, list_c=c, **facets)
