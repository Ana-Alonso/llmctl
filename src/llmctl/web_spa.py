"""Zero-build frontend asset loader for `llmctl web` backed by `src/llmctl/static/`."""

from __future__ import annotations

from importlib import resources


def _read_static_text(filename: str) -> str:
    return resources.files("llmctl.static").joinpath(filename).read_text(encoding="utf-8")


def list_js_module_names() -> list[str]:
    """Return sorted filenames of modular JS extensions under `src/llmctl/static/js/`."""
    js_dir = resources.files("llmctl.static").joinpath("js")
    if not js_dir.is_dir():
        return []
    return sorted(
        entry.name for entry in js_dir.iterdir() if entry.is_file() and entry.name.endswith(".js")
    )


def assemble_spa_js() -> str:
    """Concatenate base `app.js` with sorted modular JS files under `static/js/`."""
    parts = [_read_static_text("app.js").rstrip("\n")]
    js_dir = resources.files("llmctl.static").joinpath("js")
    for name in list_js_module_names():
        body = js_dir.joinpath(name).read_text(encoding="utf-8").rstrip("\n")
        if body:
            parts.append(f"\n// ── Module: js/{name} ──\n{body}")
    return "\n".join(parts) + "\n"


def render_spa_html() -> str:
    """Assemble the self-contained SPA HTML document from static HTML, CSS, and JS modules."""
    template = _read_static_text("index.html")
    css = _read_static_text("styles.css").rstrip("\n")
    js = assemble_spa_js().rstrip("\n")
    return template.replace("<!--LLMCTL_STYLES-->", f"<style>\n{css}\n</style>", 1).replace(
        "<!--LLMCTL_SCRIPT-->", f"<script>\n{js}\n</script>", 1
    )


FAVICON_SVG: str = _read_static_text("favicon.svg").strip()
SPA_CSS: str = _read_static_text("styles.css")
SPA_JS: str = assemble_spa_js()
SPA_HTML: str = render_spa_html()

__all__ = [
    "FAVICON_SVG",
    "SPA_CSS",
    "SPA_HTML",
    "SPA_JS",
    "assemble_spa_js",
    "list_js_module_names",
    "render_spa_html",
]
