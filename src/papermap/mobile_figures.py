"""Revision-bound copies of the desktop's numbered main figures for offline paper chat."""
from __future__ import annotations

import base64
import hashlib
import re

import pymupdf


def manifest(registry, paper_id, revision):
    if not registry.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='figures_state'"):
        return []
    rows = registry.query(
        "SELECT f.id,label,page,legend,x0,y0,x1,y1 FROM figures f JOIN figures_state s "
        "ON s.paper_id=f.paper_id WHERE f.paper_id=? AND s.signature=? ORDER BY f.id", (paper_id, revision))
    out = []
    for row in rows:
        match = re.fullmatch(r"Fig(?:ure)?\.?\s*(\d+)([a-z]?)", row["label"].strip(), re.I)
        if not match:
            continue
        coords = tuple(row[k] for k in ("page", "x0", "y0", "x1", "y1"))
        stamp = hashlib.sha256(repr(("crop-v1", revision, *coords)).encode()).hexdigest()
        out.append((int(match[1]), match[2], {"id": row["id"], "label": row["label"], "page": row["page"],
                                              "legend": row["legend"] or "", "asset": stamp}))
    return [r[2] for r in sorted(out, key=lambda r: r[:2])]


def attachment(config, registry, paper_id, revision, figure_id):
    from . import figures, mobile_sync
    pdf = mobile_sync.pdf_path(config, registry, paper_id, revision)
    entry = next((f for f in manifest(registry, paper_id, revision) if f["id"] == figure_id), None)
    if not entry:
        raise LookupError("这张主图不属于当前论文版本。")
    row = registry.one(figures.FIGURE_ROWS + " WHERE f.id=? AND f.paper_id=? AND s.signature=?",
                       (figure_id, paper_id, revision))
    if not row:
        raise LookupError("论文主图已更新。")
    # Use precisely the desktop Figure crop, with bounded dimensions for the phone.
    clip = pymupdf.Rect(*(row[k] for k in ("x0", "y0", "x1", "y1")))
    with pymupdf.open(pdf) as doc:
        page = doc[row["page"]]
        clip &= page.rect
        if clip.is_empty or clip.is_infinite:
            raise ValueError("无效的主图区域。")
        def raster(long_edge):
            scale = min(2.0, long_edge / max(clip.width, clip.height))
            return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip,
                                   colorspace=pymupdf.csRGB, alpha=False)
        full = raster(1900)
        thumb = raster(176)
    mobile_sync.pdf_path(config, registry, paper_id, revision)
    return entry, full, thumb


def download(config, registry, paper_id, revision, figure_id):
    entry, full, thumb = attachment(config, registry, paper_id, revision, figure_id)
    def jpeg(pix):
        return base64.b64encode(pix.tobytes("jpeg", jpg_quality=88)).decode("ascii")
    return {"asset": entry["asset"], "jpeg": jpeg(full), "thumbnail": jpeg(thumb)}
