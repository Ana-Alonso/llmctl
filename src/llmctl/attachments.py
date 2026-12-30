"""Zero-dependency multi-format document & image ingestion (PDF, DOCX, XLSX, PPTX, ODT, images)."""

from __future__ import annotations

import base64
import io
import mimetypes
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from llmctl.i18n import tr
from llmctl.web_search import extract_readable_html

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
MAX_PDF_VISION_PAGES = 6
MAX_DIRECTORY_FILES = 20

IMAGE_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}

TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".md",
        ".markdown",
        ".txt",
        ".rst",
        ".csv",
        ".tsv",
        ".json",
        ".jsonl",
        ".yaml",
        ".yml",
        ".toml",
        ".xml",
        ".ini",
        ".cfg",
        ".conf",
        ".log",
        ".py",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".jsx",
        ".rs",
        ".go",
        ".c",
        ".h",
        ".cpp",
        ".hpp",
        ".java",
        ".kt",
        ".rb",
        ".php",
        ".sh",
        ".bash",
        ".zsh",
        ".ps1",
        ".sql",
        ".css",
        ".scss",
        ".tex",
        ".bib",
    }
)

SUPPORTED_EXTENSIONS_DISPLAY = (
    ".pdf, .docx, .md, .txt, .xlsx, .pptx, .odt, .ods, .odp, .epub, .html, .csv, .json, "
    "código, .png, .jpg, .webp, .gif"
)


class AttachmentError(ValueError):
    """Raised when an attachment cannot be safely read or exceeds limits."""


@dataclass
class Attachment:
    """Normalized document or image attachment usable in chat, Deep Research, and Web UI."""

    name: str
    kind: Literal["document", "image"]
    mime_type: str
    text: str = ""
    data_url: str = ""
    size_bytes: int = 0
    source_path: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return len(self.text.split()) if self.text else 0

    def to_summary_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "char_count": len(self.text),
            "word_count": self.word_count,
            "preview": self.text[:280] if self.text else "",
            "source_path": self.source_path,
            "warnings": list(self.warnings),
        }

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["word_count"] = self.word_count
        return data


def is_image_filename(filename: str) -> bool:
    return Path(filename).suffix.lower() in IMAGE_EXTENSIONS


def guess_image_mime(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return IMAGE_EXTENSIONS[ext]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed if guessed and guessed.startswith("image/") else "image/png"


def _open_zip_safely(data: bytes, filename: str) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), mode="r")
    except zipfile.BadZipFile as exc:
        raise AttachmentError(
            tr(
                "Archivo ZIP/Office dañado o inválido: {name}",
                "Corrupt or invalid ZIP/Office archive: {name}",
                name=filename,
            )
        ) from exc

    total_uncompressed = sum(max(0, info.file_size) for info in zf.infolist())
    if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
        zf.close()
        raise AttachmentError(
            tr(
                "Archivo '{name}' excede el límite seguro descomprimido ({mb} MB).",
                "Archive '{name}' exceeds safe uncompressed limit ({mb} MB).",
                name=filename,
                mb=MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024),
            )
        )
    return zf


def _read_zip_member_safely(
    zf: zipfile.ZipFile,
    member: str,
    filename: str,
    *,
    max_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES,
) -> bytes:
    """Read a ZIP member with an actual decompressed-byte cap (immune to forged headers)."""
    with zf.open(member) as fh:
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise AttachmentError(
            tr(
                "Archivo '{name}' excede el límite seguro descomprimido ({mb} MB).",
                "Archive '{name}' exceeds safe uncompressed limit ({mb} MB).",
                name=filename,
                mb=max_bytes // (1024 * 1024),
            )
        )
    return raw


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _extract_docx_text(data: bytes, filename: str) -> str:
    with _open_zip_safely(data, filename) as zf:
        if "word/document.xml" not in zf.namelist():
            raise AttachmentError(f"word/document.xml no encontrado en {filename}")
        xml_bytes = _read_zip_member_safely(zf, "word/document.xml", filename)

    root = ET.fromstring(xml_bytes)  # noqa: S314
    body = next((el for el in root.iter() if _local_tag(el.tag) == "body"), root)
    lines: list[str] = []
    for child in list(body):
        tag = _local_tag(child.tag)
        if tag == "p":
            texts = [t.text for t in child.iter() if _local_tag(t.tag) == "t" and t.text]
            para = "".join(texts).strip()
            if para:
                lines.append(para)
        elif tag == "tbl":
            for row in child:
                if _local_tag(row.tag) != "tr":
                    continue
                cells: list[str] = []
                for cell in row:
                    if _local_tag(cell.tag) != "tc":
                        continue
                    cell_txt = " ".join(
                        "".join(
                            t.text for t in p.iter() if _local_tag(t.tag) == "t" and t.text
                        ).strip()
                        for p in cell
                        if _local_tag(p.tag) == "p"
                    ).strip()
                    cells.append(cell_txt)
                if any(cells):
                    lines.append("| " + " | ".join(cells) + " |")
    return "\n\n".join(lines).strip()


