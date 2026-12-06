"""
Edit a Word report in the browser.

The .docx stays the single source of truth: `render` turns it into HTML in
which every paragraph is editable, and `save` writes the edited text back
into the *same* paragraphs, so tables, fonts, bullets, letterhead margin,
images and footer are untouched. Only text, bold/italic/underline and the
font name/size of selected text are editable - enough for reporting, and it
keeps the printout identical to what the clinic's template produces.

Paragraphs are addressed by their position ("pid") in a fixed walk of the
document: body order, descending into table cells row by row. `version` (the
file's modification time) guards against the walk changing underneath an
open editor, e.g. if the report was also edited in Word meanwhile.
"""

from __future__ import annotations

import base64
import copy
import html
from html.parser import HTMLParser
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from docx.text.run import Run

EMU_PER_INCH = 914400
TWIPS_PER_INCH = 1440


class VersionConflict(Exception):
    """The file changed since it was opened in the editor."""


def version_of(path: str | Path) -> str:
    return str(Path(path).stat().st_mtime_ns)


# ---------------------------------------------------------------------------
# Walking the document
# ---------------------------------------------------------------------------

def _walk_paragraphs(container):
    """Every w:p in document order, descending into table cells."""
    for child in container.iterchildren():
        if child.tag == qn("w:p"):
            yield child
        elif child.tag == qn("w:tbl"):
            for tr in child.iterchildren(qn("w:tr")):
                for tc in tr.iterchildren(qn("w:tc")):
                    yield from _walk_paragraphs(tc)


def _paragraph_index(body) -> dict:
    return {p: i for i, p in enumerate(_walk_paragraphs(body))}


def _has_drawing(p) -> bool:
    return bool(p.findall(".//" + qn("w:drawing")))


def _is_page_break(p) -> bool:
    return any(br.get(qn("w:type")) == "page" for br in p.iter(qn("w:br")))


def _is_collapsed(p) -> bool:
    """A blank line between two tables that was deleted in the editor (see _collapse)."""
    sz = p.find(qn("w:pPr") + "/" + qn("w:rPr") + "/" + qn("w:sz"))
    return (sz is not None and sz.get(qn("w:val")) == str(_HAIRLINE_PT * 2)
            and not "".join(t.text or "" for t in p.iter(qn("w:t"))).strip())


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

_ALIGN_CLASS = {
    WD_ALIGN_PARAGRAPH.CENTER: "al-center",
    WD_ALIGN_PARAGRAPH.RIGHT: "al-right",
    WD_ALIGN_PARAGRAPH.JUSTIFY: "al-justify",
}


def _run_html(run: Run, para_pt: float | None = None) -> str:
    """A run as inline HTML. Its own font name, and a size that differs from
    the paragraph's (which the <p> already carries), become a styled span."""
    out = []
    for child in run._r.iterchildren():
        if child.tag == qn("w:t"):
            out.append(html.escape(child.text or ""))
        elif child.tag == qn("w:br") and child.get(qn("w:type")) != "page":
            out.append("<br>")
        elif child.tag == qn("w:tab"):
            out.append("&emsp;")
    text = "".join(out)
    if not text:
        return ""
    if run.underline:
        text = f"<u>{text}</u>"
    if run.italic:
        text = f"<i>{text}</i>"
    if run.bold:
        text = f"<b>{text}</b>"
    style = []
    if run.font.name:
        style.append(f"font-family:'{html.escape(run.font.name)}'")
    if run.font.size and run.font.size.pt != para_pt:
        style.append(f"font-size:{run.font.size.pt:g}pt")
    if style:
        text = f'<span style="{";".join(style)}">{text}</span>'
    return text


def _paragraph_size(paragraph: Paragraph, default_pt: float) -> float:
    for run in paragraph.runs:
        if run.font.size:
            return run.font.size.pt
    style_size = paragraph.style.font.size if paragraph.style is not None else None
    return style_size.pt if style_size else default_pt


def _image_html(doc, p) -> str:
    imgs = []
    for drawing in p.iter(qn("w:drawing")):
        blip = drawing.find(".//" + qn("a:blip"))
        extent = drawing.find(".//" + qn("wp:extent"))
        if blip is None:
            continue
        part = doc.part.related_parts.get(blip.get(qn("r:embed")))
        if part is None:
            continue
        width = int(extent.get("cx")) / EMU_PER_INCH if extent is not None else 3
        data = base64.b64encode(part.blob).decode()
        imgs.append(f'<img src="data:{part.content_type};base64,{data}" style="width:{width:.2f}in">')
    return "".join(imgs)


