"""Operation sheets (one per AI instruction that changes something), their undo, saved instructions and
automatic rules."""
from __future__ import annotations

import json
import logging
import threading

from ..registry import Registry, now_iso
from .core import COMMANDS, MAX_BATCH, CmdError, Ctx, dumps

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_batches (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, store TEXT NOT NULL DEFAULT '', request TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '', steps_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    results_json TEXT, applied_at TEXT, undone_at TEXT, source TEXT NOT NULL DEFAULT 'chat',
    preview_only INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ai_saved (
    id INTEGER PRIMARY KEY, label TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_rules (
    id INTEGER PRIMARY KEY, label TEXT NOT NULL, cond_json TEXT NOT NULL, steps_json TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, runs INTEGER NOT NULL DEFAULT 0, last_run TEXT
);
"""
_lock = threading.Lock()
RULE_COMMANDS = ("set_star", "set_read_status", "set_purpose", "group_papers", "project_papers")


def ensure_schema(registry: Registry) -> None:
    with registry._lock:  # noqa: SLF001
        registry.conn.executescript(SCHEMA)
        registry.conn.commit()


def _row(r) -> dict:
    d = dict(r)
    d["steps"] = json.loads(d.pop("steps_json") or "[]")
    d["results"] = json.loads(d.pop("results_json") or "null")
    return d


def get(registry: Registry, bid: int) -> dict | None:
    ensure_schema(registry)
    r = registry.one("SELECT * FROM ai_batches WHERE id=?", (bid,))
    return _row(r) if r else None


def history(registry: Registry, limit: int = 100) -> list[dict]:
    ensure_schema(registry)
    return [_row(r) for r in registry.query("SELECT * FROM ai_batches ORDER BY id DESC LIMIT ?", (limit,))]


# ------------------------------------------------------------------ making a sheet
def make(ctx: Ctx, request: str, steps: list[dict], summary: str = "", *, store: str = "", source: str = "chat",
         preview_only: bool = False) -> tuple[dict | None, list[str]]:
    """Check every step and freeze its arguments. Returns (sheet, problems); with problems nothing is saved,
    so the planner can correct itself."""
    ensure_schema(ctx.registry)
    out, problems = [], []
    for i, st in enumerate(steps[:20]):
        name = st.get("cmd") if isinstance(st, dict) else None
        cmd = COMMANDS.get(name or "")
        if cmd is None or cmd.level in ("read", "open"):
            problems.append(f"step {i + 1}: '{name}' is not a change command")
            continue
        if ctx.remote:
            problems.append("changes cannot be made from the phone")
            break
        args = dict(st.get("args") or {}) if isinstance(st.get("args"), dict) else {}
        try:
            pv = cmd.preview(ctx, args)
        except CmdError as exc:
            problems.append(f"step {i + 1} ({name}): {exc}")
            continue
        except (ValueError, LookupError) as exc:
            problems.append(f"step {i + 1} ({name}): {exc}")
            continue
        out.append({"cmd": name, "args": args, "level": cmd.level, "preview": pv, "undoable": cmd.undo is not None})
    if problems:
        return None, problems
    if not out:
        return None, ["the plan has no steps"]
    big = sum(s["preview"].get("count", 0) for s in out) > MAX_BATCH
    confirm = big or any(s["level"] == "costly" or s["preview"].get("confirm") for s in out)
    cur = ctx.registry.execute(
        "INSERT INTO ai_batches(created_at, store, request, summary, steps_json, status, source, preview_only) VALUES (?,?,?,?,?,?,?,?)",
        (now_iso(), store, request[:4000], summary[:2000], dumps(out), "pending", source, 1 if preview_only else 0))
    sheet = get(ctx.registry, int(cur.lastrowid))
    sheet["confirm"] = confirm
    sheet["big"] = big
    return sheet, []


# ------------------------------------------------------------------ running and undoing
def run(ctx: Ctx, bid: int, skip: set[int] | None = None) -> dict:
    with _lock:
        b = get(ctx.registry, bid)
        if b is None:
            raise CmdError("no such operation sheet")
        if b["status"] != "pending":
            raise CmdError("this sheet was already handled")
        if b["preview_only"]:
            raise CmdError("this sheet is a preview only")
        ctx.registry.execute("UPDATE ai_batches SET status='running' WHERE id=?", (bid,))
    ctx.batch_id = bid
    results = []
    for i, st in enumerate(b["steps"]):
        if skip and i in skip:
            results.append({"ok": True, "skipped_step": True})
            continue
        cmd = COMMANDS.get(st["cmd"])
        try:
            r = cmd.apply(ctx, dict(st["args"])) or {}
            results.append({"ok": True, **{k: v for k, v in r.items()}})
            ctx.registry.log("info", f"AI 操作（按你的指令）：{st['preview'].get('title', st['cmd'])}"
                             + (f" · {r.get('done')}" if r.get("done") is not None else ""))
        except Exception as exc:  # noqa: BLE001 - one failed step does not stop the rest
            log.exception("assistant step %s failed", st["cmd"])
            results.append({"ok": False, "message": str(exc)[:400]})
    ok = all(r.get("ok") for r in results)
    status = "done" if ok else ("partial" if any(r.get("ok") and not r.get("skipped_step") for r in results) else "failed")
    ctx.registry.execute("UPDATE ai_batches SET status=?, results_json=?, applied_at=? WHERE id=?",
                         (status, dumps(results), now_iso(), bid))
    return get(ctx.registry, bid)


def cancel(registry: Registry, bid: int) -> None:
    registry.execute("UPDATE ai_batches SET status='cancelled' WHERE id=? AND status='pending'", (bid,))


def undo(ctx: Ctx, bid: int) -> dict:
    with _lock:
        b = get(ctx.registry, bid)
        if b is None or b["status"] not in ("done", "partial"):
            raise CmdError("this sheet cannot be undone")
        ctx.registry.execute("UPDATE ai_batches SET status='undoing' WHERE id=?", (bid,))
    results = b["results"] or []
    notes = []
    for i in reversed(range(len(b["steps"]))):
        st, r = b["steps"][i], (results[i] if i < len(results) else {})
        cmd = COMMANDS.get(st["cmd"])
        if not r.get("ok") or r.get("skipped_step") or r.get("undone"):
            continue
        if cmd.undo is None or r.get("undo") is None:
            notes.append(st["preview"].get("title", st["cmd"]))
            continue
        try:
            cmd.undo(ctx, r["undo"])
            r["undone"] = True
        except Exception as exc:  # noqa: BLE001
            log.exception("undo of %s failed", st["cmd"])
            notes.append(f"{st['preview'].get('title', st['cmd'])}: {exc}")
    ctx.registry.execute("UPDATE ai_batches SET status='undone', results_json=?, undone_at=? WHERE id=?",
                         (dumps(results), now_iso(), bid))
    ctx.registry.log("info", f"AI 操作已撤销：#{bid} {b['summary'][:80]}")
    out = get(ctx.registry, bid)
    out["not_undone"] = notes
    return out


def describe_recent(ctx: Ctx, limit: int = 6) -> str:
    rows = history(ctx.registry, limit)
    return "\n".join(f"sheet #{b['id']} · {b['status']} · {b['request'][:100]} · steps: "
                     + "; ".join(f"{s['cmd']}({dumps({k: v for k, v in s['args'].items() if k != 'paper_ids'})[:160]}"
                                 f"{', ' + str(len(s['args'].get('paper_ids') or [])) + ' papers' if s['args'].get('paper_ids') else ''})"
                                 for s in b["steps"]) for b in rows) or "No sheets yet."


# ------------------------------------------------------------------ saved instructions
def saved(registry: Registry) -> list[dict]:
    ensure_schema(registry)
    return [dict(r) for r in registry.query("SELECT * FROM ai_saved ORDER BY id")]


def describe_extras(ctx: Ctx, kind: str) -> str:
    if kind == "saved":
        return "\n".join(f"saved {s['id']} · {s['label']}: {s['text'][:200]}" for s in saved(ctx.registry)) or "None."
    return "\n".join(f"rule {r['id']} · {'on' if r['enabled'] else 'off'} · {r['label']} · when {r['cond_json']} · "
                     f"{r['steps_json'][:200]}" for r in rules(ctx.registry)) or "None."


# ------------------------------------------------------------------ automatic rules (run when a paper is imported)
def rules(registry: Registry) -> list[dict]:
    ensure_schema(registry)
    return [dict(r) for r in registry.query("SELECT * FROM ai_rules ORDER BY id")]


def check_rule(ctx: Ctx, cond: dict, steps: list[dict]) -> list[str]:
    problems = []
    if not isinstance(cond, dict) or not cond:
        problems.append("'when' needs at least one of field, keyword, journal, purpose_hint")
    else:
        for k in cond:
            if k not in ("field", "keyword", "journal"):
                problems.append(f"unknown condition '{k}' (field, keyword, journal)")
        if cond.get("field") and ctx.registry.field_by_slug(str(cond["field"])) is None:
            problems.append(f"no field '{cond['field']}'")
    if not steps:
        problems.append("a rule needs at least one step")
    for s in steps:
        if s.get("cmd") not in RULE_COMMANDS:
            problems.append(f"'{s.get('cmd')}' cannot run automatically (allowed: {', '.join(RULE_COMMANDS)})")
    return problems


def matches(registry: Registry, cond: dict, pid: int) -> bool:
    p = registry.get_paper(pid)
    if p is None or p["status"] != "done" or p["trial"]:
        return False
    if cond.get("field"):
        if not any(r["slug"] == cond["field"] and r["status"] != "rejected" for r in registry.paper_field_rows(pid)):
            return False
    if cond.get("keyword"):
        text = " ".join(str(p[k] or "") for k in ("title", "abstract")).lower()
        if str(cond["keyword"]).lower() not in text:
            return False
    if cond.get("journal") and str(cond["journal"]).lower() not in (p["journal"] or "").lower():
        return False
    return True


def on_new_paper(pipeline, pid: int, tr=lambda s: s) -> list[int]:
    """Apply every enabled rule that matches a newly processed library paper; each run is an undoable sheet."""
    reg = pipeline.registry
    try:
        active = [r for r in rules(reg) if r["enabled"]]
    except Exception:  # noqa: BLE001
        return []
    done = []
    for r in active:
        cond, steps = json.loads(r["cond_json"]), json.loads(r["steps_json"])
        if not matches(reg, cond, pid):
            continue
        ctx = Ctx(pipeline, tr)
        sheet, problems = make(ctx, f"rule {r['id']}: {r['label']}",
                               [{"cmd": s["cmd"], "args": {**s.get("args", {}), "paper_ids": [pid]}} for s in steps],
                               r["label"], source="rule")
        if sheet is None:
            reg.log("warning", f"Automatic rule '{r['label']}' skipped: {'; '.join(problems)[:300]}", pid)
            continue
        run(ctx, sheet["id"])
        reg.execute("UPDATE ai_rules SET runs=runs+1, last_run=? WHERE id=?", (now_iso(), r["id"]))
        done.append(sheet["id"])
    return done
