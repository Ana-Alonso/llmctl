"""Offline tests for zero-dependency Markdown and OOXML (.docx) exporter (`llmctl.exporter`)."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from llmctl.exporter import build_docx_bytes, export_report

SAMPLE_REPORT_MD = """# Informe de Deep Research

Resumen ejecutivo con **negrita**, *cursiva*, `codigo_inline` y cita clicable [[1]](https://doi.org/10.1000/study).

## Comparativa de motores

| Motor | Velocidad | Memoria |
| --- | --- | --- |
| llama.cpp | Alta | Baja |
| vLLM | Muy alta | Media |

### Hallazgos clave

- Primer hallazgo [[1]](https://doi.org/10.1000/study)[[[2]]](https://w.org/a_(b)) [D1]
- Segundo hallazgo con [enlace normal](https://arxiv.org/abs/2601.00001)

1. Paso uno
2. Paso dos

> Nota verificada a partir de literatura revisada por pares.

```python
print("hello docx")
```

---

## Referencias y Fuentes

- **[1]** [Study Title](https://doi.org/10.1000/study) — Nature (2026)
"""


def test_build_docx_valid_ooxml_structure_and_clickable_citations() -> None:
    raw = build_docx_bytes(
        SAMPLE_REPORT_MD,
        title="Informe de Deep Research",
        subtitle="Model: qwen3-vl | Rigor: 5/5",
    )
    assert raw[:2] == b"PK"

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        names = set(zf.namelist())
        expected = {
            "[Content_Types].xml",
            "_rels/.rels",
            "docProps/core.xml",
            "word/document.xml",
            "word/styles.xml",
            "word/numbering.xml",
            "word/_rels/document.xml.rels",
        }
        assert expected.issubset(names)

        # Every XML part must parse cleanly with ElementTree
        for part in expected:
            ET.fromstring(zf.read(part))  # noqa: S314

        doc_xml = zf.read("word/document.xml").decode("utf-8")
        rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")

        assert "Heading1" in doc_xml
        assert "Heading2" in doc_xml
        assert "<w:tbl>" in doc_xml
        assert "llama.cpp" in doc_xml
        assert "hello docx" in doc_xml
        assert 'w:val="superscript"' in doc_xml
        assert "<w:hyperlink" in doc_xml
        assert "https://doi.org/10.1000/study" in rels_xml
        assert "https://arxiv.org/abs/2601.00001" in rels_xml


def test_export_report_markdown_and_docx_dispatch(tmp_path: Path) -> None:
    md_path = export_report(SAMPLE_REPORT_MD, tmp_path / "out" / "report.md")
    assert md_path.is_file()
    assert "# Informe de Deep Research" in md_path.read_text(encoding="utf-8")

    docx_path = export_report(SAMPLE_REPORT_MD, tmp_path / "out" / "report.docx", title="Informe")
    assert docx_path.is_file()
    assert docx_path.read_bytes()[:2] == b"PK"

    with pytest.raises(ValueError):
        export_report(SAMPLE_REPORT_MD, tmp_path / "bad.xyz")