def _extract_xlsx_text(data: bytes, filename: str) -> str:
    with _open_zip_safely(data, filename) as zf:
        names = set(zf.namelist())
        remaining = MAX_ZIP_UNCOMPRESSED_BYTES
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_raw = _read_zip_member_safely(
                zf, "xl/sharedStrings.xml", filename, max_bytes=remaining
            )
            remaining -= len(ss_raw)
            ss_root = ET.fromstring(ss_raw)  # noqa: S314
            for si in ss_root:
                if _local_tag(si.tag) != "si":
                    continue
                shared_strings.append(
                    "".join(t.text for t in si.iter() if _local_tag(t.tag) == "t" and t.text)
                )

        sheet_names = sorted(
            [n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
            key=lambda s: int(re.findall(r"\d+", s)[-1]),
        )
        sections: list[str] = []
        for idx, sname in enumerate(sheet_names, start=1):
            s_raw = _read_zip_member_safely(zf, sname, filename, max_bytes=remaining)
            remaining -= len(s_raw)
            s_root = ET.fromstring(s_raw)  # noqa: S314
            rows_md: list[list[str]] = []
            for row in s_root.iter():
                if _local_tag(row.tag) != "row":
                    continue
                vals: list[str] = []
                for cell in row:
                    if _local_tag(cell.tag) != "c":
                        continue
                    ctype = cell.attrib.get("t", "")
                    val = ""
                    if ctype == "inlineStr":
                        val = "".join(
                            t.text for t in cell.iter() if _local_tag(t.tag) == "t" and t.text
                        )
                    else:
                        v_el = next((c for c in cell if _local_tag(c.tag) == "v"), None)
                        raw_v = (v_el.text or "").strip() if v_el is not None else ""
                        if ctype == "s" and raw_v.isdigit():
                            s_idx = int(raw_v)
                            val = shared_strings[s_idx] if s_idx < len(shared_strings) else raw_v
                        else:
                            val = raw_v
                    vals.append(val.replace("\n", " ").strip())
                if any(vals):
                    rows_md.append(vals)
            if rows_md:
                max_cols = max(len(r) for r in rows_md)
                padded = [r + [""] * (max_cols - len(r)) for r in rows_md]
                table_lines = [
                    f"### Sheet {idx}",
                    "| " + " | ".join(padded[0]) + " |",
                    "| " + " | ".join("---" for _ in range(max_cols)) + " |",
                    *("| " + " | ".join(r) + " |" for r in padded[1:]),
                ]
                sections.append("\n".join(table_lines))
    return "\n\n".join(sections).strip()


def _extract_pptx_text(data: bytes, filename: str) -> str:
    with _open_zip_safely(data, filename) as zf:
        slides = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.findall(r"\d+", s)[-1]),
        )
        remaining = MAX_ZIP_UNCOMPRESSED_BYTES
        parts: list[str] = []
        for idx, sname in enumerate(slides, start=1):
            s_raw = _read_zip_member_safely(zf, sname, filename, max_bytes=remaining)
            remaining -= len(s_raw)
            root = ET.fromstring(s_raw)  # noqa: S314
            texts = [el.text.strip() for el in root.iter() if _local_tag(el.tag) == "t" and el.text]
            body = "\n".join(t for t in texts if t)
            if body:
                parts.append(f"### Slide {idx}\n{body}")
    return "\n\n".join(parts).strip()


def _extract_odf_text(data: bytes, filename: str) -> str:
    with _open_zip_safely(data, filename) as zf:
        if "content.xml" not in zf.namelist():
            raise AttachmentError(f"content.xml no encontrado en {filename}")
        root = ET.fromstring(_read_zip_member_safely(zf, "content.xml", filename))  # noqa: S314
    lines: list[str] = []
    for el in root.iter():
        if _local_tag(el.tag) in {"p", "h"}:
            txt = "".join(el.itertext()).strip()
            if txt:
                lines.append(txt)
    return "\n\n".join(lines).strip()


