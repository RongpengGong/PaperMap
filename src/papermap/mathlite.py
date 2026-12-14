"""A small, offline LaTeX subset for formulas in AI answers and notes.

Covers what research answers use: letters in italics, sub/superscripts, \\frac, \\sqrt, Greek letters,
common operators and relations, accents, \\text. Output is escaped HTML styled by .pm-math in style.css;
anything unknown is shown as its name rather than dropped.
"""
from __future__ import annotations

import html
import re

SYMBOLS = {
    # Greek
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ",
    "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
    "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    # operators and relations
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "sim": "∼", "simeq": "≃", "equiv": "≡", "propto": "∝", "ll": "≪",
    "gg": "≫", "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐",
    "leftrightarrow": "↔", "Leftrightarrow": "⇔", "mapsto": "↦", "uparrow": "↑", "downarrow": "↓",
    "infty": "∞", "partial": "∂", "nabla": "∇", "sum": "∑", "prod": "∏", "int": "∫", "oint": "∮",
    "in": "∈", "notin": "∉", "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩", "emptyset": "∅",
    "forall": "∀", "exists": "∃", "neg": "¬", "land": "∧", "lor": "∨", "mid": "|", "parallel": "∥",
    "perp": "⊥", "circ": "∘", "bullet": "•", "star": "⋆", "ast": "∗", "oplus": "⊕", "otimes": "⊗",
    "ldots": "…", "cdots": "⋯", "dots": "…", "vdots": "⋮", "prime": "′", "degree": "°", "hbar": "ℏ", "ell": "ℓ",
    "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "|": "‖",
    "{": "{", "}": "}", "%": "%", "$": "$", "&": "&", "#": "#", "_": "_",
}
FUNCTIONS = {"log", "ln", "exp", "sin", "cos", "tan", "max", "min", "lim", "Pr", "det", "arg", "var", "Var",
             "cov", "Cov", "logit", "sup", "inf", "mod", "deg", "dim", "sgn", "E"}
SPACES = {",": " ", ";": " ", ":": " ", "quad": "  ", "qquad": "    ", "!": "", " ": " "}
DROP = {"left", "right", "big", "Big", "bigg", "Bigg", "displaystyle", "textstyle", "limits", "nolimits"}
ACCENTS = {"hat": "̂", "tilde": "̃", "vec": "⃗", "dot": "̇", "ddot": "̈"}
OPS = set("+-=<>±×·÷→←≤≥≠≈∼≡∝∈∉⊂⊆∪∩⇒⇔")


def esc(s: str) -> str:
    return html.escape(s, quote=False)


