"""Responsiveness monitor (2026-12-14): finds what makes the window stutter.

In the desktop app pywebview handles every key press in Python, so any Python work that holds the GIL for
long (in any thread) delays typing and scrolling; an ``async`` route that does blocking work delays every
other request, including the page's own polling. Two cheap probes measure both:

- a thread that sleeps ``TICK`` seconds and records how late it woke up (GIL or CPU starvation). On a stall
  it samples the stacks of the other threads, which shows who was holding the interpreter;
- an asyncio task that does the same on the server's event loop and records the requests in flight.

Stalls go to a small in-memory ring (the status page shows a summary) and to ``logs/perf.jsonl``.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
import traceback
from collections import Counter, deque
from pathlib import Path

TICK = 0.025          # seconds between probes
STALL = 0.10          # a wake-up later than this is a stall worth recording
KEEP = 300            # stalls kept in memory
_OWN_FILES = ("perfmon.py", "threading.py", "selectors.py", "queue.py", "socket.py", "ssl.py")

_stalls: deque[dict] = deque(maxlen=KEEP)
_inflight: dict[int, tuple[str, float]] = {}  # id -> (request path, start)
_done: deque[tuple[str, float, float]] = deque(maxlen=50)  # (path, start, end): a blocking handler ends inside the stall
_lock = threading.Lock()
_started = False
_log: Path | None = None
_since = time.time()


def _where(frame) -> str:
    """The innermost frame of our own code (or the innermost at all) as 'file:line func'."""
    stack = traceback.extract_stack(frame, limit=40)
    pick = None
    for fs in reversed(stack):
        name = Path(fs.filename).name
        if name in _OWN_FILES:
            continue
        if pick is None:
            pick = fs
        if "papermap" in fs.filename:
            pick = fs
            break
    if pick is None:
        return "?"
    parts = Path(pick.filename).parts
    short = "/".join(parts[parts.index("papermap"):]) if "papermap" in parts else Path(pick.filename).name
    return f"{short}:{pick.lineno} {pick.name}"


def _busy_threads(skip: int) -> list[str]:
    out = []
    names = {t.ident: t.name for t in threading.enumerate()}
    for ident, frame in sys._current_frames().items():  # noqa: SLF001 - sampling, read-only
        if ident == skip:
            continue
        code = frame.f_code
        # threads blocked waiting (sleep, lock, select, queue) are not the cause
        if code.co_name in ("wait", "sleep", "select", "_wait_for_tstate_lock", "get", "accept", "recv",
                            "recv_into", "read", "poll", "run_forever", "_run_once", "control", "readline"):
            continue
        out.append(f"{names.get(ident, ident)}: {_where(frame)}")
    return out[:6]


def _record(kind: str, late: float, detail: list[str]) -> None:
    item = {"t": time.time(), "kind": kind, "ms": round(late * 1000), "where": detail}
    with _lock:
        _stalls.append(item)
    if _log is not None:
        try:
            with _log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        except OSError:
            pass


def _gil_probe() -> None:
    me = threading.get_ident()
    nxt = time.perf_counter() + TICK
    while True:
        time.sleep(TICK)
        now = time.perf_counter()
        late = now - nxt
        if late > STALL:
            _record("gil", late, _busy_threads(me))
        nxt = time.perf_counter() + TICK


def start(logs_dir: Path | None = None) -> None:
    """Start the thread probe once per process."""
    global _started, _log
    if _started:
        return
    _started = True
    if logs_dir is not None:
        _log = Path(logs_dir) / "perf.jsonl"
        try:  # keep the log small: only the latest run's stalls and the one before
            if _log.exists() and _log.stat().st_size > 2_000_000:
                _log.replace(_log.with_suffix(".old.jsonl"))
        except OSError:
            pass
    threading.Thread(target=_gil_probe, name="perfmon", daemon=True).start()


async def loop_probe() -> None:
    """Run on the server's event loop: how late are its callbacks, and which requests were in flight."""
    loop = asyncio.get_running_loop()
    while True:
        t0 = loop.time()
        await asyncio.sleep(TICK)
        late = loop.time() - t0 - TICK
        if late > STALL:
            now = time.perf_counter()
            began = now - late - TICK
            with _lock:
                busy = [f"{path} ({(now - start) * 1000:.0f} ms)" for path, start in _inflight.values()]
                busy += [f"{path} ({(end - start) * 1000:.0f} ms)" for path, start, end in _done if end >= began]
            _record("loop", late, busy[:6])


def request_started(key: int, path: str) -> None:
    with _lock:
        _inflight[key] = (path, time.perf_counter())


def request_finished(key: int) -> None:
    with _lock:
        item = _inflight.pop(key, None)
        if item is not None:
            _done.append((item[0], item[1], time.perf_counter()))


def summary(window: float = 3600.0) -> dict:
    """Stalls in the last ``window`` seconds: count, worst, and the most frequent places."""
    cut = time.time() - window
    with _lock:
        recent = [s for s in _stalls if s["t"] >= cut]
    places = Counter()
    for s in recent:
        for w in s["where"][:2]:
            places[w.split(": ", 1)[-1] if s["kind"] == "gil" else w.rsplit(" (", 1)[0]] += 1
    return {"count": len(recent), "worst": max((s["ms"] for s in recent), default=0),
            "gil": sum(1 for s in recent if s["kind"] == "gil"),
            "loop": sum(1 for s in recent if s["kind"] == "loop"),
            "top": places.most_common(5), "since": _since, "running": _started}


def recent(n: int = 50) -> list[dict]:
    with _lock:
        return list(_stalls)[-n:]


def reset() -> None:
    with _lock:
        _stalls.clear()
        _done.clear()
