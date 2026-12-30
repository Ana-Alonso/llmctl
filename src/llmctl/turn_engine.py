"""Shared turn-execution helpers for chat, scheduler, Telegram, and Web UI.

Centralizes the progressive context-overflow recovery ladder (tool trimming -> top-3 tools ->
tool drop + forced message compaction) so callers do not duplicate the retry state machine.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from llmctl.config import AppConfig
from llmctl.context_budget import (
    fit_messages_to_context,
    fit_tools_to_context,
    max_tool_result_chars,
    parse_ctx_overflow_error,
    record_runtime_ctx_size,
)


@dataclass
class ContextOverflowController:
    """Tracks progressive context-overflow retries for a single inference round."""

    ctx_size: int
    tools: list[dict[str, Any]]
    tools_enabled: bool = True
    max_retries: int = 3
    retries_used: int = 0

    @property
    def can_retry(self) -> bool:
        return self.retries_used < self.max_retries

    def recover(
        self,
        error_text: str,
        *,
        config: AppConfig,
        model: str,
        messages: list[dict[str, Any]],
        requester: Callable[..., Any],
        conv_id: str = "",
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Attempt to recover from a context-overflow error.

        Returns `(recovered, updated_messages)`. When `recovered` is True, `self.ctx_size`,
        `self.tools`, `self.tools_enabled`, and `self.retries_used` have been updated in place.
        """
        if not self.can_retry:
            return False, messages
        ovf = parse_ctx_overflow_error(error_text)
        if ovf is None:
            return False, messages

        _req_tokens, avail_ctx = ovf
        self.ctx_size = avail_ctx
        record_runtime_ctx_size(config.api_root, model, avail_ctx)

        attempt = self.retries_used
        if attempt == 0 and self.tools_enabled and self.tools:
            self.tools = fit_tools_to_context(self.tools, avail_ctx, aggressive=True)
        elif attempt == 1 and self.tools_enabled and self.tools:
            self.tools = fit_tools_to_context(
                self.tools[:3], avail_ctx, max_fraction=0.18, aggressive=True
            )
        elif attempt >= 2:
            self.tools_enabled = False

        if attempt == 0:
            target_ctx = avail_ctx
        elif attempt == 1:
            target_ctx = min(avail_ctx, max(512, int(avail_ctx * 0.78)))
        else:
            target_ctx = min(avail_ctx, max(512, int(avail_ctx * 0.65)))

        self.retries_used += 1
        fitted, _ = fit_messages_to_context(
            config,
            model=model,
            messages=messages,
            tools=self.tools if self.tools_enabled else None,
            ctx_size=target_ctx,
            conv_id=conv_id,
            force_compact=True,
            cancel_check=cancel_check,
            requester=requester,
        )
        return True, fitted


def clip_tool_result(text: str, *, ctx_size: int) -> str:
    """Compress and truncate a tool output string to fit safely inside the active context window."""
    from llmctl.context_budget import compress_text_for_budget

    limit = max_tool_result_chars(ctx_size)
    if len(text) <= limit:
        return text
    compressed = compress_text_for_budget(text, max_chars=limit)
    if len(compressed) <= limit:
        return compressed
    return compressed[:limit] + "\n...[truncado por límite de contexto]..."
