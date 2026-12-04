"""Offline tests for multi-format document and image ingestion (`llmctl.attachments`)."""

from __future__ import annotations

import io
import zipfile
import zlib
from pathlib import Path

import pytest

from llmctl import attachments
from llmctl.exporter import build_docx_bytes
from llmctl.tester import make_red_png_b64


def _make_minimal_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf ({text}) Tj ET".encode("latin-1")
    compressed = zlib.compress(stream)
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Length "
        + str(len(compressed)).encode("ascii")
        + b" /Filter /FlateDecode >>\nstream\n"
        + compressed
        + b"\nendstream\nendobj\n%%EOF\n"
    )


def _make_minimal_xlsx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Model</t></si><si><t>Score</t></si><si><t>Qwen3</t></si></sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData>"
            '<row r="1"><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
            '<row r="2"><c t="s"><v>2</v></c><c><v>95</v></c></row>'
            "</sheetData></worksheet>",
        )
    return buf.getvalue()


def _make_minimal_pptx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<?xml version="1.0"?><p:sld '
            'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Roadmap 2026</a:t></a:r></a:p>"
            "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )
    return buf.getvalue()


def _make_minimal_odt() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "content.xml",
            '<?xml version="1.0"?><office:document-content '
            'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "<office:body><office:text><text:p>Informe ODT limpio</text:p>"
            "</office:text></office:body>"
            "</office:document-content>",
        )
    return buf.getvalue()


def _make_minimal_epub() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "OEBPS/ch1.xhtml",
            "<html><head><title>Cap 1</title></head>"
            "<body><h1>Capitulo</h1><p>Contenido EPUB.</p></body></html>",
        )
    return buf.getvalue()


def test_extract_docx_roundtrip_and_office_formats() -> None:
    docx_bytes = build_docx_bytes(
        "# Estudio\n\nTexto con **evidencia**.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n",
        title="Estudio",
    )
    doc_items = attachments.extract_attachments_from_bytes("estudio.docx", docx_bytes)
    assert len(doc_items) == 1
    assert doc_items[0].kind == "document"
    assert "Estudio" in doc_items[0].text
    assert "| 1 | 2 |" in doc_items[0].text

    xlsx_items = attachments.extract_attachments_from_bytes("metrics.xlsx", _make_minimal_xlsx())
    assert "Qwen3" in xlsx_items[0].text
    assert "95" in xlsx_items[0].text

    pptx_items = attachments.extract_attachments_from_bytes("deck.pptx", _make_minimal_pptx())
    assert "Roadmap 2026" in pptx_items[0].text

    odt_items = attachments.extract_attachments_from_bytes("nota.odt", _make_minimal_odt())
    assert "Informe ODT limpio" in odt_items[0].text

    epub_items = attachments.extract_attachments_from_bytes("book.epub", _make_minimal_epub())
    assert "Contenido EPUB." in epub_items[0].text


def test_extract_pdf_stdlib_fallback_and_missing_pdftotext_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(attachments.shutil, "which", lambda _name: None)

    good_pdf = _make_minimal_pdf("Deep Research local evaluation benchmark results 2026 verified.")
    items = attachments.extract_attachments_from_bytes("paper.pdf", good_pdf)
    assert len(items) == 1
    assert "Deep Research local evaluation" in items[0].text
    assert items[0].warnings == []

    scanned_pdf = b"%PDF-1.4\n1 0 obj << >> endobj\n%%EOF"
    scanned_items = attachments.extract_attachments_from_bytes("scan.pdf", scanned_pdf)
    assert len(scanned_items) == 1
    assert scanned_items[0].warnings
    assert "poppler" in scanned_items[0].warnings[0].lower()


def test_extract_image_and_directory_loading(tmp_path: Path) -> None:
    import base64

    png_bytes = base64.b64decode(make_red_png_b64())
    img_path = tmp_path / "chart.png"
    img_path.write_bytes(png_bytes)
    md_path = tmp_path / "notes.md"
    md_path.write_text("# Notas\n\nDatos locales importantes.", encoding="utf-8")

    # Passing image through -f auto-detects kind="image"
    loaded = attachments.load_attachments(file_paths=[tmp_path])
    kinds = {a.name: a.kind for a in loaded}
    assert kinds["chart.png"] == "image"
    assert kinds["notes.md"] == "document"
    img_att = next(a for a in loaded if a.name == "chart.png")
    assert img_att.data_url.startswith("data:image/png;base64,")


def test_zip_bomb_and_size_limit_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attachments, "MAX_ATTACHMENT_BYTES", 32)
    with pytest.raises(attachments.AttachmentError):
        attachments.extract_attachments_from_bytes("big.txt", b"a" * 64)

    monkeypatch.setattr(attachments, "MAX_ATTACHMENT_BYTES", 10_000_000)
    monkeypatch.setattr(attachments, "MAX_ZIP_UNCOMPRESSED_BYTES", 100)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "A" * 500)
    with pytest.raises(attachments.AttachmentError):
        attachments.extract_attachments_from_bytes("bomb.docx", buf.getvalue())