def _render_paragraph(doc, p, pid: int, default_pt: float) -> str:
    if _has_drawing(p):
        return f'<div class="dp-img" contenteditable="false">{_image_html(doc, p)}</div>'
    if _is_page_break(p):
        return '<div class="page-break" contenteditable="false" title="Page break"></div>'
    if _is_collapsed(p):
        return '<div class="dp-gap" contenteditable="false"></div>'
    paragraph = Paragraph(p, doc._body)
    classes = ["dp"]
    align = paragraph.alignment
    if align is None and paragraph.style is not None:
        align = paragraph.style.paragraph_format.alignment
    if align in _ALIGN_CLASS:
        classes.append(_ALIGN_CLASS[align])
    if paragraph.style is not None and paragraph.style.name.startswith("List Bullet"):
        classes.append("bullet")
    if paragraph.paragraph_format.keep_with_next:
        classes.append("kwn")  # page markers keep it with what follows, as Word does
    size = _paragraph_size(paragraph, default_pt)
    before, after = _spacing(paragraph)
    inner = "".join(_run_html(r, size) for r in paragraph.runs)
    return (f'<p class="{" ".join(classes)}" data-pid="{pid}" '
            f'style="font-size:{size:g}pt;margin:{before:g}pt 0 {after:g}pt">{inner}</p>')


def _spacing(paragraph: Paragraph) -> tuple[float, float]:
    """Space before/after in points: the paragraph's own, else its style's."""
    def pick(attr):
        for fmt in (paragraph.paragraph_format, paragraph.style.paragraph_format if paragraph.style else None):
            value = getattr(fmt, attr, None) if fmt is not None else None
            if value is not None:
                return value.pt
        return 0.0
    return pick("space_before"), pick("space_after")


def _render_table(doc, tbl, index, default_pt) -> str:
    style = tbl.find(qn("w:tblPr") + "/" + qn("w:tblStyle"))
    grid = style is not None and style.get(qn("w:val")) == "TableGrid"
    cols = [int(c.get(qn("w:w"), 0)) / TWIPS_PER_INCH
            for c in tbl.findall(qn("w:tblGrid") + "/" + qn("w:gridCol"))]
    # A table whose rows keep with the next stays on one page (see build_templates)
    first_row = tbl.find(qn("w:tr"))
    keep = first_row is not None and first_row.find(".//" + qn("w:keepNext")) is not None
    out = [f'<table class="dt{" grid" if grid else ""}{" keep" if keep else ""}"><colgroup>']
    out += [f'<col style="width:{w:.2f}in">' for w in cols]
    out.append("</colgroup>")
    for tr in tbl.iterchildren(qn("w:tr")):
        out.append("<tr>")
        for tc in tr.iterchildren(qn("w:tc")):
            span = tc.find(qn("w:tcPr") + "/" + qn("w:gridSpan"))
            colspan = f' colspan="{span.get(qn("w:val"))}"' if span is not None else ""
            valign = tc.find(qn("w:tcPr") + "/" + qn("w:vAlign"))
            va = {"center": "middle", "bottom": "bottom"}.get(valign.get(qn("w:val")) if valign is not None else "", "top")
            out.append(f'<td{colspan} style="vertical-align:{va}">{_render_blocks(doc, tc, index, default_pt)}</td>')
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def _render_blocks(doc, container, index, default_pt) -> str:
    out = []
    for child in container.iterchildren():
        if child.tag == qn("w:p"):
            out.append(_render_paragraph(doc, child, index[child], default_pt))
        elif child.tag == qn("w:tbl"):
            out.append(_render_table(doc, child, index, default_pt))
    return "".join(out)


def render(path: str | Path) -> dict:
    """HTML of the report for the editor, plus the page geometry and version."""
    doc = Document(str(path))
    body = doc.element.body
    default_pt = _default_pt(doc)
    section = doc.sections[0]
    return {
        "html": _render_blocks(doc, body, _paragraph_index(body), default_pt),
        "version": version_of(path),
        "page": {
            "width": section.page_width.inches,
            "height": section.page_height.inches,
            "top": section.top_margin.inches,
            "bottom": section.bottom_margin.inches,
            "left": section.left_margin.inches,
            "right": section.right_margin.inches,
        },
    }


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

