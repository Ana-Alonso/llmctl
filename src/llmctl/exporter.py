"""Zero-dependency Markdown (.md) and native OOXML (.docx) exporter with clickable citations."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from llmctl.i18n import tr

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DCTERMS_NS = "http://purl.org/dc/terms/"
_XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

_INVALID_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_INLINE_TOKEN_RE = re.compile(
    r"\[\[(\d+|D\d+|I\d+)\]\]\((https?://[^\s<>\"']+)\)"  # Citation link: [[1]](url)
    r"|\[([^\]\n]{1,400})\]\((https?://[^\s<>\"']+)\)"  # Standard Markdown link
    r"|(?<!\[)\[(D\d+|I\d+)\](?!\()"  # Local document/image citation badge: [D1] / [I1]
    r"|`([^`\n]+)`"  # Inline code
    r"|\*\*([^*\n]+)\*\*"  # Bold
    r"|__([^_\n]+)__"  # Bold underscore
    r"|\*([^*\n]+)\*"  # Italic
    r"|_([^_\n]+)_"  # Italic underscore
)


def _trim_balanced_url(raw_url: str) -> tuple[str, str]:
    """Handle URLs ending inside a markdown `)` when the URL itself contains balanced `(...)`."""
    url = raw_url
    trailing = ""
    while url.endswith(")") and url.count(")") > url.count("("):
        trailing = ")" + trailing
        url = url[:-1]
    return url, trailing


def normalize_markdown_citations(markdown_text: str) -> str:
    """Clean stray bracket/spacing artifacts around inline citations before export."""
    cleaned = re.sub(
        r"\[\[\[(\d+|D\d+|I\d+)\]\]\]\((https?://[^\s<>\"']+)\)",
        r"[[\1]](\2)",
        markdown_text,
    )
    cleaned = re.sub(r"(\]\(https?://[^\s<>\"']+\))(\[\[)", r"\1 \2", cleaned)
    return cleaned


def _is_hr_line(line: str) -> bool:
    st = line.strip()
    return len(st) >= 3 and st[0] in "-*_" and all(ch == st[0] for ch in st)


def _parse_heading(line: str) -> tuple[int, str] | None:
    st = line.strip()
    hashes = 0
    while hashes < len(st) and st[hashes] == "#" and hashes < 4:
        hashes += 1
    if hashes > 0 and hashes < len(st) and st[hashes] in (" ", "\t"):
        return hashes, st[hashes + 1 :].strip()
    return None


def _parse_bullet(line: str) -> str | None:
    st = line.lstrip(" \t")
    if len(st) >= 2 and st[0] in "-*+" and st[1] in (" ", "\t"):
        return st[2:].strip()
    return None


def _parse_ordered(line: str) -> str | None:
    st = line.lstrip(" \t")
    i = 0
    while i < len(st) and st[i].isdigit():
        i += 1
    if i > 0 and i + 1 < len(st) and st[i] in ".)" and st[i + 1] in (" ", "\t"):
        return st[i + 2 :].strip()
    return None


def _is_table_sep(line: str) -> bool:
    st = line.strip()
    if "|" not in st:
        return False
    cells = [c.strip() for c in st.strip("|").split("|")]
    if len(cells) < 2:
        return False
    for cell in cells:
        core = cell.strip(":")
        if len(core) < 3 or any(ch != "-" for ch in core):
            return False
    return True


def _clean_xml_text(text: str) -> str:
    return _INVALID_XML_CHARS_RE.sub("", text)


def _w(tag: str) -> str:
    return f"{{{_W_NS}}}{tag}"


def _r(tag: str) -> str:
    return f"{{{_R_NS}}}{tag}"


def _sub(parent: ET.Element, tag: str, attrib: dict[str, str] | None = None) -> ET.Element:
    return ET.SubElement(parent, tag, attrib or {})


class _HyperlinkRegistry:
    """Tracks external hyperlink URLs and allocates stable OOXML relationship IDs."""

    def __init__(self, start_id: int = 3) -> None:
        self._next_id = start_id
        self._url_to_rid: dict[str, str] = {}

    def register(self, url: str) -> str:
        cleaned = _clean_xml_text(url.strip())
        if cleaned in self._url_to_rid:
            return self._url_to_rid[cleaned]
        rid = f"rId{self._next_id}"
        self._next_id += 1
        self._url_to_rid[cleaned] = rid
        return rid

    def items(self) -> list[tuple[str, str]]:
        return [(rid, url) for url, rid in self._url_to_rid.items()]


def _append_run(
    parent: ET.Element,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    code: bool = False,
    color: str | None = None,
    underline: bool = False,
    superscript: bool = False,
    size_half_pt: int | None = None,
) -> ET.Element:
    run = _sub(parent, _w("r"))
    if bold or italic or code or color or underline or superscript or size_half_pt:
        rpr = _sub(run, _w("rPr"))
        if code:
            _sub(
                rpr,
                _w("rFonts"),
                {_w("ascii"): "Consolas", _w("hAnsi"): "Consolas", _w("cs"): "Consolas"},
            )
            _sub(rpr, _w("shd"), {_w("val"): "clear", _w("color"): "auto", _w("fill"): "F1F5F9"})
        if bold:
            _sub(rpr, _w("b"))
        if italic:
            _sub(rpr, _w("i"))
        if underline:
            _sub(rpr, _w("u"), {_w("val"): "single"})
        if color:
            _sub(rpr, _w("color"), {_w("val"): color})
        if superscript:
            _sub(rpr, _w("vertAlign"), {_w("val"): "superscript"})
        if size_half_pt:
            _sub(rpr, _w("sz"), {_w("val"): str(size_half_pt)})
            _sub(rpr, _w("szCs"), {_w("val"): str(size_half_pt)})

    t_el = _sub(run, _w("t"))
    cleaned = _clean_xml_text(text)
    if cleaned.startswith(" ") or cleaned.endswith(" ") or "  " in cleaned:
        t_el.set(f"{{{_XML_NS}}}space", "preserve")
    t_el.text = cleaned
    return run


def _append_inline_runs(
    para: ET.Element,
    text: str,
    links: _HyperlinkRegistry,
    *,
    base_bold: bool = False,
    base_color: str | None = None,
) -> None:
    text = normalize_markdown_citations(text)
    pos = 0
    prev_was_cite = False
    for match in _INLINE_TOKEN_RE.finditer(text):
        start, end = match.span()
        if start > pos:
            _append_run(para, text[pos:start], bold=base_bold, color=base_color)
            prev_was_cite = False
        pos = end

        cite_num, cite_url = match.group(1), match.group(2)
        link_label, link_url = match.group(3), match.group(4)
        local_cite = match.group(5)
        code_txt = match.group(6)
        bold_txt = match.group(7) or match.group(8)
        italic_txt = match.group(9) or match.group(10)

        if cite_num and cite_url:
            clean_url, trailing = _trim_balanced_url(cite_url)
            if prev_was_cite:
                _append_run(para, " ", superscript=True, size_half_pt=14)
            rid = links.register(clean_url)
            hl = _sub(para, _w("hyperlink"), {_r("id"): rid, _w("history"): "1"})
            _append_run(
                hl,
                f"[{cite_num}]",
                bold=True,
                color="1A73E8",
                superscript=True,
                size_half_pt=16,
            )
            if trailing:
                _append_run(para, trailing, bold=base_bold, color=base_color)
            prev_was_cite = not bool(trailing)
        elif local_cite:
            if prev_was_cite:
                _append_run(para, " ", superscript=True, size_half_pt=14)
            _append_run(
                para,
                f"[{local_cite}]",
                bold=True,
                color="475569",
                superscript=True,
                size_half_pt=16,
            )
            prev_was_cite = True
        elif link_label and link_url:
            clean_url, trailing = _trim_balanced_url(link_url)
            rid = links.register(clean_url)
            hl = _sub(para, _w("hyperlink"), {_r("id"): rid, _w("history"): "1"})
            _append_run(hl, link_label, bold=base_bold, color="1A73E8", underline=True)
            if trailing:
                _append_run(para, trailing, bold=base_bold, color=base_color)
            prev_was_cite = False
        elif code_txt is not None:
            _append_run(para, code_txt, code=True, size_half_pt=19)
            prev_was_cite = False
        elif bold_txt is not None:
            _append_run(para, bold_txt, bold=True, color=base_color)
            prev_was_cite = False
        elif italic_txt is not None:
            _append_run(para, italic_txt, bold=base_bold, italic=True, color=base_color)
            prev_was_cite = False

    if pos < len(text):
        _append_run(para, text[pos:], bold=base_bold, color=base_color)


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _add_paragraph(
    body: ET.Element,
    text: str,
    links: _HyperlinkRegistry,
    *,
    style: str | None = None,
    num_id: int | None = None,
    quote: bool = False,
) -> ET.Element:
    p = _sub(body, _w("p"))
    ppr = _sub(p, _w("pPr"))
    if style:
        _sub(ppr, _w("pStyle"), {_w("val"): style})
    if num_id is not None:
        numpr = _sub(ppr, _w("numPr"))
        _sub(numpr, _w("ilvl"), {_w("val"): "0"})
        _sub(numpr, _w("numId"), {_w("val"): str(num_id)})
    if quote:
        pbdr = _sub(ppr, _w("pBdr"))
        _sub(
            pbdr,
            _w("left"),
            {_w("val"): "single", _w("sz"): "18", _w("space"): "8", _w("color"): "1A73E8"},
        )
        _sub(ppr, _w("ind"), {_w("left"): "360"})
        _sub(ppr, _w("shd"), {_w("val"): "clear", _w("color"): "auto", _w("fill"): "F8FAFC"})
    _append_inline_runs(p, text, links, base_color="334155" if quote else None)
    return p


def _add_code_block(body: ET.Element, lines: list[str]) -> None:
    p = _sub(body, _w("p"))
    ppr = _sub(p, _w("pPr"))
    _sub(ppr, _w("spacing"), {_w("before"): "120", _w("after"): "120", _w("line"): "240"})
    _sub(ppr, _w("ind"), {_w("left"): "240", _w("right"): "240"})
    _sub(ppr, _w("shd"), {_w("val"): "clear", _w("color"): "auto", _w("fill"): "F1F5F9"})
    pbdr = _sub(ppr, _w("pBdr"))
    _sub(
        pbdr,
        _w("left"),
        {_w("val"): "single", _w("sz"): "12", _w("space"): "6", _w("color"): "64748B"},
    )
    for idx, line in enumerate(lines):
        if idx > 0:
            br_run = _sub(p, _w("r"))
            _sub(br_run, _w("br"))
        _append_run(p, line or " ", code=True, size_half_pt=18)


def _add_horizontal_rule(body: ET.Element) -> None:
    p = _sub(body, _w("p"))
    ppr = _sub(p, _w("pPr"))
    pbdr = _sub(ppr, _w("pBdr"))
    _sub(
        pbdr,
        _w("bottom"),
        {_w("val"): "single", _w("sz"): "6", _w("space"): "1", _w("color"): "CBD5E1"},
    )


def _add_table(body: ET.Element, rows: list[list[str]], links: _HyperlinkRegistry) -> None:
    if not rows:
        return
    max_cols = max(len(r) for r in rows)
    tbl = _sub(body, _w("tbl"))
    tbl_pr = _sub(tbl, _w("tblPr"))
    _sub(tbl_pr, _w("tblW"), {_w("w"): "9360", _w("type"): "dxa"})
    borders = _sub(tbl_pr, _w("tblBorders"))
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        _sub(
            borders,
            _w(side),
            {_w("val"): "single", _w("sz"): "4", _w("space"): "0", _w("color"): "CBD5E1"},
        )
    cell_mar = _sub(tbl_pr, _w("tblCellMar"))
    for side, val in (("top", "80"), ("bottom", "80"), ("left", "120"), ("right", "120")):
        _sub(cell_mar, _w(side), {_w("w"): val, _w("type"): "dxa"})

    for row_idx, row in enumerate(rows):
        tr_el = _sub(tbl, _w("tr"))
        is_header = row_idx == 0
        if is_header:
            tr_pr = _sub(tr_el, _w("trPr"))
            _sub(tr_pr, _w("tblHeader"))
        padded = row + [""] * (max_cols - len(row))
        for cell_txt in padded:
            tc = _sub(tr_el, _w("tc"))
            tc_pr = _sub(tc, _w("tcPr"))
            if is_header:
                _sub(
                    tc_pr,
                    _w("shd"),
                    {_w("val"): "clear", _w("color"): "auto", _w("fill"): "E2E8F0"},
                )
            p = _sub(tc, _w("p"))
            ppr = _sub(p, _w("pPr"))
            _sub(ppr, _w("spacing"), {_w("before"): "20", _w("after"): "20"})
            _append_inline_runs(
                p,
                cell_txt,
                links,
                base_bold=is_header,
                base_color="0F172A" if is_header else None,
            )


def _build_styles_xml() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{_W_NS}">'
        "<w:docDefaults>"
        "<w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>'
        '<w:sz w:val="22"/><w:szCs w:val="22"/>'
        '<w:color w:val="1E293B"/>'
        "</w:rPr></w:rPrDefault>"
        "<w:pPrDefault><w:pPr>"
        '<w:spacing w:after="120" w:line="276" w:lineRule="auto"/>'
        "</w:pPr></w:pPrDefault>"
        "</w:docDefaults>"
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="280" w:after="120"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="0F172A"/><w:sz w:val="36"/><w:szCs w:val="36"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading2">'
        '<w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="100"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1E3A8A"/><w:sz w:val="30"/><w:szCs w:val="30"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading3">'
        '<w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="180" w:after="80"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1D4ED8"/><w:sz w:val="26"/><w:szCs w:val="26"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading4">'
        '<w:name w:val="heading 4"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="140" w:after="60"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="334155"/><w:sz w:val="23"/><w:szCs w:val="23"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Subtitle">'
        '<w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:spacing w:before="0" w:after="200"/></w:pPr>'
        '<w:rPr><w:i/><w:color w:val="64748B"/><w:sz w:val="20"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="ListParagraph">'
        '<w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:ind w:left="420"/><w:spacing w:after="60"/></w:pPr>'
        "</w:style>"
        "</w:styles>"
    ).encode()


def _build_numbering_xml() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:numbering xmlns:w="{_W_NS}">'
        '<w:abstractNum w:abstractNumId="0">'
        '<w:lvl w:ilvl="0">'
        '<w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/>'
        '<w:lvlJc w:val="left"/>'
        '<w:pPr><w:ind w:left="480" w:hanging="240"/></w:pPr>'
        "</w:lvl>"
        "</w:abstractNum>"
        '<w:abstractNum w:abstractNumId="1">'
        '<w:lvl w:ilvl="0">'
        '<w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/>'
        '<w:lvlJc w:val="left"/>'
        '<w:pPr><w:ind w:left="480" w:hanging="240"/></w:pPr>'
        "</w:lvl>"
        "</w:abstractNum>"
        '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
        "</w:numbering>"
    ).encode()


def _build_content_types_xml() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{_CT_NS}">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.styles+xml"/>'
        '<Override PartName="/word/numbering.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.numbering+xml"/>'
        '<Override PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>"
    ).encode()


def _build_root_rels_xml() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_PKG_REL_NS}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/package/2006/relationships/'
        'metadata/core-properties" '
        'Target="docProps/core.xml"/>'
        "</Relationships>"
    ).encode()


def _build_doc_rels_xml(links: _HyperlinkRegistry) -> bytes:
    root = ET.Element("Relationships", {"xmlns": _PKG_REL_NS})
    ET.SubElement(
        root,
        "Relationship",
        {
            "Id": "rId1",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
            "Target": "styles.xml",
        },
    )
    ET.SubElement(
        root,
        "Relationship",
        {
            "Id": "rId2",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering",
            "Target": "numbering.xml",
        },
    )
    for rid, url in links.items():
        ET.SubElement(
            root,
            "Relationship",
            {
                "Id": rid,
                "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                "Target": url,
                "TargetMode": "External",
            },
        )
    return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + ET.tostring(
        root, encoding="utf-8"
    )


def _build_core_props_xml(title: str) -> bytes:
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    ET.register_namespace("cp", _CP_NS)
    ET.register_namespace("dc", _DC_NS)
    ET.register_namespace("dcterms", _DCTERMS_NS)
    ET.register_namespace("xsi", _XSI_NS)
    root = ET.Element(f"{{{_CP_NS}}}coreProperties")
    t_el = ET.SubElement(root, f"{{{_DC_NS}}}title")
    t_el.text = _clean_xml_text(title or "llmctl Deep Research Report")
    c_el = ET.SubElement(root, f"{{{_DC_NS}}}creator")
    c_el.text = "llmctl Deep Research"
    cr_el = ET.SubElement(
        root, f"{{{_DCTERMS_NS}}}created", {f"{{{_XSI_NS}}}type": "dcterms:W3CDTF"}
    )
    cr_el.text = now
    md_el = ET.SubElement(
        root, f"{{{_DCTERMS_NS}}}modified", {f"{{{_XSI_NS}}}type": "dcterms:W3CDTF"}
    )
    md_el.text = now
    return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + ET.tostring(
        root, encoding="utf-8"
    )


def build_docx_bytes(
    markdown_text: str,
    *,
    title: str = "",
    subtitle: str = "",
) -> bytes:
    """Compile Markdown into a valid, styled OOXML (.docx) binary with clickable citations."""
    ET.register_namespace("w", _W_NS)
    ET.register_namespace("r", _R_NS)

    doc = ET.Element(_w("document"))
    body = _sub(doc, _w("body"))
    links = _HyperlinkRegistry(start_id=3)

    lines = markdown_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    first_nonempty = next((ln.strip() for ln in lines if ln.strip()), "")
    if title and not first_nonempty.startswith("# "):
        _add_paragraph(body, title, links, style="Heading1")
    if subtitle:
        _add_paragraph(body, subtitle, links, style="Subtitle")

    idx = 0
    total = len(lines)
    while idx < total:
        raw = lines[idx]
        stripped = raw.strip()

        if not stripped:
            idx += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            code_lines: list[str] = []
            idx += 1
            while idx < total and not lines[idx].strip().startswith("```"):
                code_lines.append(lines[idx])
                idx += 1
            if idx < total:
                idx += 1
            _add_code_block(body, code_lines)
            continue

        # Horizontal rule
        if _is_hr_line(stripped):
            _add_horizontal_rule(body)
            idx += 1
            continue

        # Heading H1..H4
        hm = _parse_heading(stripped)
        if hm:
            level, h_text = hm
            _add_paragraph(body, h_text, links, style=f"Heading{level}")
            idx += 1
            continue

        # GFM table (header row + separator row)
        if "|" in stripped and idx + 1 < total and _is_table_sep(lines[idx + 1]):
            table_rows = [_split_table_row(stripped)]
            idx += 2
            while idx < total and "|" in lines[idx] and lines[idx].strip():
                table_rows.append(_split_table_row(lines[idx]))
                idx += 1
            _add_table(body, table_rows, links)
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_parts: list[str] = []
            while idx < total and lines[idx].strip().startswith(">"):
                q_parts.append(lines[idx].strip().lstrip(">").strip())
                idx += 1
            _add_paragraph(body, " ".join(q_parts), links, quote=True)
            continue

        # Bullet list item
        bullet_txt = _parse_bullet(raw)
        if bullet_txt is not None:
            _add_paragraph(body, bullet_txt, links, style="ListParagraph", num_id=1)
            idx += 1
            continue

        # Numbered list item
        ordered_txt = _parse_ordered(raw)
        if ordered_txt is not None:
            _add_paragraph(body, ordered_txt, links, style="ListParagraph", num_id=2)
            idx += 1
            continue

        # Normal paragraph (coalesce consecutive plain lines)
        para_parts: list[str] = [stripped]
        idx += 1
        while idx < total:
            nxt = lines[idx]
            ns = nxt.strip()
            if (
                not ns
                or ns.startswith(("```", ">", "#"))
                or _is_hr_line(ns)
                or _parse_bullet(nxt) is not None
                or _parse_ordered(nxt) is not None
                or ("|" in ns and idx + 1 < total and _is_table_sep(lines[idx + 1]))
            ):
                break
            para_parts.append(ns)
            idx += 1
        _add_paragraph(body, " ".join(para_parts), links)

    # Page layout (A4 / standard margins)
    sect = _sub(body, _w("sectPr"))
    _sub(sect, _w("pgSz"), {_w("w"): "11906", _w("h"): "16838"})
    _sub(
        sect,
        _w("pgMar"),
        {
            _w("top"): "1440",
            _w("right"): "1440",
            _w("bottom"): "1440",
            _w("left"): "1440",
            _w("header"): "720",
            _w("footer"): "720",
        },
    )

    doc_xml = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + ET.tostring(
        doc, encoding="utf-8"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _build_content_types_xml())
        zf.writestr("_rels/.rels", _build_root_rels_xml())
        zf.writestr("docProps/core.xml", _build_core_props_xml(title))
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/styles.xml", _build_styles_xml())
        zf.writestr("word/numbering.xml", _build_numbering_xml())
        zf.writestr("word/_rels/document.xml.rels", _build_doc_rels_xml(links))
    return buf.getvalue()


def export_markdown(markdown_text: str, destination: Path) -> Path:
    """Write *markdown_text* as UTF-8 Markdown to *destination*."""
    dest = destination.expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    cleaned = normalize_markdown_citations(markdown_text).rstrip() + "\n"
    dest.write_text(cleaned, encoding="utf-8")
    return dest


def export_docx(
    markdown_text: str,
    destination: Path,
    *,
    title: str = "",
    subtitle: str = "",
) -> Path:
    """Compile *markdown_text* to OOXML (.docx) and write to *destination*."""
    dest = destination.expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(build_docx_bytes(markdown_text, title=title, subtitle=subtitle))
    return dest


def export_report(
    markdown_text: str,
    destination: Path,
    *,
    fmt: str | None = None,
    title: str = "",
    subtitle: str = "",
) -> Path:
    """Export Markdown report to `.md` or `.docx` (inferred from *fmt* or file extension)."""
    dest = destination.expanduser()
    chosen = (fmt or dest.suffix.lstrip(".") or "md").strip().lower()
    if chosen in {"docx", "doc"}:
        return export_docx(markdown_text, dest, title=title, subtitle=subtitle)
    if chosen in {"md", "markdown", "txt"}:
        return export_markdown(markdown_text, dest)
    raise ValueError(
        tr(
            "Formato de exportación no soportado: '{fmt}'. Usa .md o .docx.",
            "Unsupported export format: '{fmt}'. Use .md or .docx.",
            fmt=chosen,
        )
    )
