from fastapi import HTTPException
import pytest

from papermap import mobile_library
from papermap.mobile_gallery import respond
from .test_desktop_organizing import setup_web
from .test_figures import figure_pdf


def test_native_documents_and_gallery_use_desktop_records(config, registry, tmp_path, monkeypatch):
    pipe, web, _ = setup_web(config, registry)
    first, second = [
        mobile_library.organize(pipe, "fields", dict(op="create", name=title, axis="topic"))["items"]
        for title in ("Source QA", "Target QA")
    ]
    source = next(x["key"] for x in first if x["label"] == "Source QA")
    target = next(x["key"] for x in second if x["label"] == "Target QA")
    source_file = config.knowledge_dir / "fields" / (source + ".md")
    source_file.write_text("# Source QA\n\n## Evidence\n\n**Measurement**", encoding="utf-8")
    page = mobile_library.page(config, registry, dict(section="/fields", key=source))
    assert any(s["style"] == "bold" for row in page["rows"] for b in row.get("blocks", []) for s in b["spans"])
    mobile_library.organize(pipe, "fields", dict(op="merge", source=source, target=target))
    mobile_library.organize(pipe, "fields", dict(op="undo", source=source, target=target))
    book = mobile_library.organize(pipe, "handbooks", dict(op="create", name="Notebook", field=target))
    slug = next(x["key"] for x in book["items"] if x["label"] == "Notebook")
    mobile_library.organize(pipe, "handbooks", dict(op="link", source=slug, field=source))
    assert registry.one("SELECT field FROM handbook_fields WHERE slug=?", (slug,))[0] == source

    pdf = figure_pdf(tmp_path / "figure.pdf")
    pipe.handle_path(pdf)
    monkeypatch.setattr(pipe, "pdf_for", lambda _: pdf)
    f = web.get("/api/figures/1").json()[0]
    params = dict(id=f["id"], revision=f["revision"], page=0, rect=[30, 30, 165, 165])
    def gallery(op, editable):
        return respond(dict(op=op, **params), editable, registry, pipe, None, lambda *_: (dict(**f, paper_id=1), pdf))
    assert gallery("page", False)["pages"] == 1
    with pytest.raises(HTTPException) as exc:
        gallery("crop", False)
    assert exc.value.status_code == 403
    assert gallery("crop", True)["ok"]
    row, = web.get("/api/figures/1").json()
    assert row["id"] == f["id"] and row["rect"] == params["rect"]