_LINE_BREAK = ("\n", False, False, False, None, None)


def _css_font(value: str) -> str | None:
    """First family of a CSS font-family list, unquoted."""
    first = value.split(",")[0].strip().strip("'\"").strip()
    return first or None


def _css_size(value: str) -> float | None:
    """A CSS font-size in points (the editor writes pt; browsers may write px)."""
    value = value.strip().lower()
    try:
        if value.endswith("pt"):
            return round(float(value[:-2]), 1)
        if value.endswith("px"):
            return round(float(value[:-2]) * 0.75, 1)
    except ValueError:
        pass
    return None


class _Segments(HTMLParser):
    """Editor HTML -> [(text, bold, italic, underline, font, size)], "\n" for a
    line break. font/size are None where the text keeps the paragraph's own."""

    _MARKS = {"b": "b", "strong": "b", "i": "i", "em": "i", "u": "u"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        # One frame per open formatting tag: (tag, {"b"/"i"/"u"/"font"/"size": value})
        self.stack: list[tuple[str, dict]] = []
        self.segments: list[tuple] = []

    def _current(self, key):
        for _, frame in reversed(self.stack):
            if key in frame:
                return frame[key]
        return None

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.segments.append(_LINE_BREAK)
            return
        frame = {}
        if tag in self._MARKS:
            frame[self._MARKS[tag]] = True
        elif tag in ("span", "font"):
            attrs = dict(attrs)
            if tag == "font" and attrs.get("face"):
                frame["font"] = _css_font(attrs["face"])
            for decl in (attrs.get("style") or "").split(";"):
                name, _, value = decl.partition(":")
                name = name.strip().lower()
                if name == "font-family" and _css_font(value):
                    frame["font"] = _css_font(value)
                elif name == "font-size" and _css_size(value):
                    frame["size"] = _css_size(value)
        else:
            return
        self.stack.append((tag, frame))

    def handle_endtag(self, tag):
        # close the innermost open tag of this name
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i]
                break

    def handle_data(self, data):
        if data:
            self.segments.append((data.replace("\xa0", " ").replace(" ", " "),
                                  bool(self._current("b")), bool(self._current("i")),
                                  bool(self._current("u")), self._current("font"),
                                  self._current("size")))


def _segments(fragment: str) -> list[tuple]:
    parser = _Segments()
    parser.feed(fragment or "")
    parser.close()
    segs = parser.segments
    # Browsers leave a trailing <br> in edited blocks
    while segs and segs[-1][0] == "\n":
        segs.pop()
    # Merge neighbours with the same formatting
    merged: list[tuple] = []
    for seg in segs:
        if merged and seg[0] != "\n" and merged[-1][0] != "\n" and merged[-1][1:] == seg[1:]:
            merged[-1] = (merged[-1][0] + seg[0], *seg[1:])
        else:
            merged.append(seg)
    return merged


def _current_segments(doc, p) -> list:
    paragraph = Paragraph(p, doc._body)
    size = _paragraph_size(paragraph, _default_pt(doc))
    return _segments("".join(_run_html(r, size) for r in paragraph.runs))


def _default_pt(doc) -> float:
    normal = doc.styles["Normal"].font.size
    return normal.pt if normal else 11


def _set_font_name(run: Run, name: str) -> None:
    run.font.name = name
    # A theme font (e.g. the template's "minor" font) would override the name
    fonts = run._r.rPr.find(qn("w:rFonts"))
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
        fonts.attrib.pop(qn(attr), None)
    fonts.set(qn("w:cs"), name)


def _write_segments(doc, p, segments) -> None:
    """Replace the paragraph's runs, keeping the first run's font unless the
    editor gave the text its own font name or size."""
    runs = p.findall(qn("w:r"))
    base_rpr = None
    if runs and runs[0].find(qn("w:rPr")) is not None:
        base_rpr = copy.deepcopy(runs[0].find(qn("w:rPr")))
    for r in runs:
        p.remove(r)
    paragraph = Paragraph(p, doc._body)
    for text, bold, italic, underline, font, size in segments:
        r = OxmlElement("w:r")
        if base_rpr is not None:
            r.append(copy.deepcopy(base_rpr))
        p.append(r)
        run = Run(r, paragraph)
        if text == "\n":
            run.add_break()
            continue
        run.text = text
        run.bold = bold
        run.italic = italic
        run.underline = underline
        if font:
            _set_font_name(run, font)
        if size:
            run.font.size = Pt(size)


