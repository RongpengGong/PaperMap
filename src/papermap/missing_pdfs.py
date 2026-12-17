"""Working through the papers that wait for a PDF (0.2.47).

* ``queue``: the waiting papers, those whose publisher page is known to be free first, each group by how well the
  paper matches the user's screening lenses.
* ``Recheck``: look for a legal open-access copy again. A paper that had none when it was taken in is often in
  PubMed Central a few weeks later. Uses the same lookups as taking a paper in (OpenAlex, PubMed, PMC's open
  bucket) and the same checks as a PDF added by hand; anything doubtful is left for the user.
"""
from __future__ import annotations

import json
import logging
import tempfile
import threading
from pathlib import Path

from . import tracking
from .registry import Registry, now_iso

log = logging.getLogger(__name__)

# Publishers whose articles are all open access: the page gives the PDF to a browser, though often not to a program.
OPEN_PREFIXES = ("10.1101/", "10.64898/", "10.3390/", "10.3389/", "10.1371/", "10.1186/", "10.7554/", "10.34133/",
                 "10.21203/", "10.48550/")
STATE_KEY = "pdf_recheck"


def _rows(registry: Registry) -> list[dict]:
    tracking.ensure_schema(registry)
    return [dict(r) for r in registry.query(
        "SELECT id, doi, title, first_author, year, journal, trial, meta_json, created_at FROM papers "
        "WHERE status='awaiting_pdf' ORDER BY id DESC")]


def queue(registry: Registry) -> dict[str, list[dict]]:
    cands = {r["paper_id"]: r for r in registry.query(
        "SELECT paper_id, id, score, oa_urls_json FROM track_candidates WHERE paper_id IN "
        "(SELECT id FROM papers WHERE status='awaiting_pdf')")}
    ai: dict[int, float] = {}
    if registry.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='track_lens_scores'"):
        ai = {r["candidate_id"]: r["s"] for r in registry.query(
            "SELECT candidate_id, max(score) AS s FROM track_lens_scores GROUP BY candidate_id")}
    groups: dict[str, list[dict]] = {"free": [], "other": []}
    for r in _rows(registry):
        meta = json.loads(r.pop("meta_json") or "{}")
        c = cands.get(r["id"])
        doi = (r["doi"] or "").lower()
        free = doi.startswith(OPEN_PREFIXES) or bool(c and json.loads(c["oa_urls_json"] or "[]"))
        r.update(title_tr=meta.get("title_tr") or "", pmid=meta.get("pmid") or "",
                 landing=meta.get("landing") or (f"https://doi.org/{r['doi']}" if r["doi"] else ""),
                 ai=ai.get(c["id"]) if c else None, score=c["score"] if c else 0)
        groups["free" if free and r["landing"] else "other"].append(r)
    for rows in groups.values():
        rows.sort(key=lambda r: (-(r["ai"] if r["ai"] is not None else 5) - min(r["score"], 25) / 5, -r["id"]))
    return groups


def drop(pipeline, paper_id: int) -> None:
    """The user no longer wants this paper: to the trash (restorable), and not recommended again."""
    from . import trash, trial

    row = pipeline.registry.get_paper(paper_id)
    if row is None or row["status"] != "awaiting_pdf":
        raise ValueError("这篇论文已经有 PDF 了，请到论文页里处理。")
    if row["trial"]:
        trial.drop(pipeline, paper_id)
    else:
        trash.delete_paper(pipeline, paper_id)


def _pubmed_urls(pipeline, rows: list[dict]) -> dict[str, list[str]]:
    """PMID -> open copies PubMed knows of (its records carry the PMC number), many per request."""
    src = tracking.PubMedSource(pipeline.metadata)
    pmids = [str(json.loads(r["meta_json"] or "{}").get("pmid") or "") for r in rows]
    pmids = [p for p in pmids if p.isdigit()]
    out: dict[str, list[str]] = {}
    for i in range(0, len(pmids), 100):
        try:
            xml = src._get("efetch.fcgi", {"db": "pubmed", "id": ",".join(pmids[i:i + 100]), "retmode": "xml"}).text  # noqa: SLF001
            out.update({rec["pmid"]: rec["oa_urls"] for rec in src.parse(xml)})
        except Exception as exc:  # noqa: BLE001 - OpenAlex may still know
            log.warning("PubMed lookup for waiting papers failed: %s", exc)
    return out


