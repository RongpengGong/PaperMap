"""Color themes: a palette (accent hue) x an appearance (system / light / dark / black).

Blue is the original design and keeps its hand-tuned values in style.css; the
other palettes are generated from a hue so they stay consistent with it.
``python -m papermap.themes`` rewrites web/static/themes.css.
"""

from __future__ import annotations

import colorsys
from pathlib import Path
from .i18n import L

# id: (label, hue, saturation factor)
PALETTES = {
    "blue": (L("晴空蓝"), 213, 1.0),
    "pink": (L("樱花粉"), 336, 1.0),
    "purple": (L("薰衣草紫"), 266, 0.9),
    "green": (L("薄荷绿"), 158, 0.85),
    "orange": (L("暖阳橙"), 26, 1.0),
    "graphite": (L("石墨灰"), 215, 0.12),
    "clear": (L("无色玻璃"), 0, 0),
    "lagoon": (L("孔雀青"), 184, .9),
    "wine": (L("莓果红"), 354, .9),
    "moss": (L("苔藓绿"), 99, .58),
    "amber": (L("琥珀金"), 43, .9),
    "umber": (L("陶土棕"), 16, .52),
    "slate": (L("烟雨蓝"), 225, .44),
}
# Same start/end hues and saturation as the phone palette picker.
GRADIENTS = {
    "tide": (L("海盐青蓝"), 205, 164), "iris": (L("鸢尾蓝紫"), 228, 282),
    "peach": (L("落日桃橙"), 345, 32), "grove": (L("林间青柠"), 157, 79),
    "dusk": (L("暮光玫紫"), 272, 337), "dune": (L("沙丘暖金"), 24, 51),
    "aurora": (L("极光青紫"), 169, 269), "apricot": (L("杏花霞粉"), 35, 323),
    "coast": (L("海岸蓝金"), 218, 43), "orchid": (L("春兰青粉"), 153, 337),
    "honey": (L("金桂橄榄"), 47, 103), "cranberry": (L("绛红靛蓝"), 349, 231),
}
PALETTES.update({key: (label, start, .9) for key, (label, start, _) in GRADIENTS.items()})
PALETTE_GROUPS = {
    L("经典"): ["clear"],
    L("纯色"): [key for key in PALETTES if key != "clear" and key not in GRADIENTS],
    L("渐变"): list(GRADIENTS),
}
APPEARANCES = {"system": L("跟随系统"), "white": L("白色"), "light": L("浅色"), "dark": L("深色"),
               "black": L("纯黑（夜间）")}
LIGHT_MODES = ("light", "white")  # never switch to the dark colours, whatever macOS says
BG_NAMES = ("background.jpg", "background.png", "background.webp", "background.gif")
SWATCH = {pid: f"hsl({h} {round(72 * s)}% 52%)" for pid, (_, h, s) in PALETTES.items()}
for key, (_, start, end) in GRADIENTS.items():
    SWATCH[key] = f"linear-gradient(115deg,hsl({start} 64.8% 52%),hsl({end} 64.8% 52%))"
SWATCH["clear"] = "linear-gradient(115deg,#cbcbcb,#f5f5f5 48%,#a4a4a4 52%,#dedede)"



def normalize(raw: dict | None) -> dict:
    raw = raw or {}
    palette = raw.get("palette") if raw.get("palette") in PALETTES else "blue"
    mode = raw.get("mode") if raw.get("mode") in APPEARANCES else "system"
    from .i18n import LANGUAGES

    # "system" (or nothing chosen yet): follow the operating system's language
    try:
        veil = min(95, max(30, int(raw.get("bg_veil", 80))))
    except (TypeError, ValueError):
        veil = 80
    return {"palette": palette, "mode": mode,
            "glass": raw.get("glass") if raw.get("glass") in ("mist", "balanced", "clear", "crystal") else "clear",
            "language": raw.get("language") if raw.get("language") in LANGUAGES else "system",
            # a picture behind the sidebar and pages: file name in <data>/appearance/, panel opacity in %
            "bg": raw.get("bg") if raw.get("bg") in BG_NAMES else "", "bg_veil": veil,
            "bg_v": raw.get("bg_v") if isinstance(raw.get("bg_v"), int) else 0}


