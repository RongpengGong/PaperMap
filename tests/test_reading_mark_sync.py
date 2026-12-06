import pytest
from fastapi import HTTPException

from papermap.reading_marks import exchange
from .test_desktop_organizing import setup_web


def test_overlapping_offline_edits_merge_and_retries_are_idempotent(config, registry):
    _, web, send = setup_web(config, registry)
    title = "Synthetic reader"
    scope = "doc-fixture"
    def ops(uid, style, start, end, on=True):
        return dict(scope=scope, title=title, ops=[dict(uid=uid, key="p1", value="A😀BCDEF", style=style, start=start, end=end, on=on)])
    bold = ops("a", "bold", 1, 6)
    with pytest.raises(HTTPException):
        exchange(registry, bold, False)
    exchange(registry, bold, True)
    send("reading-marks", **ops("b", "ink:blue", 3, 5))
    send("reading-marks", **ops("c", "bold", 4, 5, False))
    expected = exchange(registry, dict(scope=scope), False)
    assert exchange(registry, bold, True) == expected
    spans = expected["blocks"][0]["spans"]
    assert {(s["start"],s["end"],s["style"]) for s in spans} == {(1,4,"bold"),(5,6,"bold"),(4,5,"off:bold"),(3,5,"ink:blue")}
    bad = ops("bad", "ink:red", 0, 40)
    with pytest.raises(ValueError):
        exchange(registry, dict(bold,ops=ops("d","italic",1,2)["ops"]+bad["ops"]), True)
    assert exchange(registry, dict(scope=scope), False)==expected
    assert title in web.get("/reading-marks").text


def test_reference_and_note_roundtrip(config, registry, tmp_path, monkeypatch):
    from papermap.mobile_gallery import respond
    from .test_figures import figure_pdf
    pipe, web, send = setup_web(config, registry)
    pdf=figure_pdf(tmp_path/"sample.pdf")
    pipe.handle_path(pdf)
    monkeypatch.setattr(pipe,"pdf_for",lambda _:pdf)
    f=web.get("/api/figures/1").json()[0]
    from papermap import figures
    body=dict(op="reference",id=f["id"],revision=f["revision"],reference=True,note="For comparison")
    def figure_row(fid,revision):
        row=registry.one(figures.FIGURE_ROWS+" WHERE f.id=?",(fid,))
        assert row["revision"]==revision
        return row,pdf
    def change(body,edit=True):
        return respond(body,edit,registry,pipe,None,figure_row)
    with pytest.raises(HTTPException):
        change(body,False)
    change(body)
    assert figures.refs(registry)[(1,f["label"])]=="For comparison"
    change(dict(body,note="Revised"));assert figures.refs(registry)[(1,f["label"])]=="Revised"
    change(dict(body,reference=False));assert not figures.refs(registry)
