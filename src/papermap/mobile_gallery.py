"""Supply the native gallery with revision-bound thumbnails and PDF page coordinates."""
import base64

import pymupdf
from fastapi import HTTPException

from . import figures
from .evidence import document_revision


def integer(body, name, default=0):
    value = body.get(name, default)
    if type(value) is not int or not 0 <= value < 2**31:
        raise ValueError("编号或页码无效。")
    return value


def preview(page, region, edge):
    if region.is_empty or region.is_infinite:
        raise ValueError("无法读取图片区域。")
    scale = min(3, edge / max(region.width, region.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=region, colorspace=pymupdf.csRGB, alpha=False)
    return base64.b64encode(pix.tobytes("jpeg", jpg_quality=82)).decode("ascii")


def respond(body, editable, db, pipeline, gallery_rows, figure_row):
    op = body.get("op")
    if op == "list":
        paper, offset = integer(body, "paper"), integer(body, "offset")
        query, kind = body.get("query", ""), body.get("kind", "")
        if not isinstance(query, str) or not isinstance(kind, str):
            raise ValueError("筛选条件无效。")
        if paper:
            pdf = pipeline.pdf_for(paper)
            if pdf:
                figures.sync(db, paper, pdf)
        matches, refs, counts = gallery_rows(paper, "", kind, query[:240], body.get("main") is True, body.get("refs") is True)
        rows = []
        for f, types in matches[offset:offset+12]:
            region = pymupdf.Rect(*(f[k] for k in ("x0", "y0", "x1", "y1")))
            thumb = ""
            pdf = pipeline.pdf_for(f["paper_id"])
            if pdf:
                try:
                    with pymupdf.open(pdf) as doc:
                        if 0 <= f["page"] < len(doc):
                            page = doc[f["page"]]
                            thumb = preview(page, page.rect & region, 330)
                except (OSError, ValueError, RuntimeError):
                    pass
            rows.append(dict(id=f["id"], paper=f["paper_id"], title=f["title"], label=f["label"], legend=f["legend"] or "",
                             revision=f["revision"], page=f["page"], thumb=thumb, types=types, reference=(f["paper_id"], f["label"]) in refs,
                             note=refs.get((f["paper_id"], f["label"]), "")))
        return dict(rows=rows, referenceEditing=editable, editable=editable, total=len(matches), kinds=[dict(key=k, label=str(label)) for k,label,_ in figures.FIGURE_TYPES if counts.get(k)])
    if op not in ("page", "crop", "reference"):
        raise ValueError("图片操作无效。")
    if op in ("crop", "reference") and not editable:
        raise HTTPException(403, "请在电脑配对设置中开启整理权限。")
    fid = integer(body, "id")
    revision = body.get("revision")
    if not isinstance(revision, str) or not revision:
        raise ValueError("请重新打开图片。")
    fig, pdf = figure_row(fid, revision)
    if op == "reference":
        on, note = body.get("reference"), body.get("note")
        if type(on) is not bool or not isinstance(note, str) or len(note) > figures.MAX_NOTE:
            raise ValueError("参考图备注无效。")
        figures.set_ref(db, fig["paper_id"], fig["label"], on, note)
        return {"ok": True}
    if not pdf:
        raise ValueError("原文 PDF 暂不可用。")
    n = integer(body, "page")
    if op == "crop":
        figures.replace_crop(db, pdf, fig, n, body.get("rect"))
        return {"ok": True}
    with pymupdf.open(pdf) as doc:
        if n >= len(doc):
            raise ValueError("页码无效。")
        page = doc[n]
        bounds = page.rect
        result = dict(width=bounds.width, height=bounds.height, pages=len(doc), page=n, jpeg=preview(page, bounds, 1500))
    if document_revision(pdf) != revision:
        raise ValueError(figures.STALE_FIGURE)
    return result