def _extract_epub_text(data: bytes, filename: str) -> str:
    with _open_zip_safely(data, filename) as zf:
        html_entries = sorted(
            n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm"))
        )
        remaining = MAX_ZIP_UNCOMPRESSED_BYTES
        parts: list[str] = []
        for entry in html_entries:
            raw_bytes = _read_zip_member_safely(zf, entry, filename, max_bytes=remaining)
            remaining -= len(raw_bytes)
            raw = raw_bytes.decode("utf-8", errors="replace")
            _, text = extract_readable_html(raw, max_chars=25_000)
            if text:
                parts.append(text)
    return "\n\n".join(parts).strip()


def _unescape_pdf_literal(raw: bytes) -> str:
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == 0x5C and i + 1 < n:  # backslash
            nxt = raw[i + 1]
            mapping = {
                ord("n"): 0x0A,
                ord("r"): 0x0D,
                ord("t"): 0x09,
                ord("b"): 0x08,
                ord("f"): 0x0C,
                ord("("): ord("("),
                ord(")"): ord(")"),
                ord("\\"): ord("\\"),
            }
            if nxt in mapping:
                out.append(mapping[nxt])
                i += 2
                continue
            if 0x30 <= nxt <= 0x37:
                oct_digits = bytes(raw[i + 1 : i + 4])
                m = re.match(rb"^[0-7]{1,3}", oct_digits)
                if m:
                    out.append(int(m.group(0), 8) & 0xFF)
                    i += 1 + len(m.group(0))
                    continue
            i += 1
        else:
            out.append(ch)
            i += 1
    if out.startswith((b"\xfe\xff", b"\xff\xfe")):
        return out.decode("utf-16", errors="replace")
    return out.decode("latin-1", errors="replace")


def _decode_pdf_hex(hex_bytes: bytes) -> str:
    cleaned = re.sub(rb"\s+", b"", hex_bytes)
    if len(cleaned) % 2 == 1:
        cleaned += b"0"
    try:
        raw = bytes.fromhex(cleaned.decode("ascii"))
    except ValueError:
        return ""
    if raw.startswith((b"\xfe\xff", b"\xff\xfe")):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("latin-1", errors="replace")


def _iter_pdf_streams(data: bytes) -> list[bytes]:
    """Extract raw PDF `stream ... endstream` payloads in linear O(n) time."""
    out: list[bytes] = []
    pos = 0
    total = len(data)
    while pos < total:
        s_idx = data.find(b"stream", pos)
        if s_idx < 0:
            break
        after = s_idx + 6
        if after < total and data[after : after + 2] == b"\r\n":
            start = after + 2
        elif after < total and data[after : after + 1] == b"\n":
            start = after + 1
        else:
            pos = after
            continue
        e_idx = data.find(b"endstream", start)
        if e_idx < 0:
            break
        chunk = data[start:e_idx]
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        elif chunk.endswith(b"\n"):
            chunk = chunk[:-1]
        out.append(chunk)
        pos = e_idx + 9
    return out


def _scan_pdf_text_block(block: bytes) -> list[str]:
    """Scan literal `(...)` and hex `<...>` PDF strings inside a BT..ET block in O(n) time."""
    pieces: list[str] = []
    i = 0
    n = len(block)
    while i < n:
        ch = block[i]
        if ch == 40:  # '('
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if block[j] == 92:  # '\\'
                    j += 2
                    continue
                if block[j] == 40:
                    depth += 1
                elif block[j] == 41:
                    depth -= 1
                j += 1
            if depth == 0:
                pieces.append(_unescape_pdf_literal(block[i + 1 : j - 1]))
            i = j
        elif ch == 60 and (i + 1 >= n or block[i + 1] != 60):  # single '<'
            end = block.find(b">", i + 1)
            if end > i + 1:
                candidate = block[i + 1 : end]
                if all(c in b"0123456789abcdefABCDEF \t\r\n" for c in candidate):
                    pieces.append(_decode_pdf_hex(candidate))
                i = end + 1
            else:
                i += 1
        else:
            i += 1
    return pieces


_MAX_PDF_DECOMPRESSED_BYTES = 16 * 1024 * 1024


