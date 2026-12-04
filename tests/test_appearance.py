from fastapi.testclient import TestClient

from papermap import themes
from papermap.web.app import create_app
from .test_pipeline import make_pipeline
from .test_web import _token

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


def test_white_mode_and_background_picture(config, registry):
    pipe, _ = make_pipeline(config, registry)
    c = TestClient(create_app(config, registry, pipe), base_url="http://127.0.0.1:8765")
    tok = _token(c)
    assert c.post("/api/appearance", json={"csrf": tok, "mode": "white"}).json()["mode"] == "white"
    page = c.get("/").text
    assert 'data-appearance="white"' in page and "data-bg" not in page
    assert ':root[data-appearance="white"][data-palette]' in themes.css()

    bad = c.post("/api/appearance/background", data={"csrf": tok}, files={"file": ("x.txt", b"hello")}).json()
    assert not bad["ok"]
    ok = c.post("/api/appearance/background", data={"csrf": tok}, files={"file": ("x.png", PNG)}).json()
    assert ok["ok"] and ok["bg"] == "background.png" and ok["bg_v"] == 1
    assert c.get("/theme/background").content == PNG
    assert "--bg-image:url('/theme/background?v=1');--bg-veil:80%" in c.get("/").text
    assert c.post("/api/appearance", json={"csrf": tok, "bg_veil": 500}).json()["bg_veil"] == 95

    gone = c.post("/api/appearance/background", data={"csrf": tok}).json()
    assert gone["bg"] == "" and c.get("/theme/background").status_code == 404
    assert c.post("/api/appearance/background", data={"csrf": "nope"}).status_code in (400, 403)
