"""Figures the AI draws in its answers.

The model writes a fenced block ```figure with a small JSON description; PaperMap draws it here as SVG.
Nothing from the model reaches the page as markup: every number is parsed, every colour is checked
against a palette or a hex pattern, every text is escaped. Two kinds:

* chart   - lines, scatter, bars, areas and forest-style intervals on x/y axes, with reference lines and notes
* diagram - boxes on a grid joined by arrows (activates / inhibits / plain / dashed / both ways)
"""
from __future__ import annotations

import html
import json
import math
import re

KINDS = ("chart", "diagram")
FENCE = re.compile(r"^```[ \t]*(figure|chart|diagram)[ \t]*\n(.*?)\n```[ \t]*$", re.S | re.M | re.I)

PALETTE = {
    "teal": "#0f9488", "red": "#dc2626", "blue": "#2563eb", "orange": "#ea8c1e", "purple": "#7c3aed",
    "green": "#16a34a", "gold": "#ca8a04", "pink": "#db2777", "brown": "#92400e", "gray": "#64748b",
    "grey": "#64748b", "black": "#1f2937", "navy": "#1e3a8a", "cyan": "#0891b2",
}
CYCLE = ("teal", "red", "blue", "orange", "purple", "green", "gold", "pink")
HEX = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?")

MAX_SERIES, MAX_POINTS, MAX_NODES, MAX_EDGES, MAX_TEXT = 12, 400, 40, 80, 160

GUIDE = """
Figures: when a picture makes an idea clearly easier to grasp (a hypothesis, a mechanism or pathway, a trend,
an interaction, a comparison of numbers), you may add up to 2 figures. Do not draw one when text is enough.
Write each as a fenced code block whose info string is `figure`, containing ONLY JSON. PaperMap draws it.
Chart: {"type":"chart","title":"…","x":{"label":"…","min":0,"max":10,"ticks":false},"y":{"label":"…"},
 "series":[{"type":"line|scatter|bar|area","name":"…","color":"teal","points":[[0,1],[10,9]],"dash":false}],
 "lines":[{"y":5,"dash":true,"label":"…"}],"notes":[{"x":3,"y":5,"text":"…","box":true}],
 "caption":"…","hypothetical":true}
 - bars: points like [["Group A",3.2],["Group B",5.1]]; several bar series are grouped.
 - forest plot: {"type":"forest","name":"…","points":[["Study 2021",1.4,1.1,1.8]]} (label, estimate, low, high),
   with "lines":[{"x":1,"dash":true}] as the null line.
 - "ticks":false hides axis numbers for conceptual sketches; a named line gets its name written at its end.
Diagram: {"type":"diagram","title":"…","nodes":[{"id":"a","text":"ROBO1","row":0,"col":0,"color":"teal"}],
 "edges":[{"from":"a","to":"b","kind":"activates|inhibits|line|dashed|both","label":"…"}],"caption":"…"}
Colours: teal red blue orange purple green gold pink gray navy cyan, or #hex.
Honesty: numbers taken from the papers must be cited in the caption (page or Author Year). Numbers you made up to
illustrate an idea must have "hypothetical": true and the caption must say they are illustrative. Never draw invented
values as if they were measured.
Formulas: $$…$$ on its own line for display, \\(…\\) inline (LaTeX subset: ^ _ \\frac \\sqrt Greek letters).
""".strip()


class FigureError(ValueError):
    pass


# ---------------------------------------------------------------- helpers
def esc(s) -> str:
    return html.escape(str(s), quote=True)


def text_of(v, limit: int = MAX_TEXT) -> str:
    if v is None:
        return ""
    s = re.sub(r"\s+", " ", str(v) if not isinstance(v, (list, dict)) else "").strip()
    return s[:limit]


