"""The user corrects a paper's metadata by hand (title, authors, year, journal, DOI, PMID, abstract, type).

The user's edit has the highest priority (2026-12-14): a field the user changed is locked
(``papers.locked_fields``), so metadata services, a new PDF version or a review step never write
over it again (see ``Registry.update_paper``). The user can unlock a field to let automatic
updates through again.

The paper's folder keeps its name: notes, translations, chats, skill outputs and links in Obsidian
all hang off it. The card's front matter, the paper list, exports and search show the new values.
The card text itself is not rewritten (that costs a model call); when the title changed a lot,
the user is offered a fresh card.
"""
from __future__ import annotations

import json
import re

from rapidfuzz import fuzz

from . import doi as doimod

FIELDS = ("title", "authors", "year", "journal", "doi", "pmid", "abstract", "type")
TYPES = ("journal-article", "review", "posted-content", "proceedings-article", "book-chapter", "dissertation", "other")


class DoiConflict(ValueError):
    """The DOI belongs to another paper in the library (or in the trash)."""

    def __init__(self, message: str, other_id: int, other_title: str):
        super().__init__(message)
        self.other_id = other_id
        self.other_title = other_title


def locked(row) -> list[str]:
    try:
        return [f for f in json.loads(row["locked_fields"] or "[]") if f in FIELDS]
    except (KeyError, IndexError, ValueError, TypeError):
        return []


def _author_names(authors) -> list[str]:
    out = []
    for a in authors or []:
        if isinstance(a, dict):
            name = a.get("name") or " ".join(x for x in (a.get("given"), a.get("family")) if x)
        else:
            name = str(a)
        if name.strip():
            out.append(name.strip())
    return out


def values(row) -> dict:
    """The editable values as the editor shows them."""
    meta = json.loads(row["meta_json"] or "{}")
    authors = meta.get("authors") or json.loads(row["authors_json"] or "[]")
    return {
        "title": row["title"] or meta.get("title") or "",
        "authors": "\n".join(_author_names(authors)),
        "year": str(row["year"] or meta.get("year") or ""),
        "journal": row["journal"] or meta.get("journal") or "",
        "doi": row["doi"] or "",
        "pmid": str(meta.get("pmid") or ""),
        "abstract": row["abstract"] or meta.get("abstract") or "",
        "type": meta.get("type") or "",
    }


def parse_authors(text: str) -> list[dict]:
    """One author per line: "Wei Zhang" or "Zhang, Wei"."""
    out = []
    for line in (text or "").splitlines():
        line = re.sub(r"\s+", " ", line).strip().strip(";")
        if not line:
            continue
        if "," in line:
            family, _, given = line.partition(",")
            family, given = family.strip(), given.strip()
            name = f"{given} {family}".strip()
        else:
            parts = line.split(" ")
            family, given, name = parts[-1], " ".join(parts[:-1]), line
        out.append({"name": name, "family": family, "given": given})
    return out


def lookup(metadata, doi: str) -> dict | None:
    """Fresh values for a DOI (Crossref / OpenAlex), shaped like ``values`` for the side-by-side view."""
    d = doimod.normalize(doi or "")
    if not d:
        raise ValueError("这不是有效的 DOI。")
    meta = metadata.lookup(d)
    if not meta:
        return None
    return {
        "title": meta.get("title") or "",
        "authors": "\n".join(_author_names(meta.get("authors"))),
        "year": str(meta.get("year") or ""),
        "journal": meta.get("journal") or "",
        "doi": d,
        "pmid": str(meta.get("pmid") or ""),
        "abstract": meta.get("abstract") or "",
        "type": meta.get("type") or "",
    }


def _clean(field: str, value) -> str:
    v = "" if value is None else str(value)
    if field in ("title", "journal"):
        return re.sub(r"\s+", " ", v).strip()
    if field == "doi":
        v = v.strip()
        if not v:
            return ""
        d = doimod.normalize(v)
        if not d:
            raise ValueError("这不是有效的 DOI。")
        return d
    if field == "year":
        v = v.strip()
        if v and not re.fullmatch(r"\d{4}", v):
            raise ValueError("年份要写四位数字。")
        return v
    if field == "pmid":
        v = re.sub(r"(?i)^pmid:?\s*", "", v.strip())
        if v and not v.isdigit():
            raise ValueError("PMID 只能是数字。")
        return v
    if field == "type":
        v = v.strip()
        if v and v not in TYPES:
            raise ValueError("不认识这个文献类型。")
        return v
    if field == "authors":
        return "\n".join(_author_names(parse_authors(v)))
    return v.strip()