class _P:
    def __init__(self, src: str):
        self.s, self.i = src, 0

    def peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def group(self) -> str:
        """Next argument: a {…} group, a command, or one character."""
        while self.peek() == " ":
            self.i += 1
        if self.peek() == "{":
            depth, j = 0, self.i
            while j < len(self.s):
                if self.s[j] == "\\":
                    j += 2
                    continue
                if self.s[j] == "{":
                    depth += 1
                elif self.s[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            inner = self.s[self.i + 1:j]
            self.i = j + 1
            return inner
        if self.peek() == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", self.s[self.i:])
            if m:
                self.i += len(m.group(0))
                return m.group(0)
        ch = self.peek()
        self.i += 1
        return ch

    def raw_group(self) -> str:
        while self.peek() == " ":
            self.i += 1
        return self.group() if self.peek() == "{" else ""


def to_html(src: str, depth: int = 0) -> str:
    if depth > 12:
        return esc(src)
    p, out = _P(src), []
    while p.i < len(p.s):
        ch = p.peek()
        if ch == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", p.s[p.i:])
            p.i += len(m.group(0)) if m else 1
            name = m.group(1) if m else ""
            if name in ("frac", "dfrac", "tfrac"):
                a, b = p.group(), p.group()
                out.append(f'<span class="pm-frac"><span>{to_html(a, depth + 1)}</span>'
                           f'<span>{to_html(b, depth + 1)}</span></span>')
            elif name == "sqrt":
                out.append(f'√<span class="pm-sqrt">{to_html(p.group(), depth + 1)}</span>')
            elif name in ("text", "mathrm", "textrm", "operatorname", "mbox", "textnormal"):
                out.append(f'<span class="pm-rm">{esc(p.group())}</span>')
            elif name in ("mathbf", "textbf", "boldsymbol", "bm"):
                out.append(f"<b>{to_html(p.group(), depth + 1)}</b>")
            elif name in ("mathit", "textit", "emph"):
                out.append(f"<i>{esc(p.group())}</i>")
            elif name in ("mathcal", "mathscr", "mathbb", "mathsf", "mathtt"):
                out.append(to_html(p.group(), depth + 1))
            elif name in ("bar", "overline"):
                out.append(f'<span class="pm-over">{to_html(p.group(), depth + 1)}</span>')
            elif name in ACCENTS:
                out.append(to_html(p.group(), depth + 1) + ACCENTS[name])
            elif name in DROP:
                continue
            elif name in SPACES:
                out.append(SPACES[name])
            elif name in FUNCTIONS:
                out.append(f'<span class="pm-rm">{esc(name)}</span>&#8201;')
            elif name in SYMBOLS:
                sym = SYMBOLS[name]
                out.append(f" {esc(sym)} " if sym in OPS else esc(sym))
            elif name == "\\":
                out.append("<br>")
            else:
                out.append(f'<span class="pm-rm">{esc(name)}</span>')
        elif ch in "^_":
            p.i += 1
            arg = p.group()
            tag = "sup" if ch == "^" else "sub"
            out.append(f"<{tag}>{to_html(arg, depth + 1)}</{tag}>")
        elif ch in "{}":
            p.i += 1
        elif ch.isalpha() and ord(ch) < 0x2E80:
            out.append(f"<i>{esc(ch)}</i>")
            p.i += 1
        elif ch in "+-=<>":
            out.append(f" {esc('−' if ch == '-' else ch)} ")
            p.i += 1
        elif ch == "&":
            p.i += 1
        else:
            out.append(esc(ch))
            p.i += 1
    return re.sub(r"\s{2,}", " ", "".join(out)).strip()


def render(src: str, display: bool = False) -> str:
    body = to_html(src.strip()[:2000])
    if display:
        return f'<div class="pm-math pm-math-display">{body}</div>'
    return f'<span class="pm-math">{body}</span>'


# ---------------------------------------------------------------- Markdown integration
_CODE = re.compile(r"(^```.*?^```[ \t]*$|`[^`\n]+`)", re.S | re.M)
_DISPLAY = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", re.S)
_INLINE = re.compile(r"\\\((.+?)\\\)|(?<![\\$\w])\$(?=[^\s$])([^$\n]{1,120}?)(?<=[^\s\\])\$(?![\w$])")


def _inline_ok(s: str) -> bool:
    """Single-dollar math only when it plainly is math, so prices like $5 stay text."""
    return bool(re.search(r"[\\^_=+<>]|^[A-Za-z]$|^[A-Za-z]\s*[(\[]", s)) and not re.match(r"^\d", s)


def protect(text: str, slots: list) -> str:
    """Swap formulas for tokens the Markdown parser leaves alone (outside code); ``slots`` receives the HTML."""
    def keep(html_: str, display: bool) -> str:
        slots.append(html_)
        tok = f"PMRICHTOKEN{len(slots) - 1}X"
        return f"\n\n{tok}\n\n" if display else tok

    def outside(chunk: str) -> str:
        chunk = _DISPLAY.sub(lambda m: keep(render(m.group(1) or m.group(2), True), True), chunk)

        def inl(m):
            if m.group(1) is not None:
                return keep(render(m.group(1)), False)
            return keep(render(m.group(2)), False) if _inline_ok(m.group(2)) else m.group(0)
        return _INLINE.sub(inl, chunk)

    parts = _CODE.split(text)
    return "".join(part if i % 2 else outside(part) for i, part in enumerate(parts))
