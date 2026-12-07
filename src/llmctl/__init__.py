"""llmctl — Cross-platform CLI for llama-server router and GGUF models."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("llmctl-cli")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.34.0"

__all__ = ["__version__"]
