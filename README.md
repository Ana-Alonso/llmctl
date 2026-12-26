# llmctl

[![Linux](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml)
[![macOS](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml)
[![Windows](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml)
[![Release](https://github.com/Ana-Alonso/llmctl/actions/workflows/release.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/release.yml)
[![PyPI](https://img.shields.io/pypi/v/llmctl-cli.svg)](https://pypi.org/project/llmctl-cli/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Zero Runtime Deps](https://img.shields.io/badge/dependencies-0%20runtime-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

> [Leer en Español (README.es.md)](README.es.md)

Your local & **Homelab** AI studio and CLI for `llama.cpp` / GGUF models on **Linux, macOS, and Windows** — pure Python, **zero runtime dependencies**, **zero telemetry**, and **full ownership of your data**.

---

## What you can do with `llmctl`

| Feature | Why it helps |
| :--- | :--- |
| **Local & Homelab Web Studio** | Dark-studio Chat UI on `http://localhost:8080` with LAN/Tailscale Homelab mode (`llmctl --set-homelab`), optional password login, SSH tunneling (`llmctl tunnel`), **hot-reload route persistence** (stays on your active view/chat/project across reloads), and **Hybrid Inference Nodes** (`llmctl node`) with clear per-node model labels (`<model> · Node <name>`). |
| **Isolated Project Folders** | Organize conversations by topic in expandable folders with shared intra-project context, color, description, and custom instructions (or upload `.md`/`.txt`/`.pdf`/`.docx`). |
| **User Memory & Temp Chats** | Automatically remembers your preferences locally (`user_memory.json`) — or switch to **Temporary Chats** that never save or learn anything. |
| **1-Click MCPs (`/`) & `@` Context** | Connect multiple **Obsidian** vaults, **Filesystem** paths, **Nextcloud**, **Home Assistant**, **Paperless-ngx**, **Notion**, **Todoist**, **BuzzSearch**, **Buzz Team Workspace**, or **Fetch Web** via `/name` — and use **`@`** directly in chat to attach local files/folders (mixed paths even when `llmctl` lives on a server), browse server paths, or read `@node:/path` over SSH. |
| **Auto Context & Local Hybrid RAG** | Dynamic per-model token budgets (15% system/memory, 25% project RAG, 45% history, 15% reply), persistent SQLite rolling summaries, SQLite FTS5 BM25 + optional `/v1/embeddings` RRF (`llmctl rag`), and automatic mini-prompt chunking. |
| **Multimodal Deep Research** | Agentic web & scholarly research (OpenAlex, arXiv) + your PDF/DOCX/XLSX/PPTX/images with 1–5 academic rigor and native `.docx` / `.md` export. |
| **Central Server Console & Multi-User Isolation** | Central servers automatically open a mission-control console (`Users`, `Tasks`, `Notifications`, `Memories`, `Projects`, `Conversations`, `Models`, `Nodes`, `Diagnostics`, `Data`) with per-user isolated vaults, per-user password login, session-bound RBAC, revocable per-node tokens, operational alerts, and full central `.zip` backups — while secondary nodes stay chat-first. |
| **Scheduled Tasks, Stop Conditions & Enterprise Teams** | Recurring routines (daily, weekly, cron) with model-grouped execution queue, **smart stop conditions** (`contains:`, `regex:`, or natural-language criteria that auto-disable the task when met), **global tasks across all nodes**, **per-user tasks**, or **Enterprise Teams / multi-user tasks** (single-inference fan-out to reusable groups and selected users via Web UI, **Telegram**, and **Discord**), plus live `Global ↔ User` reassignment. |
| **Privacy, Sync Tombstones & Data Sovereignty** | 100% local. Export/import portable `.zip` backups (per-user or full central server), sync deletion tombstones so deleted items never resurrect across nodes, and physically purge databases & derived memory (`secure_delete + VACUUM`) from the UI or `llmctl data`. |
| **Smart Model & VRAM Control** | `llmctl get` inspects Hugging Face GGUFs before downloading, prevents OOM, auto-tunes GPU/KV-cache settings, shows **live GGUF download progress & ETA** in the Web UI, **auto-reloads `llama-server` presets** when loading newly added models, pushes local GGUFs to servers with pre-transfer hardware checks (`llmctl push`), and zero-copy imports from Ollama, LM Studio, or Jan. |

---

## Install in 1 command

### Recommended (PyPI — Linux, macOS & Windows)
```bash
uv tool install llmctl-cli
# or via pipx / pip:
pipx install llmctl-cli
pip install --user llmctl-cli
```

### One-line installers
- **Linux / macOS:** `curl -fsSL https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.sh | bash`
- **Windows (PowerShell):** `irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex`
- **Native packages (`.deb`, `.rpm`, Homebrew, Scoop):** available on [GitHub Releases](https://github.com/Ana-Alonso/llmctl/releases).

---

## Up and running in 2 minutes

```bash
llmctl init                        # 1. Detect GPU/RAM, initialize config & install llama-server
llmctl get -i                      # 2. Search HF models, check VRAM fit, auto-tune & load
llmctl service install --web-proxy # 3. Auto-start Web UI + OpenAI API proxy on http://localhost:8080
```

> Already using **Ollama**, **LM Studio**, or **Jan**? Import models without duplicating disk space via `llmctl import ollama` (or `lmstudio` / `jan`).

---

## Documentation Guides

| Guide | Topics covered |
| :--- | :--- |
| **[Getting Started](docs/GETTING_STARTED.md)** | Installation, first hardware-tuned model, Web UI, and VRAM management. |
| **[Homelab, SSH & MCPs](docs/HOMELAB_AND_MCPS.md)** | `llmctl --set-homelab`, optional login, `llmctl tunnel`, Nextcloud/Home Assistant/Paperless-ngx, `/name` invocation, and common fixes. |
| **[Privacy & Your Data](docs/PRIVACY_AND_DATA.md)** | Exact file locations, `.zip` export/import, cascading physical deletion, and automatic `> ctx_size` mini-prompt chunking. |
| **[CLI Reference](docs/CLI_REFERENCE.md)** | Complete categorized reference of every command and flag. |

---

## Everyday Commands

```bash
llmctl web                  # Open the local Web UI
llmctl get -i               # Install & auto-tune a model for your GPU/RAM
llmctl load / unload        # Load or free a specific model in VRAM
llmctl top                  # Live GPU/VRAM, RAM & loaded-models dashboard
llmctl chat                 # Terminal chat (supports -f file, --image & pipes)
llmctl research "Topic"     # Multimodal Deep Research with .docx / .md export
llmctl --set-homelab        # Expose Web UI on LAN/Tailscale (optional login & SSH)
llmctl tunnel user@homelab  # Open a secure SSH tunnel to your Homelab server
llmctl push model.gguf user@homelab  # Check remote GPU/RAM fit before pushing a GGUF
llmctl node bridge user@homelab      # Hybrid mode: run heavy models locally, keep data on server
llmctl data info            # Inspect, export, import, or physically purge local data
llmctl learn "<fact>"       # Save a fact to user memory (or use /learn in chat)
llmctl memory / project / mcp / schedule / notify  # Full Web UI parity in the CLI
llmctl doctor               # Diagnose environment, hardware & service
```

---

## Requirements & Platforms

- **Python >= 3.11** (standard library only, **0 runtime dependencies**).
- **`llama-server`** (`llama.cpp`), installable directly with `llmctl server install`.
- **Native backends:** `systemd --user` (Linux), `launchd` (macOS), `process` (Windows/WSL/containers), and `remote`.

| Platform | `main` Status | Backend / Artifacts |
| :--- | :---: | :--- |
| **Linux** (Python 3.11–3.14 + lint + `ty`) | [![Linux](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml) | `systemd --user` / `.deb` / `.rpm` |
| **macOS** (Python 3.11–3.14) | [![macOS](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml) | `launchd` + Apple Silicon Metal |
| **Windows** (Python 3.11–3.14) | [![Windows](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml) | `process` + NVIDIA / Vulkan / CPU |

---

## License

MIT — see [LICENSE](LICENSE) and [CHANGELOG.md](CHANGELOG.md).
