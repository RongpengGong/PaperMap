"""Turn the desktop handbook Markdown into native paragraphs with UTF-16 text ranges."""
from collections import Counter
from hashlib import sha256
from html.parser import HTMLParser
from xml.etree.ElementTree import TreeBuilder

import markdown


class _Tree(HTMLParser):
    void = {"br", "hr", "img"}

    def __init__(self):
        super().__init__()
        self.builder = TreeBuilder()
        self.builder.start("article", {})

    def handle_starttag(self, tag, attrs):
        self.builder.start(tag, {k: v or "" for k, v in attrs})
        if tag in self.void:
            self.builder.end(tag)

    def handle_endtag(self, tag):
        if tag not in self.void:
            self.builder.end(tag)

    def handle_data(self, data):
        self.builder.data(data)


def document(db, slug, source):
    from .mobile_sync import library_id
    from .web.app import _clean_markdown_html, _highlights, _split_front, _wikilinks

    _, body = _split_front(source)
    tree = _Tree()
    tree.feed(_clean_markdown_html(markdown.markdown(_highlights(_wikilinks(body, db)), extensions=["extra", "sane_lists"])))
    tree.close()
    tree.builder.end("article")
    root = tree.builder.close()
    blocks = []
    repeated = Counter()
    styles = {"strong": "bold", "b": "bold", "th": "bold", "em": "italic", "i": "italic",
              "code": "code", "u": "underline", "mark": "highlight", "s": "strike", "del": "strike"}

    def paragraph(el, kind, prefix="", depth=0):
        parts, spans = [], []
        pos = 0

        def emit(s):
            nonlocal pos
            if s:
                parts.append(s)
                pos += len(s.encode("utf-16-le")) // 2

        def inline(e):
            start = pos
            if e.tag == "br":
                emit("\n")
            elif e.tag == "img":
                emit(e.get("alt"))
            else:
                emit(e.text)
                for child in e:
                    if child.tag not in ("ul", "ol"):
                        inline(child)
                    emit(child.tail)
            style = styles.get(e.tag)
            href = e.get("href") if e.tag == "a" else None
            if href and href.startswith("/field/"):
                field = db.field_by_slug(href[len("/field/"):])
                href = f"/fields?field={field['id']}" if field else ""
            if href and not href.startswith(("https://", "http://", "/fields?field=", "/paper/", "/evidence?question=", "/handbook/")):
                href = ""
            if (style or href) and pos > start:
                spans.append(dict(start=start, end=pos, style=style or "link", href=href or ""))

        emit(prefix)
        inline(el)
        value = "".join(parts).rstrip("\n")
        if not value.strip():
            return
        digest = sha256(value.encode()).hexdigest()[:24]
        repeated[digest] += 1
        blocks.append(dict(kind=kind, value=value, spans=spans, depth=depth, key=f"{digest}-{repeated[digest]}"))

    def walk(parent, depth=0, quote=False):
        for el in parent:
            if el.tag in ("ul", "ol"):
                for i, li in enumerate(el.findall("li"), 1):
                    paragraph(li, "list", f"{i}. " if el.tag == "ol" else "•  ", depth)
                    for child in li:
                        if child.tag in ("ul", "ol"):
                            from xml.etree.ElementTree import Element
                            wrapper = Element("div")
                            wrapper.append(child)
                            walk(wrapper, depth+1, quote)
            elif el.tag == "blockquote":
                walk(el, depth, True)
            elif el.tag == "table":
                for tr in el.iter("tr"):
                    cells = list(tr)
                    if not cells:
                        continue
                    for cell in cells[:-1]:
                        cell.tail = "    │    "
                    paragraph(tr, "table", depth=depth)
            elif el.tag == "hr":
                blocks.append(dict(kind="rule", value="", key=f"rule-{len(blocks)}", spans=[], depth=0))
            elif el.tag in ("dl", "div"):
                walk(el, depth, quote)
            else:
                paragraph(el, "quote" if quote else el.tag, depth=depth)

    walk(root)
    scope = sha256((library_id(db) + "/" + slug).encode()).hexdigest()[:32]
    return {"blocks": blocks, "scope": scope}
