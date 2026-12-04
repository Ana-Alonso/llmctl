"""llmctl — Cross-platform CLI for llama-server router and GGUF models."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("llmctl")
except PackageNotFoundError:
    __version__ = "0.2.0"

__all__ = ["__version__"]