def _hsl(h, s, l, a=None):
    s = max(0, min(100, s))
    return f"hsl({h % 360} {s:.0f}% {l}%" + (f" / {a})" if a is not None else ")")


def _ink(hue, saturation, lightness, background_luminance):
    """Darken a palette ink until small text reaches 4.5:1 on its surface."""
    while lightness > 0:
        rgb = colorsys.hls_to_rgb(hue / 360, lightness / 100, round(saturation) / 100)
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
        luminance = sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))
        if (background_luminance + .05) / (luminance + .05) >= 4.5:
            break
        lightness -= 1
    return _hsl(hue, saturation, lightness)


def _light(h, k):
    S = lambda v: v * k  # noqa: E731
    return {
        "--edge-line": _hsl(h, S(45), 86), "--rim-solid": _hsl(h, S(55), 85),
        "--rim-tint": _hsl(h, S(70), 75, .42), "--rim-glint": _hsl(h, S(100), 98, .78),
        "--rim-sheen": _hsl(h, S(100), 98, .34),
        "--rim-wash": f"linear-gradient(155deg,{_hsl(h, S(100), 98, .35)} 8%,{_hsl(h, S(70), 72, .19)} 46%,"
                      f"{_hsl(h, S(65), 55, .28)} 78%,{_hsl(h + 15, S(70), 85, .34)})",
        "--canvas": _hsl(h, S(30), 97.5), "--canvas-end": _hsl(h, S(30), 97.5), "--bg": _hsl(h, S(20), 97.5),
        "--line": _hsl(h, S(25), 89), "--line-strong": _hsl(h, S(22), 82),
        "--accent": _ink(h, S(72), 46, .74), "--accent-hover": _ink(h, S(74), 40, .64), "--accent-soft": _hsl(h, S(90), 95),
        "--side": _hsl(h, S(28), 95), "--side-glass": _hsl(h, S(35), 95, .8), "--native-side": _hsl(h, S(40), 95, .56),
        "--active-surface": f"linear-gradient(155deg,{_hsl(h, S(100), 94, .8)},{_hsl(h, S(65), 79, .49)})",
        "--row-sel": f"linear-gradient(160deg,{_hsl(h, S(100), 95, .85)},{_hsl(h, S(75), 83, .54)})",
        "--side-hover": _hsl(h, S(25), 50, .08), "--toolbar": _hsl(h, S(20), 96), "--reader-bg": _hsl(h, S(22), 91),
        "--selection": _hsl(h, S(90), 87), "--map-method": _hsl(h, S(62), 51), "--map-edge": _hsl(h, S(25), 84),
        "--button": _ink(h, S(70), 44, 1), "--button-hover": _ink(h, S(72), 38, 1),
    }


