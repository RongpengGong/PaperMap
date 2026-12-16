"""Pictures in a meeting: what the researcher pastes, and the figures members post from the library.

Files live in ``<data>/meeting_images/<room>/``; a turn lists its pictures in ``meeting_turns.images``.
Members that can see pictures get the latest ones with their prompt. A member posts a real figure by
naming one of the figures it was offered, so it can never claim a picture that does not exist.
"""

import base64
import hashlib
import json
import re

import pymupdf

from . import figures

MAX_PER_MESSAGE = 4
MAX_BYTES = 14_000_000
MAX_SENT = 4  # pictures that go to a model with one prompt
MAX_POSTED = 2  # figures a member posts in one message
TOKEN = re.compile(r"\[\[figure:\s*(\d+)\s*\]\]")
_PARTIAL = re.compile(r"\[\[f?i?g?u?r?e?:?\s*\d*\s*\]?\]?\s*$")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9-]{2,}")
_COMMON = set("the and for with from that this what which are was were has have can does how why not but figure fig "
              "paper data cell cells using used between into than then use show shows".split())

OFFER = """
可以发论文原图：想让大家看某张图时，在单独一行写 [[figure:编号]]，PaperMap 会把原图发到群里。每次最多 2 张，并说明它支持或不支持什么。
只能用下面列出的编号；没有列出的图不要说已经发了。你看到的是图注，不要描述图注里没有的细节。
可用的图（编号 | 论文 | 图号 | 图注）：
"""


def listed(turn) -> list[dict]:
    raw = turn["images"] if "images" in turn.keys() else ""
    return json.loads(raw) if raw else []


def note(images) -> str:
    """How pictures appear in a transcript."""
    return "（图片：" + "、".join(f"图{i['n']}" + (f" {i['caption']}" if i["caption"] else "") for i in images) + "）"


def refused(exc) -> bool:
    """The service answered that this model takes no pictures."""
    status, reason = getattr(exc, "status_code", None), str(exc)[:1500].lower()
    named = any(w in reason for w in ("image", "vision", "multimodal", "multi-modal", "图片", "图像"))
    return status == 415 or (named and status in (None, 400, 404, 422)) or (
        status in (400, 422) and "content" in reason and "string" in reason)


def shrunk(png: bytes) -> bytes:
    """Small enough for every provider (about 1600 px, 3.5 MB)."""
    pix, edge = pymupdf.Pixmap(png), 1600
    while True:
        scale = edge / max(pix.width, pix.height)
        small = pymupdf.Pixmap(pix, max(1, round(pix.width * scale)), max(1, round(pix.height * scale)), None) if scale < 1 else pix
        data = small.tobytes("png") if scale < 1 else png
        if len(data) < 3_500_000 or edge < 500:
            return data
        edge = int(edge * .75)