def num(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        try:
            f = float(v.strip().replace("−", "-"))
        except ValueError:
            return None
    else:
        return None
    return f if math.isfinite(f) else None


def colour(v, i: int = 0) -> str:
    if isinstance(v, str):
        s = v.strip()
        if s.lower() in PALETTE:
            return PALETTE[s.lower()]
        if HEX.fullmatch(s):
            return s
    return PALETTE[CYCLE[i % len(CYCLE)]]


def width_of(s: str, size: float) -> float:
    w = 0.0
    for ch in s:
        o = ord(ch)
        if o >= 0x2E80 or 0xFF00 <= o <= 0xFFEF:
            w += 1.0
        elif ch.isupper() or ch in "MW@%":
            w += 0.68
        elif ch in "ilj.,;:|!'' ":
            w += 0.3
        else:
            w += 0.56
    return w * size


def wrap(s: str, size: float, max_w: float) -> list[str]:
    out = []
    for para in str(s).split("\n"):
        line = ""
        tokens = re.findall(r"[⺀-￯]|[^\s⺀-￯]+|\s+", para)
        for tok in tokens:
            if width_of(line + tok, size) > max_w and line.strip():
                out.append(line.strip())
                line = tok.lstrip()
            else:
                line += tok
        out.append(line.strip())
    return [ln for ln in out if ln] or [""]


def nice_ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    if hi <= lo:
        return [lo]
    raw = (hi - lo) / max(1, n)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.ceil(lo / step - 1e-9) * step
    ticks, v = [], start
    while v <= hi + step * 1e-6 and len(ticks) < 12:
        ticks.append(round(v, 10))
        v += step
    return ticks


def fmt(v: float) -> str:
    if abs(v) >= 1e5 or (v and abs(v) < 1e-3):
        return f"{v:.2g}"
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def tspans(lines: list[str], x: float, size: float, lh: float = 1.25) -> str:
    return "".join(f'<tspan x="{x:.1f}" dy="{0 if i == 0 else size * lh:.1f}">{esc(t)}</tspan>'
                   for i, t in enumerate(lines))


# ---------------------------------------------------------------- parsing
def parse(source: str) -> dict:
    src = (source or "").strip()
    if not src:
        raise FigureError("empty")
    if len(src) > 60000:
        raise FigureError("too large")
    src = re.sub(r",\s*([}\]])", r"\1", src)  # trailing commas, a common slip
    try:
        spec = json.loads(src)
    except json.JSONDecodeError as e:
        raise FigureError(f"JSON: {e.msg} (line {e.lineno})") from None
    if not isinstance(spec, dict):
        raise FigureError("not an object")
    kind = str(spec.get("type") or "").lower()
    if kind not in KINDS:
        kind = "diagram" if spec.get("nodes") else "chart"
    spec["type"] = kind
    return spec


# ---------------------------------------------------------------- chart
def _points(s: dict, i: int):
    pts = s.get("points") if isinstance(s.get("points"), list) else []
    return pts[:MAX_POINTS]


def chart_svg(spec: dict) -> tuple[str, int, int]:
    series = [s for s in (spec.get("series") or []) if isinstance(s, dict)][:MAX_SERIES]
    if not series:
        raise FigureError("no series")
    xa = spec.get("x") if isinstance(spec.get("x"), dict) else {}
    ya = spec.get("y") if isinstance(spec.get("y"), dict) else {}
    forest = any(str(s.get("type", "")).lower() == "forest" for s in series)
    bars = [s for s in series if str(s.get("type", "")).lower() == "bar"]

    # categories (bars: along x; forest: along y)
    cats: list[str] = []
    for s in series:
        t = str(s.get("type", "line")).lower()
        if t in ("bar", "forest"):
            for p in _points(s, 0):
                if isinstance(p, (list, tuple)) and p:
                    c = text_of(p[0], 60)
                    if c and c not in cats:
                        cats.append(c)
    if isinstance(xa.get("categories"), list) and not forest:
        cats = [text_of(c, 60) for c in xa["categories"]][:60] or cats

    # numeric extent
    xs, ys = [], []
    for s in series:
        t = str(s.get("type", "line")).lower()
        for p in _points(s, 0):
            if not isinstance(p, (list, tuple)):
                continue
            if t == "forest":
                for v in p[1:4]:
                    if num(v) is not None:
                        xs.append(num(v))
            elif t == "bar":
                if len(p) > 1 and num(p[1]) is not None:
                    ys.append(num(p[1]))
            elif len(p) > 1 and num(p[0]) is not None and num(p[1]) is not None:
                xs.append(num(p[0]))
                ys.append(num(p[1]))
    for ln in spec.get("lines") or []:
        if isinstance(ln, dict):
            if num(ln.get("x")) is not None:
                xs.append(num(ln["x"]))
            if num(ln.get("y")) is not None:
                ys.append(num(ln["y"]))
    if bars:
        ys.append(0.0)

    def extent(vals, axis, pad=0.06):
        lo, hi = num(axis.get("min")), num(axis.get("max"))
        if vals:
            dlo, dhi = min(vals), max(vals)
        else:
            dlo, dhi = 0.0, 1.0
        if dhi == dlo:
            dlo, dhi = dlo - 1, dhi + 1
        span = dhi - dlo
        lo = lo if lo is not None else dlo - span * pad
        hi = hi if hi is not None else dhi + span * pad
        if bars and axis is ya and lo > 0 and num(axis.get("min")) is None:
            lo = 0.0
        if hi <= lo:
            hi = lo + 1
        return lo, hi

    W, H = 540, 380
    title = text_of(spec.get("title"))
    top = 46 if title else 24
    xlabel, ylabel = text_of(xa.get("label"), 80), text_of(ya.get("label"), 80)
    show_xt = xa.get("ticks", True) is not False
    show_yt = ya.get("ticks", True) is not False
    left = 26 + (22 if ylabel else 0) + (40 if show_yt and not forest else 0)
    if forest:
        left = 26 + min(220, max((width_of(c, 12) for c in cats), default=40)) + 12
    bottom = 30 + (24 if xlabel else 0) + (8 if show_xt else 0)
    if bars and cats:
        longest = max(width_of(c, 12) for c in cats)
        band = (W - left - 24) / max(1, len(cats))
        if longest > band:
            bottom += 14
    right = 24
    # room for end labels on named lines
    for s in series:
        if str(s.get("type", "line")).lower() == "line" and text_of(s.get("name")) and s.get("label", "end") == "end":
            right = max(right, 24)
    pw, ph = W - left - right, H - top - bottom
    if pw < 120 or ph < 100:
        raise FigureError("too crowded")

    if forest:
        x0, x1 = extent(xs, xa)
        sx = lambda v: left + (v - x0) / (x1 - x0) * pw  # noqa: E731
        band = ph / max(1, len(cats))
        cy = lambda c: top + band * (cats.index(c) + 0.5)  # noqa: E731
        sy = None
    else:
        x0, x1 = (0.0, float(len(cats))) if (bars and cats) else extent(xs, xa)
        y0, y1 = extent(ys, ya)
        sx = lambda v: left + (v - x0) / (x1 - x0) * pw  # noqa: E731
        sy = lambda v: top + ph - (v - y0) / (y1 - y0) * ph  # noqa: E731

    out = []
    clip = f'<clipPath id="CLIP"><rect x="{left}" y="{top}" width="{pw}" height="{ph}"/></clipPath>'
    out.append(f"<defs>{clip}</defs>")
    axis = 'stroke="currentColor" stroke-opacity=".55" stroke-width="1.5"'
    out.append(f'<line x1="{left}" y1="{top + ph}" x2="{left + pw}" y2="{top + ph}" {axis}/>')
    out.append(f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + ph}" {axis}/>')
    tick_text = 'font-size="13" fill="currentColor" fill-opacity=".7"'

    if forest:
        if show_xt:
            for v in nice_ticks(x0, x1):
                X = sx(v)
                out.append(f'<line x1="{X:.1f}" y1="{top + ph}" x2="{X:.1f}" y2="{top + ph + 5}" {axis}/>')
                out.append(f'<text x="{X:.1f}" y="{top + ph + 19}" text-anchor="middle" {tick_text}>{esc(fmt(v))}</text>')
        for c in cats:
            out.append(f'<text x="{left - 10}" y="{cy(c) + 4:.1f}" text-anchor="end" font-size="12" '
                       f'fill="currentColor">{esc(c)}</text>')
    else:
        if bars and cats:
            band = pw / len(cats)
            for i, c in enumerate(cats):
                X = left + band * (i + 0.5)
                lines = wrap(c, 12, band - 6)[:2]
                out.append(f'<text x="{X:.1f}" y="{top + ph + 18}" text-anchor="middle" font-size="12" '
                           f'fill="currentColor">{tspans(lines, X, 12)}</text>')
        elif show_xt:
            for v in nice_ticks(x0, x1):
                X = sx(v)
                out.append(f'<line x1="{X:.1f}" y1="{top + ph}" x2="{X:.1f}" y2="{top + ph + 5}" {axis}/>')
                out.append(f'<text x="{X:.1f}" y="{top + ph + 19}" text-anchor="middle" {tick_text}>{esc(fmt(v))}</text>')
        if show_yt:
            for v in nice_ticks(y0, y1):
                Y = sy(v)
                out.append(f'<line x1="{left - 5}" y1="{Y:.1f}" x2="{left}" y2="{Y:.1f}" {axis}/>')
                out.append(f'<line x1="{left}" y1="{Y:.1f}" x2="{left + pw}" y2="{Y:.1f}" stroke="currentColor" '
                           f'stroke-opacity=".08"/>')
                out.append(f'<text x="{left - 9}" y="{Y + 4:.1f}" text-anchor="end" {tick_text}>{esc(fmt(v))}</text>')

    if xlabel:
        out.append(f'<text x="{left + pw / 2:.1f}" y="{H - 12}" text-anchor="middle" font-size="16" '
                   f'fill="currentColor">{esc(xlabel)}</text>')
    if ylabel and not forest:
        yx = 22
        out.append(f'<text x="{yx}" y="{top + ph / 2:.1f}" text-anchor="middle" font-size="16" fill="currentColor" '
                   f'transform="rotate(-90 {yx} {top + ph / 2:.1f})">{esc(ylabel)}</text>')

    body, labels, legend = [], [], []
    nbar = len(bars)
    bar_i = 0
    for i, s in enumerate(series):
        t = str(s.get("type", "line")).lower()
        col = colour(s.get("color"), i)
        name = text_of(s.get("name"), 80)
        dash = ' stroke-dasharray="9 7"' if s.get("dash") else ""
        pts = _points(s, i)
        if t == "forest":
            for p in pts:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    continue
                c = text_of(p[0], 60)
                est, lo, hi = num(p[1]), num(p[2]) if len(p) > 2 else None, num(p[3]) if len(p) > 3 else None
                if c not in cats or est is None:
                    continue
                Y = cy(c)
                if lo is not None and hi is not None:
                    body.append(f'<line x1="{sx(lo):.1f}" y1="{Y:.1f}" x2="{sx(hi):.1f}" y2="{Y:.1f}" stroke="{col}" '
                                f'stroke-width="2.2"/>')
                body.append(f'<rect x="{sx(est) - 5:.1f}" y="{Y - 5:.1f}" width="10" height="10" fill="{col}"/>')
            if name:
                legend.append((name, col, "box"))
            continue
        if t == "bar":
            band = pw / max(1, len(cats))
            bw = band * 0.72 / max(1, nbar)
            for p in pts:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    continue
                c, v = text_of(p[0], 60), num(p[1])
                if c not in cats or v is None:
                    continue
                X = left + band * cats.index(c) + band * 0.14 + bw * bar_i
                Y0, Y1 = sy(max(y0, 0.0) if y0 <= 0 <= y1 else y0), sy(v)
                body.append(f'<rect x="{X:.1f}" y="{min(Y0, Y1):.1f}" width="{bw * 0.92:.1f}" '
                            f'height="{abs(Y1 - Y0):.1f}" fill="{col}" fill-opacity=".85" rx="2"/>')
                if len(p) > 3 and num(p[2]) is not None and num(p[3]) is not None:
                    XM = X + bw * 0.46
                    body.append(f'<line x1="{XM:.1f}" y1="{sy(num(p[2])):.1f}" x2="{XM:.1f}" y2="{sy(num(p[3])):.1f}" '
                                f'stroke="currentColor" stroke-width="1.4"/>')
            bar_i += 1
            if name:
                legend.append((name, col, "box"))
            continue
        xy = [(num(p[0]), num(p[1])) for p in pts if isinstance(p, (list, tuple)) and len(p) > 1]
        xy = [(x, y) for x, y in xy if x is not None and y is not None]
        if not xy:
            continue
        if t in ("line", "area"):
            xy.sort(key=lambda q: q[0])
            d = " ".join(f"{'M' if k == 0 else 'L'}{sx(x):.1f},{sy(y):.1f}" for k, (x, y) in enumerate(xy))
            if t == "area":
                base = sy(max(y0, min(0.0, y1)) if y0 <= 0 else y0)
                poly = d + f" L{sx(xy[-1][0]):.1f},{base:.1f} L{sx(xy[0][0]):.1f},{base:.1f} Z"
                body.append(f'<path d="{poly}" fill="{col}" fill-opacity=".18" stroke="none"/>')
            body.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{3.5 if t == "line" else 2}" '
                        f'stroke-linecap="round" stroke-linejoin="round"{dash}/>')
            if name and s.get("label", "end") == "end":
                labels.append((name, col, sx(xy[-1][0]), sy(xy[-1][1]), sy(xy[0][1])))
            elif name:
                legend.append((name, col, "line"))
        else:  # scatter
            for x, y in xy:
                body.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="5.5" fill="{col}" fill-opacity=".72"/>')
            if name:
                legend.append((name, col, "dot"))

    refs = []
    for ln in (spec.get("lines") or [])[:12]:
        if not isinstance(ln, dict):
            continue
        col = colour(ln.get("color") or "gray")
        dash = ' stroke-dasharray="9 7"' if ln.get("dash", True) else ""
        lab = text_of(ln.get("label"), 60)
        if num(ln.get("x")) is not None:
            X = sx(num(ln["x"]))
            refs.append(f'<line x1="{X:.1f}" y1="{top}" x2="{X:.1f}" y2="{top + ph}" stroke="{col}" stroke-width="2"{dash}/>')
            if lab:
                refs.append(f'<text x="{X + 5:.1f}" y="{top + 14}" font-size="12" fill="{col}">{esc(lab)}</text>')
        elif num(ln.get("y")) is not None and sy is not None:
            Y = sy(num(ln["y"]))
            refs.append(f'<line x1="{left}" y1="{Y:.1f}" x2="{left + pw}" y2="{Y:.1f}" stroke="{col}" stroke-width="2.5"{dash}/>')
            if lab:
                refs.append(f'<text x="{left + pw - 4:.1f}" y="{Y - 7:.1f}" text-anchor="end" font-size="12" '
                            f'fill="{col}">{esc(lab)}</text>')

    out.append('<g clip-path="url(#CLIP)">' + "".join(refs) + "".join(body) + "</g>")

    # end-of-line labels: above the end point, kept inside the plot and apart from each other
    placed: list[tuple[float, float, float, float]] = []
    for name, col, X, Y, Ystart in labels:
        size = 18
        w = width_of(name, size)
        rising = Y < Ystart
        ty = Y - 16 if rising else Y + 26
        tx = min(X, left + pw) if X - w >= left else left + w
        ty = max(top + size, min(top + ph - 6, ty))
        for _ in range(6):
            if any(abs(ty - py) < size * 1.1 and tx - w < px and tx > px - pw_ for px, py, pw_, _h in placed):
                ty += size * 1.2 if not rising else -size * 1.2
        placed.append((tx, ty, w, size))
        out.append(f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="end" font-size="{size}" font-weight="600" '
                   f'fill="{col}">{esc(name)}</text>')

    for note in (spec.get("notes") or [])[:12]:
        if not isinstance(note, dict) or sy is None:
            continue
        x, y, tx = num(note.get("x")), num(note.get("y")), text_of(note.get("text"), 120)
        if x is None or y is None or not tx:
            continue
        size = 17
        lines = wrap(tx, size, pw * 0.55)
        w = max(width_of(ln, size) for ln in lines)
        h = size * 1.25 * len(lines)
        X = min(max(sx(x), left + 8), left + pw - w - 8)
        Y = min(max(sy(y), top + 8 + size), top + ph - h)
        col = colour(note.get("color") or "black")
        if note.get("box", True):
            out.append(f'<rect x="{X - 12:.1f}" y="{Y - size - 6:.1f}" width="{w + 24:.1f}" height="{h + 16:.1f}" '
                       f'rx="8" fill="#e5e7eb" fill-opacity=".72"/>')
            col = "#111827" if not note.get("color") else col
        out.append(f'<text x="{X:.1f}" y="{Y:.1f}" font-size="{size}" fill="{col}">{tspans(lines, X, size)}</text>')

    if legend:
        lx = left + 10
        ly = top + 6
        items = []
        for name, col, mark in legend[:10]:
            w = width_of(name, 12) + 26
            if lx + w > left + pw:
                lx, ly = left + 10, ly + 18
            m = (f'<circle cx="{lx + 6}" cy="{ly + 6}" r="5" fill="{col}" fill-opacity=".75"/>' if mark == "dot" else
                 f'<line x1="{lx}" y1="{ly + 6}" x2="{lx + 14}" y2="{ly + 6}" stroke="{col}" stroke-width="3"/>'
                 if mark == "line" else f'<rect x="{lx}" y="{ly}" width="12" height="12" rx="2" fill="{col}"/>')
            items.append(m + f'<text x="{lx + 19}" y="{ly + 10.5}" font-size="12" fill="currentColor">{esc(name)}</text>')
            lx += w + 10
        out.append("".join(items))

    if title:
        out.append(f'<text x="{W / 2}" y="26" text-anchor="middle" font-size="17" font-weight="600" '
                   f'fill="currentColor">{esc(title)}</text>')
    return "".join(out), W, H