def _dark(h, k):
    S = lambda v: v * k  # noqa: E731
    return {
        "--edge-line": _hsl(h, S(28), 33), "--rim-solid": _hsl(h, S(42), 24),
        "--rim-tint": _hsl(h, S(63), 24, .54), "--rim-glint": _hsl(h, S(85), 84, .38),
        "--rim-sheen": _hsl(h, S(80), 82, .17),
        "--rim-wash": f"linear-gradient(155deg,{_hsl(h, S(60), 68, .18)} 8%,{_hsl(h, S(61), 39, .16)} 46%,"
                      f"{_hsl(h, S(51), 43, .27)} 78%,{_hsl(h + 15, S(45), 66, .22)})",
        "--canvas": _hsl(h, S(14), 14), "--canvas-end": _hsl(h, S(14), 14), "--bg": _hsl(h, S(14), 15.5),
        "--card": _hsl(h, S(16), 19), "--side": _hsl(h, S(18), 17.5), "--side-glass": _hsl(h, S(22), 16, .86),
        "--native-side": _hsl(h, S(25), 13, .65), "--chrome": _hsl(h, S(20), 18, .94),
        "--toolbar": _hsl(h, S(20), 19), "--field": _hsl(h, S(22), 14), "--popover": _hsl(h, S(22), 18, .95),
        "--line": _hsl(h, S(20), 26), "--line-strong": _hsl(h, S(18), 38), "--reader-bg": _hsl(h, S(30), 10),
        "--accent": _hsl(h, S(95), 77), "--accent-hover": _hsl(h, S(100), 84), "--accent-soft": _hsl(h, S(40), 28),
        "--active-surface": f"linear-gradient(155deg,{_hsl(h, S(33), 48, .52)},{_hsl(h, S(42), 33, .65)})",
        "--row-sel": f"linear-gradient(160deg,{_hsl(h, S(36), 46, .55)},{_hsl(h, S(42), 32, .68)})",
        "--side-hover": _hsl(h, S(45), 76, .09), "--selection": _hsl(h, S(49), 40),
        "--map-method": _hsl(h, S(100), 78), "--map-edge": _hsl(h, S(22), 34),
        "--button": _ink(h, S(62), 45, 1), "--button-hover": _ink(h, S(64), 40, 1),
    }


BLACK = {  # appearance "black": near-true black surfaces, palette keeps its accents
    "--canvas": "#000", "--canvas-end": "#000", "--bg": "#070707", "--card": "#111", "--side": "#0b0b0b",
    "--side-glass": "rgba(11,11,11,.92)", "--native-side": "rgba(0,0,0,.7)", "--chrome": "rgba(8,8,8,.95)",
    "--toolbar": "#131313", "--field": "#0d0d0d", "--popover": "rgba(22,22,22,.97)", "--reader-bg": "#030303",
    "--line": "#242424", "--line-strong": "#3a3a3a", "--edge-line": "#1f1f1f", "--rim-solid": "#050505",
    "--rim-tint": "rgba(0,0,0,.6)", "--rim-glint": "rgba(255,255,255,.08)", "--rim-sheen": "rgba(255,255,255,.04)",
    "--rim-wash": "linear-gradient(155deg,rgba(255,255,255,.03),rgba(0,0,0,0))", "--map-edge": "#2c2c2c",
}


WHITE = {  # appearance "white": plain white surfaces and neutral greys, palette keeps its accents
    "color-scheme": "light",
    "--canvas": "#fff", "--canvas-end": "#fff", "--bg": "#fff", "--card": "#fff", "--side": "#f7f7f8",
    "--side-glass": "rgba(250,250,251,.88)", "--native-side": "rgba(250,250,251,.82)",
    "--chrome": "rgba(255,255,255,.96)", "--toolbar": "#fafafa", "--field": "#fff",
    "--popover": "rgba(255,255,255,.98)", "--reader-bg": "#eeeff1",
    "--line": "#e7e7ea", "--line-strong": "#d4d4d9", "--edge-line": "#e3e3e7", "--rim-solid": "#ececef",
    "--rim-tint": "rgba(255,255,255,.5)", "--rim-glint": "rgba(255,255,255,.9)", "--rim-sheen": "rgba(255,255,255,.5)",
    "--rim-wash": "linear-gradient(155deg,#f4f4f6,#e9e9ec)", "--side-hover": "rgba(0,0,0,.045)",
    "--fg": "#1f2329", "--muted": "#646a73", "--map-edge": "#d6d6db",
}


def _block(selector: str, props: dict) -> str:
    return selector + " {\n" + "".join(f"  {k}:{v};\n" for k, v in props.items()) + "}\n"


def cap_colors(palette, dark, black=False, white=False):
    """Identical sRGB end stops for the native title bar and the top edge of the web canvas."""
    if black or white:
        return ("#000000", "#000000") if black else ("#ffffff", "#ffffff")
    _, h, k = PALETTES.get(palette, PALETTES["blue"])
    end = GRADIENTS[palette][2] if palette in GRADIENTS else h + 18
    def tint(hue, saturation, lightness):
        rgb = colorsys.hls_to_rgb(hue % 360 / 360, lightness, saturation*k)
        return "#" + "".join(f"{round(v*255):02x}" for v in rgb)
    return (tint(h, .43, .21), tint(end, .34, .18)) if dark else (tint(h, .61, .81), tint(end, .59, .89))


