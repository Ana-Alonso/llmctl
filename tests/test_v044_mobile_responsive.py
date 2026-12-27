"""Regression tests for mobile responsive CSS rules and accessible compact buttons."""

from __future__ import annotations

from llmctl.web_spa import SPA_CSS, SPA_HTML


def test_mobile_responsive_breakpoints_and_button_ergonomics() -> None:
    """SPA_CSS defines 640px/400px mobile rules for topbar, composer toolbar, buttons, and tabs."""
    assert "@media (max-width: 640px)" in SPA_CSS
    assert "@media (max-width: 400px)" in SPA_CSS
    assert "@media (hover: none)" in SPA_CSS
    assert "env(safe-area-inset-bottom)" in SPA_CSS
    # Composer toolbar stacks cleanly on mobile with scrollable left tools and full-width model row
    assert ".composer-toolbar { flex-direction: column; align-items: stretch;" in SPA_CSS
    assert "textarea#promptInput { font-size: 16px; }" in SPA_CSS
    # Card headers wrap and buttons never wrap mid-word
    assert "white-space: nowrap; flex-shrink: 0;" in SPA_CSS
    assert ".user-hub-tabs, .user-hub-subbar" in SPA_CSS


def test_compact_mobile_buttons_preserve_aria_labels() -> None:
    """Buttons that hide or compact text labels on mobile carry explicit aria-labels."""
    assert 'id="tempChatBtn"' in SPA_HTML and 'aria-label="Chat temporal"' in SPA_HTML
    assert 'id="drQuickBtn"' in SPA_HTML and 'aria-label="Activar Deep Research"' in SPA_HTML
    assert 'id="reasoningQuickBtn"' in SPA_HTML and 'aria-label="Nivel de razonamiento"' in SPA_HTML