# ---------------------------------------------------------------- diagram
def diagram_svg(spec: dict) -> tuple[str, int, int]:
    raw = [n for n in (spec.get("nodes") or []) if isinstance(n, dict)][:MAX_NODES]
    if not raw:
        raise FigureError("no nodes")
    nodes, order = {}, []
    auto_col = 0
    for i, n in enumerate(raw):
        nid = text_of(n.get("id"), 40) or f"n{i}"
        if nid in nodes:
            continue
        row = num(n.get("row"))
        col = num(n.get("col"))
        if row is None and col is None:
            row, col = 0, auto_col
            auto_col += 1
        row = int(max(0, min(12, row or 0)))
        col = int(max(0, min(12, col or 0)))
        txt = text_of(n.get("text") if n.get("text") is not None else nid, 80)
        lines = wrap(txt, 15, 170)[:4]
        w = max(64.0, max(width_of(ln, 15) for ln in lines) + 28)
        h = 18 * len(lines) + 20
        nodes[nid] = dict(row=row, col=col, lines=lines, w=w, h=h, color=colour(n.get("color"), i),
                          shape=str(n.get("shape") or "box").lower())
        order.append(nid)

    rows = sorted({n["row"] for n in nodes.values()})
    cols = sorted({n["col"] for n in nodes.values()})
    colw = {c: max(n["w"] for n in nodes.values() if n["col"] == c) for c in cols}
    rowh = {r: max(n["h"] for n in nodes.values() if n["row"] == r) for r in rows}
    title = text_of(spec.get("title"))
    gx, gy, pad = 90, 64, 28
    top = (46 if title else pad)
    cx, x = {}, pad
    for c in cols:
        cx[c] = x + colw[c] / 2
        x += colw[c] + gx
    cy, y = {}, top
    for r in rows:
        cy[r] = y + rowh[r] / 2
        y += rowh[r] + gy
    W = int(max(360, x - gx + pad))
    H = int(y - gy + pad)
    if title:
        W = int(max(W, width_of(title, 17) + 2 * pad))
        shift = (W - (x - gx + pad)) / 2
        if shift > 0:
            cx = {c: v + shift for c, v in cx.items()}
    for n in nodes.values():
        n["x"], n["y"] = cx[n["col"]], cy[n["row"]]

    def border(n, dx, dy):
        # point where the ray from the node centre in direction (dx, dy) leaves its box
        hw, hh = n["w"] / 2 + 3, n["h"] / 2 + 3
        if dx == 0 and dy == 0:
            return n["x"], n["y"]
        t = min(hw / abs(dx) if dx else 1e9, hh / abs(dy) if dy else 1e9)
        return n["x"] + dx * t, n["y"] + dy * t

    edges_svg, labels_svg = [], []
    seen_pairs: dict[tuple, int] = {}
    for e in (spec.get("edges") or [])[:MAX_EDGES]:
        if not isinstance(e, dict):
            continue
        a, b = nodes.get(text_of(e.get("from"), 40)), nodes.get(text_of(e.get("to"), 40))
        if not a or not b or a is b:
            continue
        kind = str(e.get("kind") or "activates").lower()
        col = colour(e.get("color") or "gray")
        dx, dy = b["x"] - a["x"], b["y"] - a["y"]
        L = math.hypot(dx, dy) or 1
        ux, uy = dx / L, dy / L
        key = tuple(sorted((id(a), id(b))))
        k = seen_pairs.get(key, 0)
        seen_pairs[key] = k + 1
        off = (k - 0) * 10 if k else 0
        ox, oy = -uy * off, ux * off
        x1, y1 = border(a, ux, uy)
        x2, y2 = border(b, -ux, -uy)
        x1, y1, x2, y2 = x1 + ox, y1 + oy, x2 + ox, y2 + oy
        dash = ' stroke-dasharray="7 6"' if kind in ("dashed", "dotted") or e.get("dash") else ""
        head = 11
        end_x, end_y = x2, y2
        if kind in ("activates", "both", "dashed", "arrow"):
            end_x, end_y = x2 - ux * head * 0.8, y2 - uy * head * 0.8
        start_x, start_y = x1, y1
        if kind == "both":
            start_x, start_y = x1 + ux * head * 0.8, y1 + uy * head * 0.8
        edges_svg.append(f'<line x1="{start_x:.1f}" y1="{start_y:.1f}" x2="{end_x:.1f}" y2="{end_y:.1f}" '
                         f'stroke="{col}" stroke-width="2.6"{dash}/>')

        def arrow(px, py, vx, vy):
            bx, by = px - vx * head, py - vy * head
            return (f'<polygon points="{px:.1f},{py:.1f} {bx - vy * head * 0.55:.1f},{by + vx * head * 0.55:.1f} '
                    f'{bx + vy * head * 0.55:.1f},{by - vx * head * 0.55:.1f}" fill="{col}"/>')

        if kind in ("activates", "both", "dashed", "arrow"):
            edges_svg.append(arrow(x2, y2, ux, uy))
        if kind == "both":
            edges_svg.append(arrow(x1, y1, -ux, -uy))
        if kind == "inhibits":
            edges_svg.append(f'<line x1="{x2 - uy * 9:.1f}" y1="{y2 + ux * 9:.1f}" x2="{x2 + uy * 9:.1f}" '
                             f'y2="{y2 - ux * 9:.1f}" stroke="{col}" stroke-width="3.2"/>')
        lab = text_of(e.get("label"), 60)
        if lab:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            w = width_of(lab, 12) + 10
            labels_svg.append(f'<rect x="{mx - w / 2:.1f}" y="{my - 10:.1f}" width="{w:.1f}" height="18" rx="4" '
                              f'fill="var(--fig-bg, #fff)" fill-opacity=".92"/>'
                              f'<text x="{mx:.1f}" y="{my + 3.5:.1f}" text-anchor="middle" font-size="12" '
                              f'fill="currentColor" fill-opacity=".85">{esc(lab)}</text>')

    boxes = []
    for nid in order:
        n = nodes[nid]
        x0, y0 = n["x"] - n["w"] / 2, n["y"] - n["h"] / 2
        if n["shape"] in ("circle", "ellipse"):
            shape = (f'<ellipse cx="{n["x"]:.1f}" cy="{n["y"]:.1f}" rx="{n["w"] / 2 + 6:.1f}" ry="{n["h"] / 2 + 4:.1f}" '
                     f'fill="{n["color"]}" fill-opacity=".13" stroke="{n["color"]}" stroke-width="2"/>')
        else:
            rx = n["h"] / 2 if n["shape"] in ("pill", "round") else 8
            shape = (f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{n["w"]:.1f}" height="{n["h"]:.1f}" rx="{rx:.1f}" '
                     f'fill="{n["color"]}" fill-opacity=".13" stroke="{n["color"]}" stroke-width="2"/>')
        ty = n["y"] - 9 * (len(n["lines"]) - 1) + 5
        boxes.append(shape + f'<text x="{n["x"]:.1f}" y="{ty:.1f}" text-anchor="middle" font-size="15" '
                     f'fill="currentColor">{tspans(n["lines"], n["x"], 15, 18 / 15)}</text>')

    out = "".join(edges_svg) + "".join(boxes) + "".join(labels_svg)
    if title:
        out += (f'<text x="{W / 2:.1f}" y="26" text-anchor="middle" font-size="17" font-weight="600" '
                f'fill="currentColor">{esc(title)}</text>')
    return out, W, H