def _canvas(pid, h, k, dark):
    two_tone = pid in GRADIENTS
    end = GRADIENTS[pid][2] if two_tone else h + 18
    if dark:
        start_color = _hsl(h, 14*k, 12)
        end_color = _hsl(end, (42 if two_tone else 22)*k, 17)
    else:
        start_color = _hsl(h, (70 if two_tone else 32)*k, 95 if two_tone else 96.5)
        end_color = _hsl(end, (67 if two_tone else 40)*k, 85 if two_tone else 90)
    left, right = cap_colors(pid, dark)
    return {"--cap-left": left, "--cap-right": right, "--sheet-start": start_color, "--sheet-end": end_color,
            "--sheet-light": _hsl(h, 72*k, 52), "--sheet-tail": _hsl(end if two_tone else h, 72*k, 52)}


def css() -> str:
    out = ["/* Generated by `python -m papermap.themes` - do not edit by hand. */\n"]
    dark_sel = ':root[data-appearance="dark"]{p}, :root[data-appearance="black"]{p}'
    for pid, (_, h, k) in PALETTES.items():
        p = "" if pid == "blue" else f'[data-palette="{pid}"]'
        light = {} if pid == "blue" else _light(h, k)
        dark = {} if pid == "blue" else _dark(h, k)
        out.append(_block(f":root{p}", {**light, **_canvas(pid, h, k, False)}))
        dark.update(_canvas(pid, h, k, True))
        out.append("@media (prefers-color-scheme:dark) {\n" + _block(
            f':root{p}:not([data-appearance="light"]):not([data-appearance="white"])', dark) + "}\n")
        out.append(_block(dark_sel.format(p=p), dark))
    out.append(_block(':root[data-appearance="black"][data-palette]', {"color-scheme": "dark", **BLACK, "--cap-left": "#000", "--cap-right": "#000", "--sheet-start": "#000", "--sheet-end": "#080808"}))
    out.append(_block(':root[data-appearance="white"][data-palette]', {**WHITE, "--cap-left": "#fff", "--cap-right": "#fff", "--sheet-start": "#fff", "--sheet-end": "#fff"}))
    return "\n".join(out)


def titlebar_colors(palette: str, dark: bool, black: bool = False, white: bool = False) -> tuple[tuple, tuple, tuple]:
    """(left, right, solid) RGBA for the native macOS title bar tint."""
    if white:
        return (1, 1, 1, .9), (.985, .985, .99, .9), (1, 1, 1, 1)
    if black:
        return (0.03, 0.03, 0.035, .9), (0.02, 0.02, 0.025, .9), (0.02, 0.02, 0.02, 1)
    if palette == "blue" or palette not in PALETTES:
        if dark:
            return (.165, .306, .439, .68), (.102, .239, .384, .64), (.141, .239, .345, 1)
        return (.675, .839, .965, .56), (.510, .733, .925, .51), (.745, .843, .941, 1)
    _, h, k = PALETTES[palette]

    def rgb(s, l, a, hue=h):
        r, g, b = colorsys.hls_to_rgb((hue % 360) / 360, l / 100, min(1, s * k / 100))
        return (r, g, b, a)
    end = GRADIENTS[palette][2] if palette in GRADIENTS else h
    if dark:
        return rgb(45, 25, .68), rgb(58, 21, .64, end), rgb(42, 24, 1)
    return rgb(70, 82, .56), rgb(65, 75, .51, end), rgb(55, 85, 1)


if __name__ == "__main__":
    target = Path(__file__).parent / "web" / "static" / "themes.css"
    target.write_bytes(css().encode("utf-8"))  # same bytes on every OS (no CRLF translation)
    print("wrote", target)