def save(pipeline, paper_id: int, new: dict) -> dict:
    """Apply the user's edit. Only fields present in ``new`` and different from now are changed and locked.

    Returns ``{"changed": [...], "suggest_recard": bool}``. Raises ValueError (or DoiConflict)."""
    reg = pipeline.registry
    row = reg.get_paper(paper_id)
    if row is None:
        raise ValueError("找不到这篇论文")
    if row["status"] == "ignored":
        raise ValueError("这篇论文在回收站里，请先恢复。")
    now = values(row)
    want = {f: _clean(f, new[f]) for f in FIELDS if f in new}
    changed = [f for f, v in want.items() if v != now[f]]
    if not changed:
        return {"changed": [], "suggest_recard": False}
    if "title" in changed and not want["title"]:
        raise ValueError("题目不能为空。")

    if "doi" in changed and want["doi"]:
        other = reg.paper_by_doi(want["doi"])
        if other is not None and other["id"] != paper_id:
            title = (other["title"] or "")[:80]
            if other["status"] == "ignored":
                raise DoiConflict(f"这个 DOI 属于回收站里的《{title}》。", other["id"], other["title"] or "")
            raise DoiConflict(f"这个 DOI 已经是库里另一篇论文《{title}》的。如果两条是同一篇，请删掉多余的那条。",
                              other["id"], other["title"] or "")

    meta = json.loads(row["meta_json"] or "{}")
    cols: dict = {}
    for f in changed:
        v = want[f]
        if f == "title":
            cols["title"] = v
            meta["title"] = v
        elif f == "authors":
            authors = parse_authors(v)
            cols["authors_json"] = authors
            cols["first_author"] = (authors[0]["family"] if authors else None) or None
            meta["authors"] = authors
        elif f == "year":
            cols["year"] = int(v) if v else None
            meta["year"] = int(v) if v else None
        elif f == "journal":
            cols["journal"] = v or None
            meta["journal"] = v
            meta.pop("journal_abbrev", None)
        elif f == "doi":
            cols["doi"] = v or None
            meta["doi"] = v or None
        elif f == "abstract":
            cols["abstract"] = v or None
            meta["abstract"] = v
        elif f in ("pmid", "type"):
            if v:
                meta[f] = v
            else:
                meta.pop(f, None)
    locks = sorted(set(locked(row)) | set(changed))
    cols.update(meta_json=meta, locked_fields=json.dumps(locks))
    reg.update_paper(paper_id, _user=True, **cols)

    if "doi" in changed:
        old = doimod.normalize(row["doi"] or "")
        if old:  # a wrong DOI must not match future PDFs to this paper
            reg.execute("DELETE FROM paper_dois WHERE paper_id=? AND doi=?", (paper_id, old))
        if want["doi"]:
            kind = "preprint" if (want.get("type") or meta.get("type")) == "posted-content" else "published"
            reg.add_doi(paper_id, want["doi"], kind)
    if "type" in changed and want["type"] in ("posted-content", "journal-article") and row["doi"]:
        reg.execute("UPDATE paper_dois SET kind=? WHERE paper_id=? AND doi=?",
                    ("preprint" if want["type"] == "posted-content" else "published", paper_id,
                     doimod.normalize(cols.get("doi") or row["doi"])))

    reg.log("info", "Metadata edited by the user: " + ", ".join(changed), paper_id)
    pipeline._refresh_card(paper_id)  # noqa: SLF001 - front matter, links
    try:
        pipeline.reindex(paper_id, force=True)
    except Exception:  # noqa: BLE001 - the search index catches up on the next maintenance pass
        pass
    suggest = bool(row["card_json"]) and "title" in changed and \
        fuzz.token_sort_ratio((row["title"] or "").lower(), want["title"].lower()) < 80
    return {"changed": changed, "suggest_recard": suggest}


def unlock(registry, paper_id: int, field: str) -> list[str]:
    row = registry.get_paper(paper_id)
    if row is None or field not in FIELDS:
        raise ValueError("找不到这项")
    locks = [f for f in locked(row) if f != field]
    registry.update_paper(paper_id, _user=True, locked_fields=json.dumps(locks))
    registry.log("info", f"Metadata field unlocked by the user: {field}", paper_id)
    return locks
