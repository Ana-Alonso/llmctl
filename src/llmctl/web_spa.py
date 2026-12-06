"""Zero-build frontend asset loader for `llmctl web` backed by `src/llmctl/static/`."""

from __future__ import annotations

from importlib import resources


def _read_static_text(filename: str) -> str:
    return resources.files("llmctl.static").joinpath(filename).read_text(encoding="utf-8")


def render_spa_html() -> str:
    """Assemble the self-contained SPA HTML document from static HTML, CSS, and JS files."""
    template = _read_static_text("index.html")
    css = _read_static_text("styles.css").rstrip("\n")
    js = _read_static_text("app.js").rstrip("\n")
    return template.replace("<!--LLMCTL_STYLES-->", f"<style>\n{css}\n</style>", 1).replace(
        "<!--LLMCTL_SCRIPT-->", f"<script>\n{js}\n</script>", 1
    )


FAVICON_SVG: str = _read_static_text("favicon.svg").strip()
SPA_CSS: str = _read_static_text("styles.css")
SPA_JS: str = _read_static_text("app.js")
SPA_HTML: str = render_spa_html()

__all__ = ["FAVICON_SVG", "SPA_CSS", "SPA_HTML", "SPA_JS", "render_spa_html"]
