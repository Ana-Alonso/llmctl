"""Workspace-wide RAG index builder (extracted from rag.py to keep the import graph acyclic)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from llmctl.config import AppConfig
from llmctl.history import list_project_files, list_projects, list_web_conversations
from llmctl.http_client import request_json
from llmctl.rag import (
    clear_rag_index,
    detect_embedding_model,
    index_document,
    index_shared_spaces,
)
from llmctl.user_context import load_user_memory


def reindex_workspace_rag(
    config: AppConfig,
    *,
    compute_embeddings: bool = False,
    embed_model_override: str = "",
    requester: Callable[..., Any] = request_json,
) -> dict[str, int]:
    """Rebuild the local RAG index from all projects, files, project conversations, and memory."""
    embed_model: str | None = None
    if compute_embeddings:
        embed_model = embed_model_override.strip() or detect_embedding_model(config)
    clear_rag_index(config)

    proj_chunks = 0
    file_chunks = 0
    conv_chunks = 0
    mem_chunks = 0

    for proj in list_projects(config):
        body_parts = [p for p in (proj.description, proj.instructions) if p.strip()]
        if body_parts:
            proj_chunks += index_document(
                config,
                project_id=proj.id,
                source_type="project_instructions",
                source_id=proj.id,
                title=f"Instrucciones · {proj.name}",
                text="\n\n".join(body_parts),
                embed_model=embed_model,
                requester=requester,
            )
        for pfile in list_project_files(config, proj.id, include_content=True):
            if pfile.content.strip():
                file_chunks += index_document(
                    config,
                    project_id=proj.id,
                    source_type="project_file",
                    source_id=pfile.id,
                    title=pfile.filename,
                    text=pfile.content,
                    embed_model=embed_model,
                    requester=requester,
                )
        for conv in list_web_conversations(config, limit=2000, project_id=proj.id):
            conv_text = "\n\n".join(
                f"{str(m.get('role') or 'user').upper()}: {str(m.get('content') or '').strip()}"
                for m in conv.messages
                if str(m.get("content") or "").strip()
            )
            if conv_text:
                conv_chunks += index_document(
                    config,
                    project_id=proj.id,
                    source_type="conversation",
                    source_id=conv.id,
                    title=conv.title,
                    text=conv_text,
                    embed_model=embed_model,
                    requester=requester,
                )

    for conv in list_web_conversations(config, limit=2000, project_id=""):
        conv_text = "\n\n".join(
            f"{str(m.get('role') or 'user').upper()}: {str(m.get('content') or '').strip()}"
            for m in conv.messages
            if str(m.get("content") or "").strip()
        )
        if conv_text:
            conv_chunks += index_document(
                config,
                project_id="",
                source_type="conversation",
                source_id=conv.id,
                title=conv.title,
                text=conv_text,
                embed_model=embed_model,
                requester=requester,
            )

    mem = load_user_memory(config)
    for fact in mem.facts:
        mem_chunks += index_document(
            config,
            project_id="",
            source_type="memory",
            source_id=fact.id,
            title=f"Memoria · {fact.category}",
            text=f"[{fact.category}] {fact.text}",
            embed_model=embed_model,
            auto_embed=False,
            requester=requester,
        )

    shared_chunks = index_shared_spaces(
        config,
        embed_model=embed_model,
        requester=requester,
    )

    return {
        "project_chunks": proj_chunks,
        "file_chunks": file_chunks,
        "conversation_chunks": conv_chunks,
        "memory_chunks": mem_chunks,
        "shared_space_chunks": shared_chunks,
        "total_chunks": proj_chunks + file_chunks + conv_chunks + mem_chunks + shared_chunks,
    }