def _openalex_urls(pipeline, doi: str) -> list[str]:
    md = pipeline.metadata
    try:
        w = md._get_json(f"{tracking.OpenAlexSource.API}/doi:{doi}", md._openalex_params(), cache=False)  # noqa: SLF001
        return tracking.OpenAlexSource.parse(w)["oa_urls"] if w else []
    except Exception as exc:  # noqa: BLE001 - one paper's lookup must not end the run
        log.info("OpenAlex lookup failed for %s: %s", doi, exc)
        return []


class Recheck:
    """One search at a time per library; the page polls ``status``."""

    def __init__(self, pipeline):
        self.pipeline = pipeline
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.state: dict = {"running": False}

    def status(self) -> dict:
        with self._lock:
            out = {**self.state, "found": list(self.state.get("found", []))}
        if not out["running"] and "checked" not in out:
            try:
                out["last"] = json.loads(tracking._state(self.pipeline.registry, STATE_KEY) or "null")  # noqa: SLF001
            except ValueError:
                out["last"] = None
        return out

    def start(self, wait: bool = False) -> dict:
        rows = _rows(self.pipeline.registry)
        with self._lock:
            if self.state.get("running"):
                return dict(self.state)
            self._stop.clear()
            self.state = {"running": True, "checked": 0, "total": len(rows), "found": [], "phase": "search"}
        if wait:
            self._run(rows)
        else:
            threading.Thread(target=self._run, args=(rows,), name="pdf-recheck", daemon=True).start()
        return self.status()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, rows: list[dict]) -> None:
        reg = self.pipeline.registry
        found: list[int] = []
        try:
            by_pmid = _pubmed_urls(self.pipeline, rows)
            for r in rows:
                if self._stop.is_set():
                    break
                try:
                    if self._one(r, by_pmid):
                        found.append(r["id"])
                        with self._lock:
                            self.state["found"].append({"paper_id": r["id"], "title": r["title"]})
                except Exception as exc:  # noqa: BLE001 - the next paper still gets its turn
                    log.warning("looking for the PDF of paper %s failed: %s", r["id"], exc)
                with self._lock:
                    self.state["checked"] += 1
            with self._lock:
                self.state["phase"] = "cards"
            for pid in found:  # cards one after another, as for any new paper
                try:
                    self.pipeline.process_attached(pid)
                except Exception as exc:  # noqa: BLE001
                    log.warning("card for paper %s failed: %s", pid, exc)
        except Exception:  # noqa: BLE001
            log.exception("looking for free PDFs again failed")
        finally:
            with self._lock:
                self.state["running"] = False
                done = {"at": now_iso(), "checked": self.state["checked"], "found": len(found)}
            try:
                tracking._state(reg, STATE_KEY, json.dumps(done))  # noqa: SLF001
                reg.log("info", f"Looked for free PDFs again: {done['checked']} paper(s) checked, {len(found)} found")
            except Exception:  # noqa: BLE001 - the library may be closing
                pass

    def _one(self, r: dict, by_pmid: dict[str, list[str]]) -> bool:
        from .pipeline import NeedsConfirm

        reg = self.pipeline.registry
        urls: list[str] = list(by_pmid.get(str(json.loads(r["meta_json"] or "{}").get("pmid") or ""), []))
        if r["doi"]:
            urls += [u for u in _openalex_urls(self.pipeline, r["doi"]) if u not in urls]
        if not urls:
            return False
        work = self.pipeline.config.data_dir / "cache"
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work, prefix="pdf-recheck-") as tmp:
            for u in tracking.expand_urls(urls):
                if self._stop.is_set():
                    return False
                path = tracking._download(u, Path(tmp), "paper.pdf", timeout=45)  # noqa: SLF001
                if path is None:
                    continue
                row = reg.get_paper(r["id"])
                if row is None or row["status"] != "awaiting_pdf":
                    return False  # the user settled it meanwhile
                try:
                    self.pipeline.attach_pdf(r["id"], path)
                except (NeedsConfirm, ValueError) as exc:
                    log.info("free copy of paper %s not used: %s", r["id"], exc)
                    continue
                reg.log("info", "A free PDF was found for this waiting paper", r["id"])
                return True
        return False


_RECHECKS: dict[int, Recheck] = {}


def recheck(pipeline) -> Recheck:
    r = _RECHECKS.get(id(pipeline))
    if r is None or r.pipeline is not pipeline:
        r = _RECHECKS[id(pipeline)] = Recheck(pipeline)
    return r