_HAIRLINE_PT = 1


def _collapse(doc, p) -> None:
    """Empty the paragraph and shrink it to a 1 pt line with no spacing."""
    _write_segments(doc, p, [])
    paragraph = Paragraph(p, doc._body)
    fmt = paragraph.paragraph_format
    fmt.space_before = fmt.space_after = Pt(0)
    fmt.line_spacing = Pt(_HAIRLINE_PT)
    # The empty line's height comes from its paragraph mark's font size
    ppr = p.get_or_add_pPr()
    rpr = ppr.find(qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        later = ppr.find(qn("w:sectPr"))
        if later is None:
            later = ppr.find(qn("w:pPrChange"))
        if later is not None:
            later.addprevious(rpr)
        else:
            ppr.append(rpr)
    for tag in ("w:sz", "w:szCs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = OxmlElement(tag)
            rpr.append(el)
        el.set(qn("w:val"), str(_HAIRLINE_PT * 2))


def save(path: str | Path, version: str, blocks: list[dict]) -> str:
    """
    Apply the editor's paragraphs to the .docx and return the new version.

    `blocks` lists every editable paragraph currently in the editor, in order:
    {"pid": int} for an existing paragraph or {"pid": null} for one added
    after the previous block ({"before": pid} when it opens a table cell),
    each with its "html". Existing paragraphs that are missing were deleted.
    """
    path = Path(path)
    if not blocks:
        raise ValueError("Nothing to save")
    if version_of(path) != version:
        raise VersionConflict()
    doc = Document(str(path))
    by_pid = {i: p for i, p in enumerate(_walk_paragraphs(doc.element.body))}

    seen = set()
    anchor = None
    for block in blocks:
        pid = block.get("pid")
        segments = _segments(block.get("html", ""))
        before = block.get("before")
        # Splitting a paragraph in the browser copies its pid; the second copy is new
        if pid is not None and int(pid) in by_pid and int(pid) not in seen:
            p = by_pid[int(pid)]
            seen.add(int(pid))
            if segments != _current_segments(doc, p):
                _write_segments(doc, p, segments)
            anchor = p
        elif before is not None and int(before) in by_pid:
            # New paragraph opening a table cell: goes before the cell's first one
            target = by_pid[int(before)]
            new = copy.deepcopy(target)
            target.addprevious(new)
            _write_segments(doc, new, segments)
            anchor = new
        elif anchor is not None:
            # New paragraph: same style as the one it follows (bullet stays bullet)
            new = copy.deepcopy(anchor)
            anchor.addnext(new)
            _write_segments(doc, new, segments)
            anchor = new

    # A table row removed in the editor: every paragraph of it is missing.
    # The row goes, unless it is the table's last or starts a vertical merge.
    pid_of = {p: i for i, p in by_pid.items()}
    removed = set()
    for tr in list(doc.element.body.iter(qn("w:tr"))):
        pids = [pid_of[p] for p in tr.iter(qn("w:p")) if p in pid_of]
        if (pids and not any(i in seen for i in pids)
                and not any(_has_drawing(by_pid[i]) for i in pids)
                and not any(v.get(qn("w:val")) == "restart" for v in tr.iter(qn("w:vMerge")))
                and len(tr.getparent().findall(qn("w:tr"))) > 1):
            tr.getparent().remove(tr)
            removed.update(pids)

    for pid, p in by_pid.items():
        if pid in seen or pid in removed or _has_drawing(p) or _is_page_break(p) or _is_collapsed(p):
            continue
        parent = p.getparent()
        prev, nxt = p.getprevious(), p.getnext()
        # A table cell must keep a paragraph; clear it instead
        if parent.tag == qn("w:tc") and len(parent.findall(qn("w:p"))) == 1:
            _write_segments(doc, p, [])
        elif prev is not None and nxt is not None and prev.tag == nxt.tag == qn("w:tbl"):
            # Without a paragraph between them Word joins two tables into one:
            # keep it, as a hairline with no spacing
            _collapse(doc, p)
        else:
            parent.remove(p)

    doc.save(str(path))
    return version_of(path)