def _decompress_pdf_stream_bounded(raw_stream: bytes, max_bytes: int) -> bytes | None:
    """Decompress a FlateDecode PDF stream without allowing unbounded memory expansion."""
    if max_bytes <= 0:
        return b""
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            dobj = zlib.decompressobj(wbits)
            out = dobj.decompress(raw_stream, max_bytes + 1)
            if len(out) > max_bytes or dobj.unconsumed_tail:
                raise AttachmentError(
                    tr(
                        "El PDF excede el límite seguro descomprimido ({mb} MB).",
                        "PDF exceeds safe uncompressed limit ({mb} MB).",
                        mb=max(1, _MAX_PDF_DECOMPRESSED_BYTES // (1024 * 1024)),
                    )
                )
            return out
        except zlib.error:
            continue
    return None


def _extract_pdf_text_stdlib(data: bytes) -> str:
    """Best-effort pure-Python PDF text extractor (bounded zlib FlateDecode + BT..ET scanner)."""
    streams: list[bytes] = []
    remaining = _MAX_PDF_DECOMPRESSED_BYTES
    for raw_stream in _iter_pdf_streams(data):
        decompressed = _decompress_pdf_stream_bounded(raw_stream, remaining)
        if decompressed is not None:
            remaining -= len(decompressed)
            streams.append(decompressed)
        else:
            streams.append(raw_stream)

    extracted_blocks: list[str] = []
    for stream in streams:
        pos = 0
        slen = len(stream)
        while pos < slen:
            bt_idx = stream.find(b"BT", pos)
            if bt_idx < 0:
                break
            et_idx = stream.find(b"ET", bt_idx + 2)
            if et_idx < 0:
                break
            block = stream[bt_idx + 2 : et_idx]
            pos = et_idx + 2
            if not any(op in block for op in (b"Tj", b"TJ", b"'", b'"')):
                continue
            pieces = _scan_pdf_text_block(block)
            line = " ".join("".join(pieces).split()).strip()
            if line:
                extracted_blocks.append(line)
    return "\n".join(extracted_blocks).strip()


def _text_quality_is_poor(text: str) -> bool:
    stripped = text.strip()
    if len(stripped) < 40:
        return True
    alnum = sum(1 for ch in stripped if ch.isalnum() or ch.isspace() or ch in ".,;:!?()-/")
    return (alnum / max(1, len(stripped))) < 0.55


def _extract_pdf_with_pdftotext(data: bytes, source_path: Path | None) -> str | None:
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    tmp_file: Path | None = None
    try:
        if source_path and source_path.is_file():
            target = source_path
        else:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                tf.write(data)
                tmp_file = Path(tf.name)
            target = tmp_file
        proc = subprocess.run(
            [exe, "-enc", "UTF-8", "--", str(target), "-"],
            capture_output=True,
            text=True,
            timeout=15.0,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        return None
    finally:
        if tmp_file is not None:
            tmp_file.unlink(missing_ok=True)
    return None


def _render_pdf_pages_for_vision(
    data: bytes,
    filename: str,
    source_path: Path | None,
    *,
    max_pages: int = MAX_PDF_VISION_PAGES,
) -> list[Attachment]:
    exe = shutil.which("pdftoppm")
    if not exe:
        return []
    rendered: list[Attachment] = []
    with tempfile.TemporaryDirectory(prefix="llmctl-pdf-") as tmpdir:
        tmp_root = Path(tmpdir)
        if source_path and source_path.is_file():
            pdf_target = source_path
        else:
            pdf_target = tmp_root / "input.pdf"
            pdf_target.write_bytes(data)
        prefix = tmp_root / "page"
        try:
            proc = subprocess.run(
                [
                    exe,
                    "-png",
                    "-r",
                    "120",
                    "-f",
                    "1",
                    "-l",
                    str(max_pages),
                    "--",
                    str(pdf_target),
                    str(prefix),
                ],
                capture_output=True,
                timeout=20.0,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError):
            return []
        if proc.returncode != 0:
            return []
        for idx, png_path in enumerate(sorted(tmp_root.glob("page-*.png")), start=1):
            png_bytes = png_path.read_bytes()
            b64 = base64.b64encode(png_bytes).decode("ascii")
            rendered.append(
                Attachment(
                    name=f"{Path(filename).stem}-p{idx}.png",
                    kind="image",
                    mime_type="image/png",
                    data_url=f"data:image/png;base64,{b64}",
                    size_bytes=len(png_bytes),
                    source_path=str(source_path) if source_path else filename,
                )
            )
    return rendered


def _extract_eml_text(data: bytes) -> str:
    """Extract headers and plain/HTML body from an RFC-822 `.eml` email file (stdlib)."""
    import email
    from email import policy as email_policy

    msg = email.message_from_bytes(data, policy=email_policy.default)
    headers = []
    for k in ("Subject", "From", "To", "Date"):
        v = msg.get(k)
        if v:
            headers.append(f"**{k}:** {v}")
    body_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype == "text/plain":
                payload = part.get_content()
                if isinstance(payload, str) and payload.strip():
                    body_parts.append(payload.strip())
            elif ctype == "text/html" and not body_parts:
                payload = part.get_content()
                if isinstance(payload, str) and payload.strip():
                    _, plain = extract_readable_html(payload, max_chars=80_000)
                    if plain:
                        body_parts.append(plain)
    else:
        payload = msg.get_content()
        if isinstance(payload, str):
            if msg.get_content_type() == "text/html":
                _, plain = extract_readable_html(payload, max_chars=80_000)
                body_parts.append(plain)
            else:
                body_parts.append(payload.strip())
    head_block = "\n".join(headers)
    body_block = "\n\n".join(p for p in body_parts if p)
    return f"{head_block}\n\n{body_block}".strip()


def _format_delimited_as_markdown(
    raw_text: str, *, delimiter: str = ",", max_rows: int = 120
) -> str:
    """Convert CSV/TSV text into a compact Markdown table (MarkItDown-style)."""
    import csv

    rows = [
        r
        for r in csv.reader(io.StringIO(raw_text), delimiter=delimiter)
        if any(c.strip() for c in r)
    ]
    if not rows:
        return raw_text.strip()
    width = max(len(r) for r in rows[:max_rows])
    if width == 0 or width > 25:
        return raw_text.strip()

    def _fmt_row(r: list[str]) -> str:
        padded = [c.strip().replace("|", "\\|").replace("\n", " ")[:120] for c in r]
        padded.extend([""] * (width - len(padded)))
        return "| " + " | ".join(padded[:width]) + " |"

    out = [_fmt_row(rows[0]), "| " + " | ".join(["---"] * width) + " |"]
    out.extend(_fmt_row(row) for row in rows[1:max_rows])
    if len(rows) > max_rows:
        out.append(f"\n*({len(rows) - max_rows} filas adicionales omitidas)*")
    return "\n".join(out)


def extract_attachments_from_bytes(
    filename: str,
    data: bytes,
    *,
    source_path: Path | None = None,
    render_scanned_pdf_images: bool = True,
) -> list[Attachment]:
    """Parse any supported document or image into one or more Attachment records."""
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise AttachmentError(
            tr(
                "El archivo '{name}' supera el límite de {mb} MB.",
                "File '{name}' exceeds the {mb} MB limit.",
                name=filename,
                mb=MAX_ATTACHMENT_BYTES // (1024 * 1024),
            )
        )

    ext = Path(filename).suffix.lower()
    src_str = str(source_path) if source_path else filename

    # Images
    if ext in IMAGE_EXTENSIONS:
        mime = guess_image_mime(filename)
        b64 = base64.b64encode(data).decode("ascii")
        return [
            Attachment(
                name=Path(filename).name,
                kind="image",
                mime_type=mime,
                data_url=f"data:{mime};base64,{b64}",
                size_bytes=len(data),
                source_path=src_str,
            )
        ]

    warnings: list[str] = []
    extra_images: list[Attachment] = []
    mime = mimetypes.guess_type(filename)[0] or "text/plain"

    if ext == ".pdf":
        mime = "application/pdf"
        has_pdftotext = bool(shutil.which("pdftotext"))
        text = _extract_pdf_with_pdftotext(data, source_path) if has_pdftotext else None
        used_fallback = text is None
        if text is None:
            text = _extract_pdf_text_stdlib(data)
        if used_fallback and _text_quality_is_poor(text):
            warnings.append(
                tr(
                    "No se encontró `pdftotext` (Poppler) y el extractor PDF nativo devolvió poco "
                    "texto (habitual con fuentes ToUnicode CMap o /ObjStm). Instala Poppler "
                    "(`dnf/apt install poppler-utils`, `brew install poppler` o "
                    "`scoop install poppler`).",
                    "`pdftotext` (Poppler) was not found and the stdlib PDF fallback extracted "
                    "limited text (common with ToUnicode CMaps or /ObjStm). Install Poppler "
                    "(`dnf/apt install poppler-utils`, `brew install poppler`, or "
                    "`scoop install poppler`).",
                )
            )
        elif len(text.strip()) < 40:
            warnings.append(
                tr(
                    "El PDF '{name}' apenas contiene texto extraíble (posible PDF escaneado).",
                    "PDF '{name}' has very little extractable text (possibly a scanned PDF).",
                    name=Path(filename).name,
                )
            )
        if len(text.strip()) < 40 and render_scanned_pdf_images:
            extra_images = _render_pdf_pages_for_vision(data, filename, source_path)
            if extra_images:
                warnings.append(
                    tr(
                        "Se renderizaron {n} página(s) del PDF a PNG con `pdftoppm` "
                        "para lectura por Visión.",
                        "Rendered {n} PDF page(s) to PNG via `pdftoppm` for Vision reading.",
                        n=len(extra_images),
                    )
                )
    elif ext == ".docx":
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        text = _extract_docx_text(data, filename)
    elif ext == ".xlsx":
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        text = _extract_xlsx_text(data, filename)
    elif ext == ".pptx":
        mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        text = _extract_pptx_text(data, filename)
    elif ext in {".odt", ".ods", ".odp"}:
        mime = "application/vnd.oasis.opendocument.text"
        text = _extract_odf_text(data, filename)
    elif ext == ".epub":
        mime = "application/epub+zip"
        text = _extract_epub_text(data, filename)
    elif ext == ".eml":
        mime = "message/rfc822"
        text = _extract_eml_text(data)
    elif ext in {".csv", ".tsv"}:
        mime = "text/csv" if ext == ".csv" else "text/tab-separated-values"
        text = _format_delimited_as_markdown(
            data.decode("utf-8", errors="replace"),
            delimiter="\t" if ext == ".tsv" else ",",
        )
    elif ext in {".html", ".htm"}:
        mime = "text/html"
        raw_html = data.decode("utf-8", errors="replace")
        _, text = extract_readable_html(raw_html, max_chars=200_000)
    elif ext in TEXT_EXTENSIONS or not ext or b"\x00" not in data[:4096]:
        text = data.decode("utf-8", errors="replace").strip()
    else:
        raise AttachmentError(
            tr(
                "Formato binario no soportado: '{name}'. Formatos válidos: {fmts}",
                "Unsupported binary format: '{name}'. Supported formats: {fmts}",
                name=filename,
                fmts=SUPPORTED_EXTENSIONS_DISPLAY,
            )
        )

    primary = Attachment(
        name=Path(filename).name,
        kind="document",
        mime_type=mime,
        text=text,
        size_bytes=len(data),
        source_path=src_str,
        warnings=warnings,
    )
    return [primary, *extra_images]


def load_attachment_from_path(
    path: Path, *, render_scanned_pdf_images: bool = True
) -> list[Attachment]:
    """Read a single local file into Attachment objects."""
    resolved = path.expanduser()
    if not resolved.is_file():
        raise FileNotFoundError(
            tr("Archivo no encontrado: {path}", "File not found: {path}", path=resolved)
        )
    data = resolved.read_bytes()
    return extract_attachments_from_bytes(
        resolved.name,
        data,
        source_path=resolved,
        render_scanned_pdf_images=render_scanned_pdf_images,
    )


def load_attachments(
    file_paths: Sequence[Path] = (),
    image_paths: Sequence[Path] = (),
    *,
    render_scanned_pdf_images: bool = True,
) -> list[Attachment]:
    """Load a mix of local files, directories, and images into normalized Attachment objects."""
    loaded: list[Attachment] = []
    seen_paths: set[Path] = set()

    def _add_path(p: Path) -> None:
        exp = p.expanduser()
        if exp.is_dir():
            count = 0
            for child in sorted(exp.iterdir(), key=lambda c: c.name.lower()):
                if child.name.startswith(".") or not child.is_file():
                    continue
                if count >= MAX_DIRECTORY_FILES:
                    break
                try:
                    loaded.extend(
                        load_attachment_from_path(
                            child, render_scanned_pdf_images=render_scanned_pdf_images
                        )
                    )
                    count += 1
                except AttachmentError:
                    continue
            return
        real = exp.resolve()
        if real in seen_paths:
            return
        seen_paths.add(real)
        loaded.extend(
            load_attachment_from_path(exp, render_scanned_pdf_images=render_scanned_pdf_images)
        )

    for fp in file_paths:
        _add_path(fp)
    for ip in image_paths:
        _add_path(ip)
    return loaded