# ---------------------------------------------------------------- output
_counter = [0]


def svg(spec: dict) -> str:
    inner, W, H = (diagram_svg if spec["type"] == "diagram" else chart_svg)(spec)
    _counter[0] += 1
    cid = f"pmfig{_counter[0]}"
    inner = inner.replace('id="CLIP"', f'id="{cid}"').replace("url(#CLIP)", f"url(#{cid})")
    label = esc(text_of(spec.get("title")) or text_of(spec.get("caption")) or "figure")
    return (f'<svg class="pm-fig-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" '
            f'height="{H}" role="img" aria-label="{label}">{inner}</svg>')


def render(source: str, tr=lambda s: s) -> str:
    """HTML for one figure block; never raises."""
    try:
        spec = parse(source)
        drawing = svg(spec)
    except FigureError as e:
        return (f'<div class="pm-fig pm-fig-bad"><div class="small err-text">{esc(tr("这张图没画出来"))}：{esc(e)}</div>'
                f'<details><summary class="small muted">{esc(tr("看模型给的原始内容"))}</summary>'
                f'<pre><code>{esc(source[:4000])}</code></pre></details></div>')
    except Exception as e:  # noqa: BLE001 - a broken figure must never break the answer
        return f'<div class="pm-fig pm-fig-bad small err-text">{esc(tr("这张图没画出来"))}：{esc(type(e).__name__)}</div>'
    caption = text_of(spec.get("caption"), 400)
    tag = (f'<span class="pm-fig-tag">{esc(tr("示意 · 数据为假设"))}</span> ' if spec.get("hypothetical") else "")
    tools = "".join(
        f'<button type="button" class="pm-fig-btn" data-fig-act="{a}" title="{esc(tr(t))}">{esc(tr(t))}</button>'
        for a, t in (("zoom", "放大"), ("copy", "复制图片"), ("png", "存为 PNG"), ("svg", "存为 SVG"), ("jot", "存成随笔")))
    src = esc(json.dumps(spec, ensure_ascii=False))
    return (f'<figure class="pm-fig" data-spec="{src}"><div class="pm-fig-tools">{tools}</div>{drawing}'
            + (f"<figcaption>{tag}{esc(caption)}</figcaption>" if caption or tag else "") + "</figure>")


def block(spec_json: str) -> str:
    """Markdown source of a figure block (for saving into a jot)."""
    return "```figure\n" + spec_json.strip() + "\n```"


def jot_body(spec_json: str, title: str, path: str, english: bool, today: str) -> str:
    """A jot holding one figure, so it can be looked at again (and re-drawn) from the jots page."""
    spec = parse(spec_json)  # raises FigureError on anything unusable
    name = text_of(spec.get("title"), 80) or text_of(spec.get("caption"), 60)
    head = ("## Figure drawn by AI" if english else "## AI 画的图") + f" · {today}" + (f" · {name}" if name else "")
    title = re.sub(r"\s+", " ", title or "").strip()[:120]
    source = ""
    if path.startswith("/") and not path.startswith("//"):
        source = ("Source: " if english else "来源：") + f"[{title or path}]({path})"
    return "\n\n".join(x for x in (head, block(json.dumps(spec, ensure_ascii=False, indent=1)), source) if x)