class Pictures:
    def __init__(self, config, db, pipeline):
        self.config, self.db, self.pipeline = config, db, pipeline
        with db.transaction() as conn:
            if "images" not in {r["name"] for r in conn.execute("PRAGMA table_info(meeting_turns)")}:
                conn.execute("ALTER TABLE meeting_turns ADD COLUMN images TEXT NOT NULL DEFAULT ''")

    def folder(self, rid):
        return self.config.data_dir / "meeting_images" / str(int(rid))

    def path(self, rid, name):
        path = self.folder(rid) / name
        return path if re.fullmatch(r"[0-9a-f]{20}\.png", name) and path.is_file() else None

    def keep(self, rid, png: bytes) -> str:
        name = hashlib.sha256(png).hexdigest()[:20] + ".png"
        folder = self.folder(rid)
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / name).is_file():
            part = folder / (name + ".part")
            part.write_bytes(png)
            part.replace(folder / name)
        return name

    def decode(self, sent) -> list[bytes]:
        """Pictures of one message, re-encoded as PNG (which also drops camera metadata)."""
        if not isinstance(sent, list) or len(sent) > MAX_PER_MESSAGE:
            raise ValueError(f"一次最多发 {MAX_PER_MESSAGE} 张图片。")
        found = []
        for url in sent:
            m = re.match(r"data:image/(?:png|jpeg);base64,", url) if isinstance(url, str) else None
            if not m or len(url) > MAX_BYTES:
                raise ValueError("图片格式不支持或太大。")
            try:
                pix = pymupdf.Pixmap(base64.b64decode(url[m.end():], validate=True))
                if pix.colorspace is None or pix.colorspace.n != 3:
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                pix.set_dpi(96, 96)
                found.append(pix.tobytes("png"))
            except Exception as exc:  # MuPDF has its own error types
                raise ValueError("这张图片打不开。") from exc
        return found

    def numbered(self, rid, rows) -> list[dict]:
        """Give new pictures the next numbers of this meeting (call it inside the meeting lock)."""
        last = max((i["n"] for t in self.db.query("SELECT images FROM meeting_turns WHERE room=? AND images!=''", (rid,))
                    for i in json.loads(t["images"])), default=0)
        return [dict(n=last + k, file=r["file"], caption=r.get("caption", ""), url=r.get("url", "")) for k, r in enumerate(rows, 1)]

    def recent(self, rid, history) -> list[dict]:
        """The latest pictures in the chat with their bytes, oldest first."""
        rows = [dict(i, who=t["speaker"]) for t in history[-30:] for i in listed(t)][-MAX_SENT:]
        return [dict(r, png=shrunk(p.read_bytes())) for r in rows if (p := self.path(rid, r["file"]))]

    # ------------------------------------------------------------ figures of the library
    def offers(self, room, text) -> list[dict]:
        """Figures a member may post: those of the meeting's papers, and others whose legend fits the talk."""
        figures.ensure_schema(self.db)
        words = []
        for w in _WORD.findall(text):
            if (w := w.casefold()) not in _COMMON and w not in words:
                words.append(w)
        words = words[:24]
        chosen = {int(r["id"]) for r in room["material_refs"] if r.get("kind") == "paper" and str(r.get("id")).isdigit()}
        own, other = [], []
        for r in self.db.query("SELECT f.id,f.paper_id,f.label,f.page,f.legend,p.first_author,p.year FROM figures f "
                               "JOIN papers p ON p.id=f.paper_id WHERE p.status!='ignored' AND coalesce(f.legend,'')!='' ORDER BY f.paper_id,f.page"):
            legend = r["legend"].casefold()
            score = sum(1 for w in words if re.search(r"(?<![a-z0-9])" + re.escape(w), legend))
            if r["paper_id"] in chosen:
                own.append((score, dict(r)))
            elif score >= 2:
                other.append((score, dict(r)))
        pick = lambda rows, n: [r for _, r in sorted(rows, key=lambda x: -x[0])[:n]]  # noqa: E731
        return pick(own, 16) + pick(other, 8)

    @staticmethod
    def caption(row) -> str:
        return " · ".join(x for x in (f"{row['first_author'] or ''} {row['year'] or ''}".strip(), row["label"], f"p.{row['page'] + 1}") if x)

    def offer_text(self, rows) -> str:
        return OFFER + "\n".join(f"{r['id']} | {r['first_author'] or ''} {r['year'] or ''} | {r['label']} | {' '.join(r['legend'].split())[:280]}"
                                 for r in rows) if rows else ""

    def posted(self, rid, text, rows) -> tuple[str, list[dict]]:
        """The message without its picture marks, and the real figures it asked to show."""
        allowed, found = {r["id"]: r for r in rows}, []
        for fid in dict.fromkeys(int(x) for x in TOKEN.findall(text)):
            if fid not in allowed or len(found) == MAX_POSTED:
                continue
            fig = self.db.one(figures.FIGURE_ROWS + " WHERE f.id=?", (fid,))
            pdf = self.pipeline.pdf_for(fig["paper_id"]) if fig else None
            if not pdf:
                continue
            try:
                png = figures.image(pdf, fig, self.config.data_dir / "cache" / "figures").read_bytes()
            except Exception:
                continue  # the PDF changed since the figure was found
            found.append(dict(file=self.keep(rid, png), caption=self.caption(allowed[fid]),
                              url=f"/reader/{fig['paper_id']}?page={fig['page'] + 1}"))
        return re.sub(r"\n{3,}", "\n\n", TOKEN.sub("", text)).strip(), found


def while_writing(text: str) -> str:
    """An answer still being written, without picture marks."""
    return _PARTIAL.sub("", TOKEN.sub("", text))
