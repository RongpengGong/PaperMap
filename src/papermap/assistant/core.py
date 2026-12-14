"""The commands the in-app AI may use to operate PaperMap (CLAUDE.md §21).

Five levels:
- ``read``: looks things up; the result goes back to the model, nothing changes.
- ``open``: navigates the window (a URL); nothing changes.
- ``change``: tidy-up edits. They become an operation sheet the user runs with one click, and every
  step records what it replaced so the whole batch can be undone.
- ``costly``: spends model money, downloads, or has a large effect. Same sheet, but each such step is
  marked and shows its cost; the sheet asks once more before running.
- ``propose``: knowledge (evidence, judgments, gaps, questions). Checked when proposed (a quotation must
  be found verbatim in the PDF) and written only when the user runs the sheet (§16.1).

Settings with secrets, backups, plugins, MCP tokens, phone pairing, emptying the trash, the user's own
notes and the workbench are never reachable from here.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

LEVELS = ("read", "open", "change", "costly", "propose")
MAX_BATCH = 100          # above this a sheet asks once more before running


class CmdError(Exception):
    """A command refused its arguments; the message goes back to the model (or to the user)."""


@dataclass
class Ctx:
    pipeline: Any
    tr: Callable[[str], str] = lambda s: s
    remote: bool = False
    page: dict = field(default_factory=dict)       # path, title, paper_id, selected ids
    batch_id: int = 0

    @property
    def registry(self):
        return self.pipeline.registry

    @property
    def config(self):
        return self.pipeline.config


@dataclass
class Command:
    name: str
    level: str
    doc: str
    run: Callable | None = None        # read: (ctx, args) -> str ; open: (ctx, args) -> dict
    preview: Callable | None = None    # change/costly/propose: (ctx, args) -> dict
    apply: Callable | None = None      # (ctx, args) -> dict {message, undo?}
    undo: Callable | None = None       # (ctx, undo_data) -> str


COMMANDS: dict[str, Command] = {}


def command(name: str, level: str, doc: str, *, preview=None, undo=None):
    """Register a command. For read/open the decorated function is ``run``; otherwise it is ``apply``."""
    assert level in LEVELS

    def deco(fn):
        if level in ("read", "open"):
            COMMANDS[name] = Command(name, level, doc, run=fn)
        else:
            COMMANDS[name] = Command(name, level, doc, preview=preview, apply=fn, undo=undo)
        return fn
    return deco


def catalog(remote: bool = False) -> str:
    """The command list the planner sees, grouped by level."""
    heads = {"read": "READ (run at once, results come back to you)",
             "open": "OPEN (navigate the user's window; put at most one in 'open')",
             "change": "CHANGE (tidy-up; go into 'plan'; the user runs the sheet; undoable)",
             "costly": "COSTLY (spend money / large effect; go into 'plan'; the sheet shows the cost)",
             "propose": "PROPOSE (knowledge; go into 'plan'; written only when the user runs the sheet)"}
    out = []
    for lv in LEVELS:
        if remote and lv not in ("read", "open"):
            continue
        rows = [c for c in COMMANDS.values() if c.level == lv]
        if rows:
            out.append(f"## {heads[lv]}")
            out += [f"- {c.doc}" for c in rows]
    return "\n".join(out)


# ------------------------------------------------------------------ argument helpers
def as_int(args: dict, key: str, default: int | None = None, lo: int = 0, hi: int = 10**9) -> int:
    v = args.get(key, default)
    if isinstance(v, str) and re.fullmatch(r"[A-Za-z]?\d+", v.strip()):
        v = int(re.sub(r"\D", "", v))
    if not isinstance(v, int) or isinstance(v, bool):
        if default is None:
            raise CmdError(f"'{key}' must be a number")
        return default
    return max(lo, min(hi, v))


def as_str(args: dict, key: str, required: bool = True, limit: int = 2000) -> str:
    v = args.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise CmdError(f"'{key}' is required")
        return ""
    if isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v):
        v = ", ".join(str(x).strip() for x in v if str(x).strip())  # models often send keyword lists
    if not isinstance(v, (str, int, float)):
        raise CmdError(f"'{key}' must be text")
    return str(v).strip()[:limit]


def as_bool(args: dict, key: str, default: bool = True) -> bool:
    v = args.get(key, default)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def paper_ids(ctx: Ctx, args: dict, key: str = "paper_ids", *, deleted: bool = False, limit: int = 2000) -> list[int]:
    """Paper ids from the arguments (numbers, "P12", or "selected"/"current" from the page)."""
    raw = args.get(key)
    if raw is None and "paper_id" in args:
        raw = [args["paper_id"]]
    if isinstance(raw, str):
        if raw.strip().lower() in ("selected", "selection"):
            raw = ctx.page.get("selected") or []
        elif raw.strip().lower() in ("current", "this"):
            raw = [ctx.page["paper_id"]] if ctx.page.get("paper_id") else []
        else:
            raw = re.findall(r"\d+", raw)
    if not isinstance(raw, list):
        raise CmdError(f"'{key}' must be a list of paper ids")
    ids: list[int] = []
    for x in raw:
        m = re.search(r"\d+", str(x))
        if m and int(m.group()) not in ids:
            ids.append(int(m.group()))
    if not ids:
        raise CmdError("no papers given")
    if len(ids) > limit:
        raise CmdError(f"too many papers ({len(ids)} > {limit})")
    rows = {r["id"]: r for r in ctx.registry.query(
        f"SELECT id, status FROM papers WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))}
    missing = [i for i in ids if i not in rows]
    if missing:
        raise CmdError(f"unknown paper id(s): {', '.join('P' + str(i) for i in missing[:10])}")
    if not deleted:
        gone = [i for i in ids if rows[i]["status"] == "ignored"]
        if gone:
            raise CmdError(f"in the trash: {', '.join('P' + str(i) for i in gone[:10])}")
    return ids


def who(row) -> str:
    return f"{row['first_author'] or '?'} {row['year'] or ''}".strip()


def paper_line(row, extra: str = "") -> str:
    flags = []
    if row["trial"]:
        flags.append("trial")
    if row["status"] not in ("done",):
        flags.append(row["status"])
    if row["starred"]:
        flags.append("★")
    if row["read_status"] and row["read_status"] != "unread":
        flags.append(row["read_status"])
    tail = f" [{', '.join(flags)}]" if flags else ""
    return f"P{row['id']} · {who(row)} · {row['journal'] or ''} · {(row['title'] or '')[:140]}{tail}{extra}"


def labels(ctx: Ctx, ids: list[int], limit: int = 200) -> list[dict]:
    """Short labels for the sheet's expandable paper list."""
    if not ids:
        return []
    rows = {r["id"]: r for r in ctx.registry.query(
        f"SELECT id, first_author, year, title FROM papers WHERE id IN ({','.join('?' * len(ids[:limit]))})",
        tuple(ids[:limit]))}
    return [{"id": i, "label": f"{who(rows[i])} · {(rows[i]['title'] or '')[:90]}"} for i in ids[:limit] if i in rows]


def dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False)


# Functions only the web layer can build (it holds the squad runner); set when the routes are mounted.
HOOKS: dict[str, Callable] = {}


def estimate(ctx: Ctx, calls: int, prompt_tokens: int = 6000, completion_tokens: int = 1200) -> str:
    """A rough cost line for the sheet, with the main model's own prices (subscriptions count calls)."""
    from ..llm import compute_cost

    try:
        eff = ctx.config.effective_llm()
    except Exception:  # noqa: BLE001
        return ""
    if eff.get("billing") == "subscription":
        return ctx.tr("约 {n} 次订阅调用").replace("{n}", str(calls))
    usd = calls * compute_cost(eff, prompt_tokens, completion_tokens, 0)
    return ctx.tr("约 {n} 次模型调用，预计").replace("{n}", str(calls)) + f" ${usd:.3f}"
