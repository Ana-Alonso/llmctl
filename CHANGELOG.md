# Changelog

All notable changes to `llmctl` are documented in this file.

## [0.47.0] - 2026-12-30

### Added
- **Native Caveman Mode (`caveman.py`)**:
  - Configurable output token compression (`off`, `lite`, `full`, `ultra`) preserving code blocks, commands, file paths, JSON, and error traces verbatim.
  - Controlled via `/caveman [off|lite|full|ultra]` & `/ultracave` in CLI chat and Telegram, `[ui] caveman` in `config.toml` (`LLMCTL_CAVEMAN` env override), and dropdown selectors in both the main Web UI (`/api/config/caveman`) and `llmctl work --web` (`/api/work/caveman`).
- **Repository Packer — `llmctl pack` (`repo_packer.py`, Repomix-style)**:
  - Zero-dependency CLI command `llmctl pack [path] [--compress] [--format md|xml] [--max-tokens N] [-o file]` respecting `.gitignore`, skipping binaries/lockfiles, generating a directory tree + per-file token summary, and supporting AST/regex structural compression (`--compress`).
- **Cline-Grade `llmctl work --web` Upgrades (`code_graph.py`, `work_agent.py`, `work_web.py`)**:
  - **PLAN vs ACT Mode:** Dedicated toggle in `work.html` (`work_mode="plan"|"act"`). PLAN mode strictly blocks mutating file/shell tools and instructs the agent to research and propose a plan before switching to ACT.
  - **TokenSave-Lite Code Graph (`code_graph.py`):** Added `ws__symbols_outline` and `ws__find_references` (Python `ast` + regex for TS/JS/Go/Rust) to inspect large codebases with minimal input tokens.
  - **Turn Checkpoints & Restore:** Automatic pre-edit file snapshots per turn with `GET /api/work/sessions/<id>/checkpoints`, `POST /api/work/sessions/<id>/checkpoints/<cid>/restore`, and one-click **↩ Revertir cambios** button in the Work Web UI.
  - **`@` Context Mentions & Live Context Bar:** Instant `@git`, `@pack`, and `@relative/path` expansion in prompts plus visual token-budget progress bar in `work.html`.
- **LLMLingua-Lite Context Compression & MarkItDown Extras**:
  - Added deterministic heuristic compressor `compress_text_for_budget()` in `context_budget.py` wired into `clip_tool_result()` (compacts JSON tool outputs and collapses repeated log lines while preserving fenced code blocks).
  - Extended `attachments.py` with zero-dependency `.eml` email extraction and `.csv`/`.tsv` → Markdown table formatting.
- **MCP Catalog Presets (`mcp_client.py`)**:
  - Added optional presets for **Browser Use**, **TokenSave (Code Graph)**, and **REA (Reverse Engineer Anything)** to `POPULAR_MCP_CATALOG`.

## [0.46.2] - 2026-12-28

### Added
- **`llmctl work --web` Model Selector, Session Deletion & Markdown (#207)**:
  - Added `GET /api/work/models?provider=<name>` with live `llama-server` model auto-discovery (loaded models sorted first) and cloud model recommendations, plus `#model-select` in the topbar and automatic local model fallback.
  - Added delete button (`✕`) per session in the left panel (`DELETE /api/work/sessions/<id>`).
  - Added XSS-safe Markdown rendering (headings, bold, lists, inline & fenced code) with **Copiar** button on agent replies and clear empty/error feedback in the Workspace panel.

## [0.46.1] - 2026-12-28

### Fixed
- **Positional Workspace Path in `llmctl work` (#203)**:
  - Added `_normalize_work_argv()` in `cli.py` so `llmctl work --web .`, `llmctl work --web /path`, and `llmctl work .` work seamlessly alongside automatic current-directory detection (`llmctl work --web` / `llmctl work`), while preserving `llmctl work providers ...` and non-`work` subcommands.

## [0.46.0] - 2026-12-28

### Added
- **Enterprise Teams v2 — Permissions, Shared Skills/MCPs & Shared Projects (#195, #197, #199)**:
  - **Per-Team Model & Node Permissions (#195):** Added optional `allowed_models` and `allowed_nodes` allowlists on `Team` with additive union inheritance across teams (`resolve_effective_team_permissions`, admins always unrestricted), automatic filtering in `/api/bootstrap` and `/api/models/presets`, HTTP `403` enforcement in `/api/chat/stream`, and UI controls/badges in Account → Teams.
  - **Team-Shared Skills & MCP Connectors (#197):** Added isolated per-team storage (`<state_dir>/teams/<team_id>/`, `config_for_team()`), automatic inheritance of team skills and MCP servers for all members in chat, `/api/skills`, and `/api/mcps` (personal items override on name collision; non-members are strictly isolated), and admin-gated `team_id` support on install/save/delete endpoints.
  - **Team-Shared Projects with Isolated RAG & Files (#199):** Added `list_effective_projects_for_user()` and `resolve_project_storage_config()` in `history.py` (preserving 0 import SCCs) so teams can share projects, uploaded files, RAG context, and conversations seamlessly across members while isolating them from non-members (`403`).

### Fixed
- **Non-Blocking Work Agent Cancellation & Parallel Chat URL Prefetch (#193)**:
  - Added `ApprovalGate.cancel_all()` and per-turn `ApprovalGate` / `threading.Event` isolation in `work_web.py` so disconnecting or clicking **Stop** unblocks waiting threads immediately without clobbering concurrent tabs.
  - Switched `_run_workspace_subprocess()` to `subprocess.Popen` with 150ms `cancel_check()` polling for immediate process termination on cancel.
  - Parallelized `build_pasted_urls_context()` via `ThreadPoolExecutor(max_workers=4)` while preserving URL order.
- **Chat Skill History Resolution & Real `SKILL.md` Grounding (#191)**:
  - `try_handle_direct_skill_install()` now resolves short GitHub repo names (e.g. `osint-forge-skills`) against GitHub URLs from recent conversation turns.
  - `build_skills_catalog_prompt()` now triggers on skill inspection queries and mid-sentence `/skill` mentions, attaching real `SKILL.md` content and sibling filenames to prevent hallucinated sub-skills.

## [0.45.0] - 2026-12-28

### Added
- **Isolated Coding Agent Mode (`llmctl work`) — Cline / Orca AI Style (#183, #185, #187)**:
  - **Isolated Cloud & Local Providers (`work_providers.py`, #183):** Zero-dependency HTTP/SSE + tool-calling adapters for **Local (`llama-server`)**, **Anthropic Claude**, **Google Gemini**, and **OpenAI / Codex** (plus custom OpenAI-compatible endpoints). Strictly scoped to `llmctl work`: credentials live only in `work_providers.json` (`0600`) or env vars (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`) and are never imported or accessed by standard `llmctl web` / `llmctl chat`. Managed via `llmctl work providers <list|add|use|rm|test>`.
  - **Autonomous Agent Engine & Interactive Approvals (`work_agent.py`, #185):** Multi-round autonomous tool loop (`WorkAgentRunner`) combining sandboxed workspace file tools (`ws__*`) with unified diff previews, `work__run_command`, `work__git_status`, `work__git_diff`, isolated session persistence (`work_sessions/`), and a thread-safe `ApprovalGate` with 3 policies (`ask`, `auto_tests` with strict non-chained command allowlist, `auto_all`). Available via interactive/single-shot CLI (`llmctl work`).
  - **Dedicated 3-Panel Work Web UI (`work_web.py`, `static/work.{html,css,js}`, #187):** Launchable via `llmctl work --web` (default port `8090`, separate from `llmctl web`). Features workspace file tree + Git badge, autonomous agent chat with interactive diff approval cards (**Approve / Approve session / Reject with reason**), live terminal activity log, work-only provider/API key management modal, and mobile-responsive tabbed navigation.
- **Autonomous On-Demand Skill Discovery & Loading (#185)**:
  - Added built-in `llmctl__load_skill(name)` tool and compact installed-skills catalog (`build_skills_catalog_prompt`) shared across `llmctl work` and standard chat. Asking the assistant to use/call needed skills (e.g. *"Llama a las skills que necesites para llevarlo a cabo"*) lets it inspect the catalog, pick the right skills, and load their `SKILL.md` instructions on demand (with keyword-matched fallback preloading for non-tool-calling models).
- **Auto-Prefetch of Pasted URLs & Chat GitHub Skill Installation (#181)**:
  - Automatically prefetches SSRF-safe real content for `http(s)://` URLs pasted in Web UI and CLI chat (including GitHub repo metadata, recursive `SKILL.md` detection, and `README.md` excerpts) before inference so even non-tool-calling local models evaluate real sources instead of hallucinating rankings.
  - Added built-in `llmctl__install_skill`, `llmctl__list_skills`, and `llmctl__remove_skill` tools plus a deterministic direct install handler for explicit GitHub skill installation requests in chat.

## [0.44.2] - 2026-12-27

### Fixed
- **Mobile Responsive UI & Button Ergonomics (#177)**:
  - Compacted `.topbar` on narrow mobile screens (`<= 640px` / `<= 400px`) with 36×36px touch-friendly icon buttons, icon-only `#tempChatBtn` with explicit `aria-label`, truncated status pills, and viewport-clamped notification inbox popover.
  - Restructured `.composer-toolbar` on mobile into a scrollable horizontal tools strip above a full-width model picker + 38×38px send button row, with `16px` textarea font-size (preventing iOS Safari auto-zoom) and `env(safe-area-inset-bottom)` padding.
  - Added `flex-wrap: wrap` to `.card-title` / `.model-row-top`, `white-space: nowrap` to `.btn`, full-width wrapping action button groups on mobile, horizontal scrollable pill strips for `.user-hub-tabs` / `.user-hub-subbar`, and disabled sticky hover transforms on touch devices (`@media (hover: none)`).

### Documentation
- **Comprehensive `v0.44.x` Docs Refresh (#175)**:
  - Updated `README.md`, `README.es.md`, and all `docs/*.md` guides with Enterprise Teams, smart stop conditions, live GGUF download progress/ETA, automatic `llama-server` preset reload, explicit node model labels, MCP Buzz catalog entries, and hot-reload route persistence.

## [0.44.1] - 2026-12-26

### Fixed
- **Automatic `llama-server` Preset Reload on Model Load (#171)**:
  - Added `ServiceBackend.restart_llama_router()` across `SystemdBackend`, `LaunchdBackend`, and `ProcessBackend` to restart **only** `llama-server` without interrupting `llmctl-web`.
  - Automatically reloads `llama-server` presets and retries model loading in `POST /api/models/load` and `ensure_model_loaded_for_chat()` when a newly added preset in `models.ini` is not yet registered in the running router (`model '<alias>' not found`).

## [0.44.0] - 2026-12-26

### Added
- **Smart Stop Conditions for Scheduled Tasks (#167)**:
  - Added `stop_condition` and `stop_triggered_reason` columns to `scheduled_tasks` with automatic idempotent SQLite migration.
  - Added `evaluate_stop_condition()` supporting deterministic `contains:<text>` and `regex:<pattern>` matches (zero LLM cost) as well as natural-language stop criteria evaluated via lightweight strict-JSON LLM verdicts.
  - Automatically disables the task (`enabled = False`), records `last_status = "stopped_by_condition"`, appends a stop notice to the run output, and dispatches notifications when met.
  - Exposed stop condition controls in the Scheduled Tasks UI and `llmctl__create_scheduled_task` assistant tool.
- **Enterprise Teams & Multi-User Task Targeting (#167)**:
  - Added reusable `Team` CRUD (`users.py`, `teams.json`) and admin-protected `/api/teams` REST endpoints (`GET`, `POST`, `PUT`, `DELETE`).
  - Extended scheduled tasks with `scope="users"`, `target_users`, and `target_teams`, executing once centrally (no duplicated GPU inference) and fanning out results and notifications to all resolved recipients.
  - Added **Equipos y grupos (Modo empresa)** management in Account view and multi-user/team recipient pickers in Scheduled Tasks view.
- **SPA Hot-Reload Route Persistence, Node Model Labels, MCP Buzz & Download Progress/ETA (#165)**:
  - Persisted active view, conversation (`#/chat/<id>`), and project (`#/project/<id>`) across reloads via `location.hash` + `sessionStorage` with browser `hashchange` support (`static/js/spa_routing_and_models.js`).
  - Replaced generic `(nodo online)` / `(nodo offline)` model labels with explicit node identification (`<model> · Nodo <name> (online|offline)` / `Servidor central`) across `#schedModel`, `#activeModelLabel`, and `#modelsMenu`.
  - Added **BuzzSearch** (`https://buzzsearch.ai/api/mcp`) and **Buzz Team Workspace** (`https://buzz.ferrite.run/mcp`) HTTP servers to `POPULAR_MCP_CATALOG`.
  - Added real-time GGUF download progress tracking (bytes, %, throughput, ETA) via `GET /api/models/downloads`, SSE `model_download_progress` events, and live progress bars in the Model Picker and Models view.

### Changed
- **Structural Hardening & Shared Seams (#160)**:
  - Consolidated all remaining outbound `urllib.request.urlopen()` calls across 8 modules through `http_client.safe_urlopen()` (with automated AST invariant test).
  - Decomposed `privacy.py:import_user_data_zip()` into 5 focused helpers and added `invalidate_all_sqlite_caches()` on full purge.
  - Enforced compressed (25 MiB) and cumulative uncompressed (50 MiB) caps in `skills.py:_safe_extract_tarball()` and wired `cancel_check` into `research.py` SSE streaming.
  - Extracted shared `static/js/api_client.js` (`apiFetch` / `apiJson`) with Node.js unit tests (21/21 JS tests passing).

## [0.43.1] - 2026-12-22

### Security
- **Stdio MCP Import RBAC, PDF/ZIP Decompression Bounds, CSRF & Redirect Hardening (#154)**:
  - Required admin role, non-`node_token` auth, and loopback (or explicit `homelab_allow_remote_stdio_mcp`) before importing `stdio` MCP servers in `/api/privacy/import` and `/api/nodes/sync/bundle`.
  - Required `_require_admin()` on `POST /api/skills` (`action="import"`), enforced `_verify_same_origin_csrf()` before upstream proxy mutations (`PUT`/`DELETE`/`POST`), and caught malformed port `ValueError` cleanly as `403`.
  - Bounded PDF `zlib` stream decompression (`_decompress_pdf_stream_bounded`, 16 MB cumulative cap) and enforced cumulative ZIP byte limits across `.xlsx`, `.pptx`, and `.epub` in `attachments.py`.
  - Added `_StripCrossOriginAuthRedirectHandler` and `safe_urlopen()` in `http_client.py` to strip `Authorization`, `Cookie`, `Proxy-Authorization`, and `X-Api-Key` on cross-origin 3xx redirects.

### Fixed
- **Concurrency, Runtime & Packaging (#154, #156)**:
  - Fixed lock-free `KeyError` race in `sqlite_store.py`, released `StdioMcpPool._lock` before blocking `sess.close()`, and prevented double-retrying timed-out MCP tool calls.
  - Fixed `LaunchdBackend.start()` (`kickstart` when `web_proxy=False`), `restart()` (install/start newly enabled `llmctl-web`), and `build_plist_dict()` (`DYLD_LIBRARY_PATH` for `.dylib` libs).
  - Scoped `NodeSyncDaemon._last_node_statuses` by `user_id:node.id`, recorded source deletion tombstones in `reassign_scheduled_task()`, and fixed timing flakiness in `test_v039_round7_fixes.py`.
  - Emitted `llmctl_cli-<version>.dist-info/METADATA` in `.deb` (`packaging/build.sh`) and `.rpm` (`packaging/rpm/llmctl.spec`), fixed `install.sh --link` in fresh venvs, and removed the duplicate Python 3.14 classifier in `pyproject.toml`.
- **Scalability & WCAG 2.2 Polish (#156)**:
  - Bounded `_ResearchJob.history_events` (with cursor `dropped_events`), `WebUIState._sessions` (LRU `1024`), `NotificationBus` (`max_subscribers=32`), `LoginRateLimiter` (`max_keys=2048`), `StdioMcpPool` (`max_sessions=16`, `_out_q(maxsize=256)`), and enabled `PRAGMA synchronous = NORMAL` + `wal_autocheckpoint = 1000` in `sqlite_store.py`.
  - Added `aria-label` on remaining inputs, toggle switches, and icon buttons, `role="listbox"` on `#slashMenu`/`#atMenu`, keyboard-activatable `toast-rich` with hover/focus pause, `[role="button"]:focus-visible`, `<h2>` on `#uiModalTitle`, 320px reflow fixes, and expanded Node.js tests (`tests/js/spa_a11y_and_dates.test.mjs`, 13/13 passing).

## [0.43.0] - 2026-12-22

### Security
- **RBAC, CSRF, SSRF & ZIP Bomb Hardening (#142, #144)**:
  - Enforced `_require_admin()` on MCP `stdio` creation/update, `/api/update/apply` (all scopes), and all previously fail-open admin endpoints; rejected `X-Forwarded-For` loopback spoofing.
  - Added same-origin CSRF (`Origin`/`Referer`) and strict `Content-Type: application/json` enforcement on mutating Web UI API endpoints.
  - Enforced same-origin and SSRF validation on MCP HTTP+SSE `event: endpoint` callbacks and blocked cross-origin redirects carrying secrets.
  - Bounded actual decompressed bytes read in `privacy.py` and `attachments.py` ZIP/Office/EPUB readers (immune to forged `info.file_size` headers).
  - Added `; Secure` cookie flag under HTTPS (`X-Forwarded-Proto: https`) and revoked prior sessions on re-login and password changes.

### Added
- **Acyclic 0-SCC Module Architecture & Shared SQLite Store (#146, #150)**:
  - Consolidated shared SQLite WAL/PRAGMA/`0600`/init-cache lifecycle into `sqlite_store.py` with stable `(path, inode)` cache keys.
  - Broke the 14-module deferred-import SCC into **0 SCCs** across all 74 Python modules by extracting `rag_indexer.py`, `node_sync.py`, and `schedules_store.py` (with automated Tarjan 0-SCC regression test).
  - Extracted `WebAuthAndHttpMixin` (`web_handlers_auth.py`), `WebDomainHandlersMixin` (`web_handlers_domains.py`), `static/js/markdown_renderer.js`, and `static/js/a11y_helpers.js`.
- **CI/CD Hardening, Python 3.14 Full Parity & Expanded JS Tests (#148)**:
  - Pinned all GitHub Actions across `.github/workflows/*.yml` to immutable 40-char commit SHAs and pinned RPM container builds to `fedora:42`.
  - Added Python `3.14` to macOS and Windows CI matrices (full 3.11–3.14 parity across Linux, macOS, and Windows).
  - Expanded zero-dependency Node.js SPA test suite (`tests/js/spa_markdown_and_console.test.mjs`) to 11 tests covering `renderMarkdown`, `capChipsHtml`, and `central_console.js`.

### Changed
- **Scalability & Full `turn_engine.py` Adoption (#146)**:
  - Migrated all remaining context-overflow recovery loops and tool-output clipping sites (`web_ui.py`, `telegram_bot.py`, `chat.py`, `scheduler.py`, `research.py`) to `ContextOverflowController` and `clip_tool_result`.
  - Wired `compute_entity_fingerprints()` / `diff_entity_fingerprints()` into `/api/nodes/register` and `sync_node_with_central()` for incremental entity-scoped sync.
  - Skipped `StateWatcherDaemon` disk/`rglob` polling when no SSE subscribers are connected, and bounded `_LlmctlWebServer` concurrency with a worker semaphore (`503` under saturation).
- **Documentation Sync (#148)**: Synced `README.md`, `README.es.md`, `docs/GETTING_STARTED.md`, `docs/CLI_REFERENCE.md`, and `docs/PRIVACY_AND_DATA.md`.

### Fixed
- **Concurrency, Auto-Update, Runtime & Installer Parity (#142, #144)**:
  - Preserved `update_requested` / `target_version` in `register_node_with_central()` so child-node auto-updates trigger reliably.
  - Hardened `StdioMcpPool` (skip evicting in-flight sessions, release pool lock during `Popen`/`initialize`, no double-retry on JSON-RPC application errors, `join()` reader threads before closing pipes, background idle reaper, pool invalidation on `clear`/`toggle`/`add_mcp_paths`).
  - Hardened `fs_atomic.py` (never clear held path locks, avoid mutating process `umask`, retry transient Windows `PermissionError` on `os.replace()`).
  - Fixed `turn_engine.py` low-`avail_ctx` cap, `live_sync.py` schedule `-wal` watching, `service/process.py` atomic `0600` PID / `DYLD_LIBRARY_PATH` / orphan cleanup, `service/launchd.py` error status, `updater.py` `pip uninstall` detection, `tombstones.py` dedicated lock, `install.ps1` venv `PATH` persistence, and eliminated SQLite `ResourceWarning`s in tests.
- **WCAG 2.2 Accessibility (#144)**: Added `aria-label` / `<label for>` on static and dynamic controls/icon buttons, keyboard activation on interactive cards/links, `Escape` dismissal for popovers and mobile drawer, improved `--muted` contrast (`>5.4:1`), `prefers-reduced-motion`, and responsive `#conversationsView` reflow.

## [0.42.0] - 2026-12-21

### Security
- **Critical P0/P1 Security Hardening (#126, #130)**:
  - Fixed authentication, authorization, SSRF/path-traversal (`remove_skill`, workspace symlink containment), INI newline/key injection (`presets.py`), TOML control-char escaping (`config.py`), HTTP security headers (`X-Frame-Options: DENY`, CSP `base-uri 'self'; object-src 'none'; frame-ancestors 'none'`), and frontend XSS sanitization (`safeRawUrl`, `safeUrl`, shielded Markdown links).
  - Enforced least-privilege `permissions` and mandatory test/lint/JS-check gates in `.github/workflows/release.yml`.

### Added
- **Persistent TTL Stdio MCP Pool & Legacy HTTP+SSE Support (`mcp_pool.py`, `mcp_client.py`) (#132, #136)**:
  - Added `StdioMcpPool` to reuse warm `initialize`d stdio MCP processes across turns with idle TTL eviction, automatic crash recovery, config-change invalidation, and `atexit` process-group teardown.
  - Added automatic HTTP 405 fallback to legacy MCP HTTP+SSE transport (enabling Home Assistant `/mcp_server/sse` out of the box), hash disambiguation for truncated tool names, and `replace_env` / `replace_headers` support to clear secrets.
- **Modular Architecture & Incremental Sync (`tombstones.py`, `turn_engine.py`, `fs_atomic.py`, `web_helpers.py`, `static/js/updater_and_sched_chat.js`) (#130, #136)**:
  - Extracted zero-upward-dep `tombstones.py` and decoupled `gguf.py` from `hf.py` to break circular imports.
  - Extracted shared `turn_engine.py` (`ContextOverflowController`, `clip_tool_result`) and `fs_atomic.py` (per-path locks, unique `mkstemp` files, POSIX mode preservation).
  - Added per-entity sync fingerprints (`compute_entity_fingerprints` / `diff_entity_fingerprints`) tracking SQLite `-wal` sidecars.
- **Quality, JS Unit Tests, Thread-Safe i18n & Python 3.14 CI (#138)**:
  - Added zero-dependency Node.js SPA unit tests (`tests/js/spa_utils.test.mjs`) run via `node --test` in CI and release workflows.
  - Made `i18n.py` thread/context-safe using `contextvars` (`language_scope()`), added shared `tests/conftest.py` fixtures and RBAC tests, added Python 3.14 to Linux CI, and synced `docs/CLI_REFERENCE.md` and `docs/PRIVACY_AND_DATA.md`.

### Fixed
- **Storage & Concurrency (#130)**: Enabled SQLite `WAL`, `busy_timeout = 10000`, once-per-path schema initialization, missing indexes, and `-wal`/`-shm` sidecar cleanup across `history.db`, `rag.db`, `schedules.db`, and `sessions.db`.
- **WCAG 2.2 Accessibility & Chat Streaming Race (#130)**: Added skip-link, `aria-live` regions, keyboard activation (`makeKeyboardActivatable`), modal focus traps, `inert` collapsed sidebar, accessible contrast/focus outlines/touch targets, and fixed conversation corruption when switching chats mid-stream.
- **Cross-Platform Parity & Remaining Audit Bugs (#132, #134)**:
  - Fixed `systemd` `web_proxy` managed flag updates, `launchd.restart()` web agent restart, Windows `shlex` backslash parsing and bridge `stderr` pipe deadlock, `push.py` remote `~/.local/bin` PATH, `completions.py` drift, missing node-card CSS, and installer Ollama shutdown (now opt-in via `--stop-ollama` / `-StopOllama`).
  - Fixed Deep Research CLI streaming references / `<think>` filtering / `EOFError` / Stage-2 cancellation, `global_schedules_db_path()` user-config unwrapping, word-boundary `am`/`pm` parsing, CLI chat tool-round `ctx_retry` / `/save` / custom slash commands, NFKD slash deletion, Telegram `/project` history reset and STT timeout handling, recursive HF GGUF listing, split-shard grouping in `importer.py`, `n-gpu-layers = -1` validation, Vulkan sysfs VRAM probing, orphan `web_pid` cleanup, detached restart reaping, `uninstall` ordering, and `llama-swap` `--capabilities` filtering.

## [0.41.0] - 2026-12-15

### Added
- **Per-User Authentication, Session-Bound RBAC & Revocable Node Tokens (`users.py`, `web_sessions.py`, `web_ui.py`, `static/js/central_console.js`)**:
  - Added per-user PBKDF2-SHA256 passwords (`PUT /api/users/<id>/password`) and optional username login (`POST /api/auth/login`), binding `web_sessions` rows to `user_id` so non-admin `member` accounts cannot spoof `X-LLMCTL-User`, cookies, or switch to other users (`403 Forbidden`).
  - Added revocable per-node bearer tokens (`llmctl_nt_*`) via `GET/POST /api/users/node-tokens` and `DELETE /api/users/node-tokens/<id>`, strictly locked to their owning user across `/api/nodes/register` and `/api/nodes/sync/bundle`.
- **Sync Deletion Tombstones & Read-Only Central Global Tasks on Secondary Nodes (`privacy.py`, `history.py`, `user_context.py`, `scheduler.py`, `nodes.py`)**:
  - Recorded deletion tombstones in `tombstones.json` for conversations, projects, memory facts, and scheduled tasks so deleted records never resurrect during bidirectional central ↔ node sync.
  - Exported central global tasks inside `/api/nodes/sync/bundle` so linked secondary nodes display them in read-only mode without duplicate execution.
- **Task Reassignment, Operational Alerts & Full Central Server Backups (`scheduler.py`, `web_central.py`, `privacy.py`, `web_ui.py`)**:
  - Added `reassign_scheduled_task()` and inline `Global ↔ User` reassignment in `PUT /api/schedules/<id>` (migrating task definitions and run history atomically).
  - Added live operational alerts (`collect_central_alerts()`) in `GET /api/central/overview` for offline nodes, failed tasks, high GPU VRAM, and unprotected Homelab exposure.
  - Added admin-only full central server ZIP backup (`GET /api/central/backup`) covering all user vaults, `global_schedules.json`, and `models.ini`.
- **Modular Backend & Zero-Build Frontend Architecture + CI JS Checks (`web_central.py`, `web_spa.py`, `static/js/central_console.js`, `.github/workflows/ci-linux.yml`)**:
  - Extracted Central Server overview/alerts into `web_central.py` and the Central Console JS into `static/js/central_console.js`, assembled automatically by `web_spa.py`.
  - Added `node --check` validation for all JS files in Linux CI plus automated SPA DOM/JS integrity tests.

## [0.40.0] - 2026-12-15

### Added
- **Global (Unassigned → All Nodes) vs User-Assigned Scheduled Tasks (`scheduler.py`, `web_ui.py`, `cli.py`, `cli_workspace.py`, `live_sync.py`)**:
  - Dedicated `global_schedules.db` store for unassigned central-server tasks (`scope="global"`, `target_user=""`) executed across the central server and all registered nodes, notifying all users via their own isolated notification settings.
  - User-assigned tasks (`scope="user"`) execute strictly in that user's isolated context and notify only that user.
  - Added `--global` / `--all-nodes` and `--user <uid>` CLI flags to `llmctl schedule add` / `ls`, plus strict `user_id` tagging on browser test notifications and `schedule_updated` SSE events.
- **Central Server Management Console UI (`static/index.html`, `static/styles.css`, `static/app.js`)**:
  - Automatic Central Server Console (`body.role-central`) with a direct 1-click sidebar for Users, Tasks, Notifications, Memories, Projects, Conversations, Models, Nodes, Diagnostics, and Data, plus a `Panel central` KPI & per-user matrix view, dedicated Conversations & Projects overview managers, and inline user context ribbons while keeping the chat-first UI on secondary nodes (`body.role-node`).

## [0.39.0 - 0.39.8] - 2026-12-14

### Added & Fixed
- **Scheduler, Context & Security Hardening**: Read-only BM25 MCP routing priority, adaptive CPU/GPU `top_k`, configurable task timeouts, `~/.local/bin` MCP PATH resolution, update propagation to linked child nodes via auto-sync heartbeat, runtime context cache isolation, atomic tool-call pair preservation, SSRF redirect blocking, Homelab proxy auth guards, Deep Research SSE replay/cancellation fixes, and CodeQL path-injection & non-wildcard socket probe hardening.

## [0.38.3] - 2026-12-13

### Added
- **Persistent Auto-Reconnecting SSH Reverse Bridges (`nodes.py`, `live_sync.py`, `cli_workspace.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Persisted `auto_bridge`, `last_bridge_status`, and `last_bridge_error` in `node_link.json` (while preserving `central_user`, `central_api_key`, and sync settings when running `llmctl node bridge`).
  - Added `ensure_persistent_ssh_bridge()` (non-interactive `BatchMode=yes`, automatic port-conflict fallback, and clear `ssh-copy-id` guidance when key auth is missing) and wired it into `NodeSyncDaemon.sync_once()`, `POST /api/node-link`, `POST /api/nodes/sync`, and the new `POST /api/node-link/bridge` endpoint so reverse SSH tunnels automatically reconnect after reboots, sleep/wake, or network changes.
  - Added live persistent tunnel status (`#nodeBridgeStatusLine`), one-click **Reconectar túnel SSH** button (`#reconnectBridgeBtn`), and **Mantener túnel SSH persistente** checkboxes in Web UI, plus live tunnel status in `llmctl node status`.

## [0.38.2] - 2026-12-13

### Added
- **Rename Users in Web UI, API & CLI (`users.py`, `web_ui.py`, `cli.py`, `cli_workspace.py`, `static/app.js`)**:
  - Added `rename_user()`, `PUT /api/users/<id>`, `llmctl user rename <id> <name> [--username <alias>]`, and an inline **Renombrar** panel on every user card in **Ajustes → Cuenta y usuarios** (including the primary `default` account) while keeping storage vault IDs intact.

### Fixed
- **Coherent Central ↔ Child Node Status & Automatic Tailscale/LAN Reachability (`nodes.py`, `web_ui.py`, `privacy.py`, `static/app.js`)**:
  - Added `resolve_reachable_child_api_url()` on `/api/nodes/register`: when a child node advertises a loopback URL (`127.0.0.1:18081`) without an active reverse SSH tunnel, the central server automatically probes the node's incoming LAN/Tailscale IP (`web_port` / `local_port`) so remote inference works automatically when reachable.
  - Added the explicit `connected` status (**Conectado (sin túnel)**) whenever a node has a fresh heartbeat (`last_seen_at` within 180s) but its inference URL is not reachable from the central server, synchronizing the status across the hierarchy tree, node cards, and **Cuenta y usuarios** (eliminating contradictory `Online` tree vs `Offline` card badges).
  - Moved post-sync FTS5 RAG reindexing in `POST /api/nodes/sync/bundle` to a background thread and raised sync timeouts (`12s` heartbeat / `30s` bundle) so Tailscale syncs no longer time out.

## [0.38.1] - 2026-12-13

### Fixed
- **Clear Outdated-Central Sync Diagnostics (`nodes.py`)**:
  - Replaced raw `{"error": "Not found"}` / HTTP 404 JSON strings during child-node auto-sync with an actionable message explaining that the central server needs `llmctl update` (v0.38.0+) and restart; also formatted HTTP 401 and structured JSON errors cleanly.
- **Secondary Node Web UI Clarity (`static/index.html`, `static/app.js`, `static/styles.css`)**:
  - Hid the empty *"Aún no hay nodos hijos conectados"* card on linked secondary nodes that do not host sub-nodes so the device's own role and sync card appears first.
  - Replaced *"Usuarios del servidor central"* / *"+ Añadir nuevo usuario aislado"* on secondary nodes with *"Datos locales sincronizados en este nodo"* plus a direct button to open user management on the central server.
  - Fixed sidebar conversation message counters (`8 msgs`) getting clipped when paired with long model names.

## [0.38.0] - 2026-12-13

### Added
- **Adaptive Context Budget & Automatic Overflow Recovery (`context_budget.py`, `web_ui.py`, `chat.py`, `telegram_bot.py`, `scheduler.py`, `research.py`)**:
  - Live runtime `n_ctx` detection (`/models`, `/props`, `/slots`) with fast abort on unreachable hosts, cached runtime limits, and automatic compaction/retry whenever `llama-server` returns `exceeds the available context size`.
- **Project Context Protocol, Web Search Fallback & Conversation Organization (`history.py`, `assistant_tools.py`, `web_ui.py`, `static/index.html`, `static/app.js`, `static/styles.css`)**:
  - Project chats automatically inject uploaded project files and dated sibling conversation summaries, enable `llmctl__read_project_context` and `llmctl__web_search` (SearXNG / DuckDuckGo fallback), and instruct the assistant to ask for clarification when context is missing.
  - Added moving conversations between projects (`move_web_conversation()`, `PUT /api/conversations/<id>` with automatic RAG re-indexing) and a compact project selector in `#convMetaBar`.
  - Grouped conversations by date (`Hoy`, `Ayer`, `Últimos 7 días`, `Últimos 30 días`, `Mes Año`) and added full timestamp metadata strip in chat.
- **Bidirectional Central ↔ Child Node Auto-Sync & Network Proxy (`nodes.py`, `live_sync.py`, `web_ui.py`, `cli_workspace.py`)**:
  - Added `NodeSyncDaemon`, automatic child node registration/heartbeat (`/api/nodes/register`, `/api/nodes/sync`, `/api/nodes/sync/bundle`), strict `central_user` vault scoping on sync bundles, `NodeSharingPolicy` enforcement, `can_host_subnodes` validation, and Homelab `central_api_key` Bearer authentication.
  - Auto-enabled Web UI proxy on network hosts and exposed central models on linked child nodes (`#100`).
- **Complete Multi-User Isolation Across Web UI, CLI & Telegram (`cli.py`, `cli_workspace.py`, `telegram_bot.py`, `notifications.py`, `privacy.py`, `users.py`, `web_ui.py`)**:
  - Routed CLI user-data commands (`learn`, `memory`, `project`, `history`, `research`, `data`, `mcp`, `schedule`, `notify`, `rag`, `slash`, `skill`, `node`) through `llmctl user switch`.
  - Upgraded `TelegramAssistantDaemon` to multi-user polling with `/project [name|off]`, active project context injection, and user memory.
  - Isolated `WebUIState` attachments/plans/research jobs by `owner_user_id`, tagged `user_id` on SSE `scheduled_done`, materialized `SharedSpace` folders with safe canonical path guards, and auto-reindexed FTS5 RAG on ZIP import.
- **Refined «Ajustes» Hub & Diagnostics (`static/index.html`, `static/styles.css`, `static/app.js`, `rag.py`, `web_ui.py`)**:
  - Unified settings hub with per-user linked nodes shown directly inside **Perfil y usuarios**, owner & sharing scope badges in **Memoria**, Custom `/` Commands + per-user Skills cards, configurable Level 2 RAG embeddings (with fixed stats counters), active Homelab sessions, and admin SSH tunnels management (`GET/DELETE /api/ssh`).

### Fixed
- **SSH Bridge Port Conflicts & Forwarding Diagnostics (`nodes.py`, `cli_workspace.py`)**:
  - Auto-resolved SSH bridge port conflicts and surfaced clear diagnostics when port forwarding fails (`#98`).
- **Cross-Platform CI & Security Hardening (`users.py`, `context_budget.py`)**:
  - Hardened shared directory path normalization against untainted base roots (CodeQL `py/path-injection` clean) and eliminated Windows CI timeouts.

## [0.37.0] - 2026-12-07

### Added
- **Reasoning Effort Levels (`low`, `medium`, `high`, `auto`) in CLI & Web UI (`chat.py`, `cli.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added `--reasoning-effort` / `--reasoning` (`auto|low|medium|high`) to `llmctl chat` / `llmctl code` and interactive `/reasoning [auto|low|medium|high]` inside the chat REPL.
  - Added a quick reasoning pill (`#reasoningQuickBtn`) in the Web UI composer and a 4-way selector (`#reasoningEffortSeg`) in chat session options, forwarding `reasoning_effort` to `/v1/chat/completions`.
- **Edit Scheduled Tasks in Web UI, API & CLI (`scheduler.py`, `web_ui.py`, `cli.py`, `cli_workspace.py`, `static/app.js`)**:
  - Added `update_scheduled_task()`, `PUT /api/schedules/<id>`, inline editing panel on every task card in `#scheduledView`, and `llmctl schedule edit <id>` CLI command.
- **Full CLI User Management & Secondary Node Role (`cli.py`, `cli_workspace.py`, `users.py`, `nodes.py`, `web_ui.py`)**:
  - Added `llmctl user [ls|add|use|rm|sharing|space]` for headless / CLI-only central servers (create/switch/remove isolated users, configure node sharing policies, and manage custom shared spaces).
  - Fixed hybrid node identity: devices linked as a hybrid node (`node_link.json` active) now identify with `role="node"` (*Nodo secundario (@slug)*, linked to a central user via `--central-user`) instead of appearing as a standalone primary admin user.
  - Added `llmctl node status` (aliases `central`, `info`), central-server summary lines in `llmctl status` / `llmctl node ls`, and the central server address inside the Web UI sidebar node badge so you can always see which central server a node is connected to.

## [0.36.1] - 2026-12-07

### Fixed
- **Automatic Port Conflict Resolution on `llmctl on` / `llmctl restart` (`config.py`, `service/systemd.py`, `service/process.py`)**:
  - Fixed `is_port_free()` to actually test wildcard `0.0.0.0` binding when `host` is a wildcard (`0.0.0.0` / `::` / `*`), catching listeners on any network interface instead of only `127.0.0.1`.
  - Tightened `is_llmctl_listening_on()` to require `llmctl` (`/api/auth/status` with `homelab_enabled`) or `llama-server` (`/props` or `/health` + `/models`) signatures so foreign services exposing `/health -> {"status": "ok"}` are no longer mistaken for `llmctl`.
  - Wired `ensure_available_server_ports()` into `SystemdBackend.start()`/`restart()` and `ProcessBackend.start()` so occupied ports are automatically reassigned to the next free port, systemd units are resynced, and the user is notified of the active URL.
  - Updated `_diagnose_systemd_failure()` to recognize llama-server's `couldn't bind HTTP server socket` error line, prioritize error lines in the excerpt, and bound `journalctl` reads with `--since "5 minutes ago"` and a 6s timeout so slow CPUs never time out when diagnosing crash loops.

## [0.36.0] - 2026-12-07

### Added
- **Decluttered Sidebar & Unified «Usuario» Hub (`static/index.html`, `static/styles.css`, `static/app.js`)**:
  - Reduced top sidebar navigation to 4 essential items (*Nueva conversación*, *Programado*, *Conectores MCP*, *Usuario*).
  - Consolidated *Perfil y usuarios*, *Memoria*, *Modelos*, and *Sistema y red* (*Nodos híbridos*, *Notificaciones*, *Privacidad y datos*, *Diagnóstico y logs*) into a clean sticky top hub (`#userHubBar`) + overview view (`#accountView`).
- **Scalable Multi-User Isolation & Per-User Node Sharing Policies (`users.py`, `web_ui.py`)**:
  - Added `users.py` and `/api/users`, `/api/users/switch`, `/api/users/<id>`, `/api/users/sharing`, and `/api/users/shared-spaces` endpoints so multiple users can share a central `llmctl` server with strictly isolated per-user workspaces (`<state_dir>/users/<user_id>/`) and zero data mixing.
  - Added per-user **Política de información compartida entre nodos** (`none` / `all` / `selected`, shared scopes, storage location, selected node targets, and custom shared spaces assignable to specific nodes).
- **Hierarchical Scalable Nodes (`nodes.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Extended `InferenceNode` with `parent_node_id`, `owner_user_id`, `can_host_subnodes`, and `shared_scopes`, plus cycle-safe `build_node_hierarchy()` so a central server can host nodes and nodes can host sub-nodes recursively.
- **Main-Chat Scheduled Task Builder with Guaranteed Creation (`assistant_tools.py`, `web_ui.py`, `static/app.js`)**:
  - Submitting a prompt from *Crear tarea chateando* now opens a real new conversation in `#chatView` and automatically creates the scheduled task in `Programado` (via `llmctl__create_scheduled_task` or deterministic server-side fallback `fallback_create_scheduled_task_from_text()` when smaller models answer in prose without tool calling).
- **Guaranteed CLI Chat Feedback (`chat.py`)**:
  - `llmctl chat` / `llmctl code` now always prints either the model's visible response or an explicit diagnostic explaining why no response was returned (mid-stream cut, timeout/connection error, reasoning-only empty response, empty server response, or user cancellation).

## [0.35.1] - 2026-12-07

### Fixed
- **Real Startup Health Verification & `LD_LIBRARY_PATH` for Managed `llama-server` (`service/systemd.py`, `service/process.py`)**:
  - Added `Environment="LD_LIBRARY_PATH=<bin_dir>"` in generated systemd units (and `LD_LIBRARY_PATH` propagation in `ProcessBackend`) whenever sibling `.so` libraries (`libllama.so`, `libggml.so`, `libmtmd.so`) live beside `llama-server`.
  - Auto-synced stale systemd unit files on `llmctl on` / `llmctl restart`.
  - Added post-start readiness polling (`_wait_until_ready`) to `SystemdBackend.start()` and `restart()` so `llmctl on` no longer reports false success when `llama-server` crashes immediately after launch; instead it surfaces the `journalctl` error tail and actionable fix suggestions (port conflict, missing shared library, `SIGILL` CPU incompatibility, or `models.ini` error).

## [0.35.0] - 2026-12-07

### Added
- **CLI Chat: Hidden Reasoning by Default, Thinking Spinner & Terminal Markdown (`chat.py`, `cli.py`)**:
  - Reasoning (`reasoning_content` and inline `<think>...</think>` blocks, even split across SSE chunks) is now hidden by default in `llmctl chat` / `llmctl code` (opt-in with `--show-thinking`).
  - Added a live animated spinner (`⠋ Pensando... (1.8 s)`) while waiting or reasoning on TTY terminals, clearing cleanly the moment visible output begins.
  - Added zero-dependency terminal Markdown rendering (`render_terminal_markdown` + line-buffered TTY streaming) with styled headings, bold/italic, inline code, wrapped bullets, and framed code blocks (keeping piped output plain and script-safe).
- **Own In-App Notification Center — Zero Browser OS Popups (`static/index.html`, `static/styles.css`, `static/app.js`)**:
  - Removed all `window.Notification` / `Notification.requestPermission()` browser popups completely.
  - Added a topbar notification bell (`#notifBellBtn`), unread badge, spring inbox popover (`#notifInboxPop`), and clickable rich in-app toast cards (`pushAppNotification`) for scheduled tasks, memory updates, and live events alongside Telegram and Discord channels.
- **Compact `--help` & Full `--help --extension` (`cli.py`)**:
  - `llmctl --help` and `llmctl help` now display a concise set of essential daily commands with a pointer to `llmctl --help --extension` (or `llmctl help --extension` / `--all`) for the complete advanced command catalog.

### Fixed
- **Wildcard `0.0.0.0` Client URL Bug (`config.py`, `cli.py`)**:
  - `normalize_api_root()` and `load_config()` now automatically rewrite listen-only wildcard hosts (`0.0.0.0`, `::`, `*`) to `127.0.0.1` for outbound client commands (`llmctl ps`, `llmctl chat`, etc.), and `set_config_server_endpoint()` persists `api_url` consistently.
  - Added a clear `llmctl on` / `llmctl status` hint when `llmctl ps` cannot reach a stopped local server.

## [0.34.0] - 2026-12-07

### Added
- **User-Friendly UI/UX Redesign & Continuity Motion System (`static/styles.css`, `static/index.html`, `static/app.js`)**:
  - **Global & per-turn live activity feedback**: added a smooth glowing topbar activity ribbon (`#topActivityBar`) driven by ref-counted async operations (`withActivity`), a gently breathing composer border while generating (`.composer.is-busy`), live streaming phase pills with oscillating equalizer bars (`Conectando...`, `Cargando en memoria...`, `Usando herramienta...`, `Razonando...`, `Escribiendo...`, `Listo · X.X s`), an animated edge shimmer on active thinking cards, spinning refresh icon feedback, and a floating **Ir al final** (`#scrollBottomBtn`) pill when scrolling up during active streams.
  - **Approachable onboarding & clear navigation**: added a calm local-privacy badge, welcome subtitle, and 4 staggered quick-start prompt cards (`#heroQuickPrompts`) to the empty state; grouped sidebar navigation into workspace vs. *Sistema y red* with an animated active left accent indicator; added skeleton shimmer loaders on Models and Health views and countdown progress bars on toasts (including `warn` toast styling).
  - **Accessibility & motion tokens**: introduced spring/deceleration easing and duration tokens, subtle breathing ambient background glow, universal `:focus-visible` outlines, and full `prefers-reduced-motion: reduce` support while remaining 100% offline/zero-CDN.

## [0.33.1] - 2026-12-07

### Security & Privacy
- **Generic Placeholders Everywhere (`static/index.html`, `static/app.js`, `cli.py`, `cli_workspace.py`, `config.py`, `mcp_client.py`, `troubleshoot.py`, `push.py`, `nodes.py`, `docs/HOMELAB_AND_MCPS.md`)**:
  - Replaced all concrete-looking private IP examples and specific machine aliases with generic placeholders (`<ip-servidor>`, `<usuario>@<servidor>`, `<mi-nodo>`).
- **On-Demand Live Server Address Detection & Auth Redaction (`web_ui.py`, `static/index.html`, `static/app.js`, `nodes.py`)**:
  - Stopped sending live Tailscale/LAN IPs and OS usernames passively in `GET /api/nodes`; the Web UI now displays generic templates by default and detects the server's real addresses/commands on demand via **Detectar dirección real de este servidor** (`GET /api/nodes/connect-info`) with an **Ocultar dirección detectada** toggle.
  - Redacted `homelab_address` in unauthenticated `GET /api/auth/status` responses when Homelab login is enabled.

## [0.33.0] - 2026-12-07

### Added
- **Background Hybrid SSH Bridge by Default (`nodes.py`, `cli.py`, `cli_workspace.py`)**:
  - `llmctl node bridge` now runs in the background by default on POSIX (`ssh -f -N -R ...`, authenticating interactively first and detaching cleanly so you can close the terminal), with `-F`/`--foreground` for foreground debugging and direct pointers to `llmctl ssh` / `llmctl ssh close`.
- **Server-Side Connection Address Generator (`nodes.py`, `cli.py`, `cli_workspace.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added `build_central_connect_info()`, `llmctl node invite [name]` (aliases `connect-info`, `pair`), and `GET /api/nodes/connect-info` to automatically detect the central server's Tailscale IP/MagicDNS/HTTPS serve URL, LAN IP, real configured port, and SSH user, warn if bound only to `127.0.0.1`, and output ready-to-copy URLs and `llmctl node bridge` / `link` / `add` commands.
  - Upgraded the Web UI *Cómo conectar tu equipo local* card with live detected URLs, loopback exposure alert, and 1-click Copy buttons (with HTTP LAN clipboard fallback).
- **Inline Node Link Editing & Smart TLS/Refused Diagnostics (`nodes.py`, `static/index.html`, `static/app.js`)**:
  - Added an **Editar dirección** button and inline `#nodeEditLinkPanel` in *Rol de este dispositivo* so linked nodes can update their alias, central URL, or SSH target without unlinking.
  - Enhanced `probe_central_server()` to detect `https://...:8080` TLS/HTTP mismatches (returning `suggested_url` + a 1-click fix button in the Web UI) and `Connection refused` errors with actionable guidance.

## [0.32.2] - 2026-12-07

### Added
- **CLI SSH Connection Inspector & Closer (`ssh_sessions.py`, `cli.py`, `cli_workspace.py`, `completions.py`)**:
  - Added `llmctl ssh` (`llmctl ssh ls [--tunnels] [--no-incoming]`) to list active SSH reverse bridges (`-R`), local/SOCKS tunnels (`-L`/`-D`), outgoing clients, and incoming `sshd` user sessions with PID, user, target, port forwards, and elapsed time.
  - Added `llmctl ssh close [PID|target ...] [--all] [--tunnels] [--force]` (aliases `kill`, `stop`, `rm`, plus interactive picker when run with no arguments) with built-in safety checks: refuses non-SSH PIDs and protects your own active SSH session unless `--force` is passed.
- **Automatic Free-Port Conflict Resolution & `llmctl config --port/--host` (`config.py`, `server_installer.py`, `cli.py`)**:
  - Added `is_port_free()`, `is_llmctl_listening_on()`, `find_free_port()`, `ensure_available_server_ports()`, and `set_config_server_endpoint()` so if port `8080` (or `8081`) is already occupied by another service during installation, `llmctl` automatically shifts to the next free ports and persists them in `config.toml`.
  - Added `llmctl config --port <N> [--host <IP>] [--upstream-port <N>]` to change the server address/port in one command and automatically reload the service.

### Fixed
- **Automatic Background Service Setup & Startup (`server_installer.py`, `service/systemd.py`)**:
  - `install_llama_server()` now automatically installs and starts the background service right after installing `llama-server`.
  - `SystemdBackend.restart()` now auto-installs missing user units via `start()` instead of failing with `Unit llama-server.service not found`.
- **Clean HTML Response Diagnosis & Node Central URL Guidance (`http_client.py`, `static/index.html`)**:
  - `request_json()` detects HTML responses (`<!DOCTYPE html>` / `<html>`) and raises a clear diagnostic message instead of dumping raw HTML.
  - Clarified the *URL del servidor central (Web UI)* field in *Nodos híbridos* to explicitly indicate LAN or Tailscale IP (never `127.0.0.1` from another device).

## [0.32.1] - 2026-12-07

### Fixed
- **Avoid Duplicate `llama.cpp` Installation (`install.sh`, `install.ps1`, `server_installer.py`)**:
  - Removed the redundant `llama.app` installer call (which installs a separate `llama` binary with `llama serve` rather than `llama-server`) so `install.sh`, `install.ps1`, and `llmctl server install` install a single official `ggml-org/llama.cpp` `llama-server` binary directly and register it in `config.toml`.
  - Fixed the managed `llama-server` path check in `install.sh` to look in `${XDG_STATE_HOME:-$HOME/.local/state}/llmctl/bin/llama.cpp/current/llama-server`.

## [0.32.0] - 2026-12-06

### Added
- **Explicit Node-Device Link State & Live Central Status (`nodes.py`, `web_ui.py`, `workspace_agent.py`, `cli.py`, `cli_workspace.py`, `static/index.html`, `static/app.js`)**:
  - Added persistent `node_link.json` (`NodeLinkConfig`, `load_node_link`, `save_node_link`, `clear_node_link`, `probe_central_server`) so secondary devices explicitly know and display that they act as a **Nodo híbrido** connected to a central server.
  - Auto-persisted during `llmctl node bridge` and configurable via `llmctl node link / unlink` or the new **Rol de este dispositivo** card (`#thisDeviceRoleCard`) and persistent sidebar badge (`#sidebarNodeBadge`) in the Web UI.
  - Integrated `load_node_link` into `detect_host_node_context` so `llmctl chat` / `llmctl code` always identifies linked nodes accurately.
- **1-Click Node → Central Server Data Transfer (`nodes.py`, `privacy.py`, `web_ui.py`, `cli.py`, `cli_workspace.py`, `static/index.html`, `static/app.js`)**:
  - Expanded portable export/import (`export_user_data_zip` / `import_user_data_zip`) to also include custom `/` slash commands (`slash_commands.json`), MCP servers (`mcp_servers.json`), and scheduled-task `offline_policy` / `fallback_model`.
  - Added `transfer_node_data_to_central()`, `POST /api/node-link/transfer-data`, `llmctl node transfer-data`, and the **Transferir datos al servidor central** button in the node's Web UI (with optional central password auth and optional post-transfer local cleanup).
- **Refreshed CLI Banner, Complete Help & `llama.app` Official Installer (`ui.py`, `cli.py`, `chat.py`, `server_installer.py`, `install.sh`, `install.ps1`)**:
  - Added stylized Unicode/ASCII brand banner (`Console.banner`) for `llmctl help`, `llmctl -i`, and interactive `llmctl chat` / `llmctl code`, and refreshed grouped help with all new commands (`code`, `slash`, `node link/unlink/edit/transfer-data`, `update`, `uninstall`, `config --models-max`).
  - Updated `install.sh`, `install.ps1`, and `llmctl server install` to prefer the official `llama.app` one-line installer (`https://llama.app/install.sh` / `https://llama.app/install.ps1`) with automatic fallback to GitHub Releases.

## [0.31.0] - 2026-12-06

### Added
- **CLI Workspace Coding-Agent Mode (`workspace_agent.py`, `chat.py`, `cli.py`)**:
  - Added Claude Code / Antigravity CLI-style local workspace tools (`ws__list_dir`, `ws__read_file`, `ws__search_files`, `ws__edit_file`, `ws__write_file`, `ws__delete_file`) strictly jailed inside the active working directory (`--cwd` or `Path.cwd()`).
  - Enabled automatically in interactive `llmctl chat` (toggleable via `--workspace`/`--no-workspace` and REPL commands `/ws`, `/approve`, `/cd`), plus the `llmctl code` command alias and interactive unified-diff confirmation (`[s/N/a]`, or `--yes` to auto-approve).
- **Host / Node Role Detection in CLI Chat (`workspace_agent.py`, `chat.py`, `cli.py`)**:
  - Automatically identifies whether the CLI is running on a **central server** (`central_server`), a **remote node / client** (`node_client`), or a **standalone local host** (`local_standalone`), and resolves hybrid `@node` inference targets cleanly inside `chat.py`.
  - Displays the host/node role, inference target, and local workspace root in the chat banner and injects it into the system prompt so the model always knows where inference runs vs where workspace files are read and edited.

### Fixed
- **`llama.cpp` Binary Installer (`server_installer.py`)**:
  - Fixed `fetch_release_info()` to fall back to scanning `/releases?per_page=10` whenever upstream `/releases/latest` points to a metadata-only tag without prebuilt binaries (e.g. `v1.1.1` containing only `nightly-tag.txt`).
  - Excluded accelerator-specific builds (`openvino`, `opencl`, `zdnn`) when selecting plain `linux/x86_64` CPU archives so `llama-bXXXX-bin-ubuntu-x64.tar.gz` is chosen reliably.

## [0.30.0] - 2026-12-06

### Added
- **Self-Updater & SSH Node Propagation (`updater.py`, `cli.py`, `cli_workspace.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added `llmctl update [--check] [--nodes] [--node <ref>] [--restart]` and Web UI controls (`GET /api/update/check`, `POST /api/update/apply`, `#updaterCard`, `#propagateUpdateBtn`) to check GitHub/PyPI releases, upgrade local installations (`uv`, `pipx`, managed venv, or `pip`), and propagate updates over SSH to registered hybrid nodes with per-node status reporting (`updated`, `no_ssh`, `offline`, `error`).
- **Real-Hardware Parallel Models Recommendation & CPU-Only / Unified Memory Clarity (`web_models.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added `recommend_parallel_models()` computing how many models can safely stay loaded simultaneously (`models_max`) from real dedicated VRAM, unified memory, or CPU-only RAM plus real GGUF footprints, displaying `#parallelAdvice` (with an amber warning when exceeding the recommendation).
  - Updated live memory telemetry labels so CPU-only hosts show **RAM (CPU)** and unified hosts show **Memoria unificada** instead of misleading VRAM labels.
- **Safety-First Memory Pressure Guard (`web_models.py`, `scheduler.py`, `web_ui.py`)**:
  - Added `enforce_memory_safety_before_run()` to automatically unload inactive loaded models (never interrupting active processing slots) whenever >1 model is loaded and RAM or VRAM pressure exceeds safe margins during chat, model load, or scheduled task execution.
- **CLI ↔ Web UI Alignment (`cli.py`, `cli_workspace.py`, `updater.py`)**:
  - Added `llmctl update`, `llmctl uninstall [--purge-data] [-y]`, `llmctl slash [ls|add|rm]`, `llmctl node edit <ref>`, `llmctl schedule add --offline-policy / --fallback-model`, and `llmctl config --models-max N`.
- **Turnkey `install.sh` & `install.ps1` (`install.sh`, `install.ps1`, `service/base.py`)**:
  - Installer now automatically stops and disables active `ollama` services/processes by default (opt-out with `--keep-ollama` / `-KeepOllama`), installs the hardware-matched `llama-server` binary (`llmctl server install`), installs/starts the service (`llmctl on`), and prints exact installation paths plus `llmctl uninstall`.
- **Embedded Conversational Scheduled-Task Builder (`assistant_tools.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added *«Crear tarea chateando»* (`#schedChatCard`, `assistant_mode="schedule_builder"`) inside *Programado* so users can create scheduled tasks conversationally with full awareness of central-server persistence, `@nodo` targets, `auto` VRAM mode, and `offline_policy`.
- **Auto-Select Loaded Models & Auto-Load on Chat Start (`web_models.py`, `web_ui.py`, `static/app.js`)**:
  - Loading a model in *Modelos locales* (or via live SSE `models_updated`) automatically selects it in the Chat selector.
  - Starting a conversation when no local model is loaded automatically loads the chosen model into memory (`ensure_model_loaded_for_chat`) with live status feedback.

## [0.29.0] - 2026-12-06

### Added
- **Guaranteed Visible Chat Replies & F5 Interruption Recovery (`web_ui.py`, `static/app.js`)**:
  - Added an automatic recovery pass in `/api/chat` when a reasoning model finishes with only internal reasoning tokens (`reasoning_content` / `<think>`) and zero visible text (e.g. after MCP tool calls), plus a guaranteed visible fallback notice if the model still returns empty text so chat responses are never blank.
  - Added `beforeunload` keepalive persistence and incomplete-stream detection in `app.js` so refreshing (`F5`) or losing connection mid-generation saves and renders `"Se ha interrumpido la ejecución."` clearly instead of leaving a blank bubble.
- **Editable & Always-Visible Hybrid Nodes (`nodes.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added `update_node` and `PUT /api/nodes/<id>` with an inline **Editar** panel to rename a node's alias (`@slug`), update URL/SSH/API key (or clear the API key), and automatically migrate scheduled tasks referencing `@old_slug` to `@new_slug`.
  - Exposed registered hybrid nodes and their models inside *Modelos locales* (`GET /api/models/presets` + `#modelsNodesSection`) and clarified that node API keys are optional (`solo si el nodo usa --api-key`).
- **Chat-Safe, VRAM-Smart & Offline-Node-Resilient Scheduler (`scheduler.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added `Auto (modelo ya cargado en VRAM)` scheduling mode, active-chat slot waiting (`fetch_server_slots` `is_processing`) so scheduled jobs never interrupt an active user turn, and automatic VRAM restoration of the user's previously loaded model when `models_max <= 1` causes an eviction.
  - Added per-task `offline_policy` (`fallback` [default], `defer`, `skip`) and `fallback_model` for scheduled tasks targeting hybrid nodes (`modelo@nodo`), including automatic `waiting_node` resumption in `TaskSchedulerDaemon.tick()` once the node comes back online.

## [0.28.0] - 2026-12-06

### Added
- **Chat-Created Custom `/` Slash Commands (`slash_commands.py`, `assistant_tools.py`, `web_ui.py`, `telegram_bot.py`, `live_sync.py`, `static/app.js`)**:
  - Added persistent custom `/` slash commands (`slash_commands.json`) with built-in assistant tools (`llmctl__create_slash_command`, `llmctl__list_slash_commands`, `llmctl__delete_slash_command`) so users can create, list, and delete custom `/` commands conversationally from Web UI chat or Telegram.
  - Added REST endpoints (`GET/POST /api/commands`, `DELETE /api/commands/<name>`), automatic template expansion (`{{input}}` or trailing text) in both `/api/chat` and Telegram, live SSE sync (`commands_updated`) into the `/` autocomplete popover, and automatic inclusion in Telegram's native `/` menu.

### Changed
- **Dedicated «Gestión de notificaciones» Section (`static/index.html`, `static/app.js`)**:
  - Moved Browser Push, Telegram Bot, and Discord Webhook controls out of *Programado* into a dedicated sidebar section named **Gestión de notificaciones** (`#notificationsView`), leaving *Programado* focused exclusively on server clock and scheduled tasks.

## [0.27.1] - 2026-12-06

### Fixed
- **PEP 668 `externally-managed-environment` Installer Fix (`install.sh`, `install.ps1`)**:
  - Updated `install.sh` and `install.ps1` to automatically bootstrap `uv` (no `sudo`, provides `uvx` for MCPs and manages Python >= 3.11) when neither `uv` nor `pipx` is installed.
  - Replaced the bare system `pip install --user` fallback with an isolated per-user virtual environment (`~/.local/share/llmctl/venv` + symlinks in `~/.local/bin`) so Debian 12 / Ubuntu 24.04+ (Python 3.12 PEP 668) installations succeed cleanly without `--break-system-packages`.
  - Updated `--uninstall` / `-Uninstall` to remove the managed venv and symlinks cleanly.

## [0.27.0] - 2026-12-06

### Added
- **Systemd `journalctl` Logs Fallback (`web_models.py`)**:
  - Automatically falls back to `journalctl --user -u llama-server` in *Diagnóstico y logs* when running under `systemd` without flat `.log` files in `log_dir`.
- **Custom Theme-Aware Modals & UX Polish (`static/index.html`, `static/styles.css`, `static/app.js`)**:
  - Replaced all native browser `prompt()` and `confirm()` dialogs with a unified, theme-aware modal (`uiPrompt` / `uiConfirm`) supporting Escape/Enter keyboard controls.
  - Added **Guardar y recargar** in the inline model editor (`PUT /api/models/<alias>` with `reload: true`) and a live **En paralelo (`models_max`)** selector (`POST /api/models/parallel-limit`, persisted to `config.toml`).
  - Enabled **Regenerar** on any assistant turn in the chat feed using the currently active model.
  - Added instant search (`#mcpCatalogSearch`), `1 clic` badges, and a `1 clic` zero-config filter to the MCP catalog.
  - Added a dedicated **Telegram Bot** quick-status shortcut in the sidebar (`#navTelegram`) showing live `ON`/`OFF` polling state.
- **Persistent Telegram History Synced to Web UI & RAG (`telegram_bot.py`)**:
  - Persisted Telegram conversations into `history.py` (`Telegram · ...`) across restarts and broadcasted `conversations_updated` SSE events so Telegram chats appear live in the Web UI sidebar and RAG search; `/nueva` starts a fresh thread while archiving the previous one.
- **Installable PWA & Homelab Auth Hardening (`web_sessions.py`, `web_ui.py`)**:
  - Added `GET /manifest.webmanifest` and PWA `<meta>` tags so `llmctl` can be installed on desktop and mobile.
  - Added sliding-window per-IP login rate limiting (`429 Too Many Requests` + `Retry-After`) and active session management endpoints (`GET /api/auth/sessions`, `POST /api/auth/sessions/revoke-others`).

## [0.26.0] - 2026-12-06

### Added
- **Expanded Curated MCP Connector Catalog (`mcp_client.py`)**:
  - Added 11 curated personal, productivity, knowledge & homelab connectors (21 total): **Docker**, **n8n Workflows**, **Grafana**, **Tavily Search**, **Wikipedia**, **YouTube Resúmenes**, **Zotero Biblioteca**, **Pensamiento Estructurado**, **Reloj y Zonas Horarias**, **Google Calendar**, and **Slack**.
- **Upgraded Telegram Conversational Assistant & Guided Setup (`telegram_bot.py`, `web_ui.py`, `static/index.html`, `static/app.js`)**:
  - Added rolling multi-turn conversation memory in Telegram with `/nueva` (`/reset`, `/clear`) to start a fresh chat context.
  - Added automatic native Telegram `/` command menu registration (`setMyCommands`) and automatic conflicting-webhook cleanup on `409 Conflict`.
  - Added voice note (`voice` / `audio`) handling: automatically transcribes locally via `whisper-cli` / `whisper-cpp` / `whisper` (+ `ffmpeg`) when installed, or replies with a clear dictation guide instead of silently ignoring voice messages.
  - Added live `telegram_status` daemon telemetry on `GET /api/notifications/config` and `POST /api/notifications/telegram/detect` with one-click **Detectar Chat ID** and direct bot link in the Web UI.
  - Fixed `/mcps` status icon to recognize `connected` MCP servers cleanly.

## [0.25.0] - 2026-12-06

### Added
- **Exact Per-Model GGUF & Real-Hardware Memory Simulator (`gguf.py`, `web_models.py`, `static/app.js`, `static/styles.css`)**:
  - Replaced heuristic VRAM step-tables and fallback caps with `simulate_preset_memory_fit`, computing exact per-layer weights, KV-cache footprint across all `llama.cpp` KV types (`f32`, `f16`, `bf16`, `q8_0`, `q5_1`, `q5_0`, `q4_1`, `q4_0`, `iq4_nl`), overhead, and `max_gpu_layers_for_ctx` directly from real local GGUF binary headers and real `detect_hardware()` telemetry.
  - Distinguished **hard red errors** (red input border + red text + disabled save button on physical VRAM overflow, RAM/unified OOM, exceeding native model `context_length`, bogus `n-gpu-layers > block_count`, CPU-only GPU offload, or exceeding real CPU threads) from **amber warnings** (save allowed with clear tradeoff notice for hybrid GPU+RAM offload or tight VRAM safety margin) and **green 100% GPU optimal** telemetry.
  - Upgraded `resolve_preset_gguf` to match case-insensitive Hugging Face Hub cache directories on Linux as well as `llama.cpp`'s native cache (`~/.cache/llama.cpp/` / `$LLAMA_CACHE`), preferring matching quant tags and split shard `00001`.
  - Added `color-scheme: dark` / `color-scheme: light` to `:root` and `html[data-theme="light"]` so native `<input type="number">` spin controls match the active theme cleanly.

## [0.24.0] - 2026-12-06

### Changed
- **Brand Identity & Design System (`static/styles.css`, `static/index.html`, `static/favicon.svg`)**:
  - Replaced the default blue/indigo palette with the WCAG 2.2 AA/AAA-verified **Obsidian Graphite** (dark) & **Mineral Paper** (light) theme paired with **Signal Teal** (`#2DD4BF` / `#0F766E`) accents and high-contrast CTA tokens (`--cta-fg`, `--cta-bg`, `--accent-border`).
  - Updated the offline-first typography stack to `IBM Plex Sans` + `JetBrains Mono` with `tabular-nums` on live VRAM and context meters.
  - Replaced the hexagon icon with the geometric Control Prompt + Core Node (`>●_`) vector mark in `favicon.svg`, sidebar, and login views alongside the `llm`+`ctl` wordmark.

## [0.23.0] - 2026-12-06

### Added
- **Real-Time Live Sync & Automatic Hot Reload (`live_sync.py`, `notifications.py`, `web_ui.py`, `telegram_bot.py`, `static/app.js`)**:
  - Added `StateWatcherDaemon` watching `models.ini`, `config.toml`, `mcp_servers.json`, `nodes.json`, `schedules.db`, `clock.json`, `user_memory.json`, and live router loaded-model changes whenever browser clients are connected, broadcasting typed SSE events automatically.
  - Added `publish_live_event` across all Web UI and Telegram mutations (`models_updated`, `schedule_updated`, `mcp_updated`, `nodes_updated`, `conversations_updated`, `projects_updated`, `memory_updated`) so open tabs update immediately without pressing F5.
  - Added `boot_id` and `version` to the SSE `ready` handshake with resilient auto-reconnection, seamless hot-reload on `llmctl restart` / version upgrades, tab focus/visibility resync, and optimistic instant UI updates.

## [0.22.1] - 2026-12-06

### Added
- **Reset / Cancel Button in Models Hugging Face Search (`static/index.html`, `static/app.js`)**:
  - Added `#hfResetSearchBtn` next to the Hugging Face search button to cancel an in-flight search (`AbortController`, displaying **Cancelar**) or reset the query and clear results (**Limpiar**, also triggered via `Escape`).

## [0.22.0] - 2026-12-06

### Added
- **Duplicate Model Prevention Across Web UI & CLI (`presets.py`, `hf.py`, `web_models.py`, `web_ui.py`, `static/app.js`)**:
  - Added `PresetDuplicateError` and `find_duplicate_preset` checking case-insensitive alias, normalized Hugging Face repo/quant/file, and resolved local `.gguf` paths before downloading or adding.
  - CLI commands (`llmctl add`, `llmctl hf add`, `llmctl get`) abort immediately without re-downloading duplicates; Web UI HF search marks existing models with disabled **Ya añadido** buttons and `POST /api/models/add` returns `409 Conflict`.
- **Hardware-Aware Model Edit Validators (`web_models.py`, `web_ui.py`, `static/app.js`, `static/styles.css`)**:
  - Added `compute_hardware_edit_limits` and `validate_preset_options_for_hardware` validating `ctx-size`, `n-gpu-layers` (enforcing `0` on CPU-only hosts), `threads` (capped to host CPU threads), `batch-size`/`ubatch-size`, `temp`, `top-p`, `top-k`, `flash-attn`, and `cache-type-k/v` both in `PUT /api/models/<alias>` and live in the Web UI inline editor.
- **Auto-Tune Status Detection & Parallel Slot Controls (`web_models.py`, `web_ui.py`, `static/app.js`)**:
  - Exposed `is_tuned`, `models_max`, `loaded_count`, and `hardware_limits` in `GET /api/models/presets`.
  - In **Modelos**, loaded presets switch **Cargar** to **Descargar**, unloaded presets gray out/disable **Cargar** once `models_max` parallel slots are filled, and already-tuned presets disable **Auto-tune** as **Auto-tuneado ✓** until parameters are edited.

## [0.21.1] - 2026-12-06

### Fixed
- **Always-Collapsed Model Reasoning Across All Formats (`web_ui.py`, `telegram_bot.py`, `static/app.js`, `static/styles.css`)**:
  - Routed `delta.reasoning_content`, `delta.reasoning`, and `delta.thinking` exclusively to the collapsed `Razonamiento` toggle (never expanded by default and never shown directly in the chat body).
  - Upgraded `splitThinkBlocks` and backend sanitization to extract `<think>`, `<thought>`, `<thinking>`, `<reasoning>`, `<|channel>thought...<channel|>`, unclosed streaming tags, and orphan `</think>` prefixes cleanly before rendering, persisting, copying, or exporting.
- **Language Consistency & Grammatical Quality (`web_ui.py`, `telegram_bot.py`)**:
  - Added clear system guidance enforcing same-language reasoning and responses (natural grammar, orthography, accents, and clean Markdown formatting without English thinking leakage).

### Changed
- **Highlighted "Nueva conversación" CTA (`static/index.html`, `static/styles.css`)**:
  - Styled `#navChat` with a prominent primary accent CTA button and icon badge at the top of the sidebar in both dark and light themes.

## [0.21.0] - 2026-12-06

### Added
- **Conversational Scheduled Tasks & MCP Creation (`assistant_tools.py`, `web_ui.py`)**:
  - Built-in assistant tools (`llmctl__create_scheduled_task`, `llmctl__list_scheduled_tasks`, `llmctl__create_mcp_server`, `llmctl__list_mcp_servers`) allow defining and creating scheduled tasks and MCP connectors directly by chatting (with Homelab remote-stdio security enforcement and live SSE UI refresh via `schedule_updated` / `mcp_updated`).
- **Telegram Command Assistant — Google Mini Mode (`telegram_bot.py`, `notifications.py`, `web_ui.py`)**:
  - Zero-dependency Telegram Bot long-polling daemon restricted strictly to the configured `telegram_chat_id`, supporting instant commands (`/status`, `/models`, `/load`, `/unload`, `/tasks`, `/mcps`, `/help`) and natural-language voice/text commands with tool calling.
  - Verifies live on every command whether the server/device hosting `llmctl` is active, showing explicit active status or returning a clear offline error when unreachable.
- **Server Clock, Timezone & Exact Date/Time One-Shot Schedules (`scheduler.py`, `web_ui.py`, `static/`)**:
  - Added configurable server timezone (`zoneinfo`) and manual/browser clock synchronization (`GET/POST /api/schedules/clock`), live date/time injection into LLM system prompts, and exact date/time `@once YYYY-MM-DD HH:MM` schedules that auto-disable after execution.
- **Conversation Rename & Hybrid Local RAG Search (`history.py`, `rag.py`, `web_ui.py`, `static/`)**:
  - Added `PUT /api/conversations/<id>` and sidebar rename actions for both general and project chats.
  - General conversations are now indexed in `rag.db` (strictly isolated from project RAG scopes), powering `GET /api/conversations?q=...` hybrid search by title and message content with inline matched snippets.

### Fixed
- **Sidebar Navigation for Diagnóstico y logs & Modelos (`static/app.js`)**:
  - Replaced the hardcoded sidebar click-handler list with dynamic binding across all `.nav-btn[data-view]` buttons so **Diagnóstico y logs** and **Modelos** always open reliably.
- **Chat Markdown & Reasoning Formatting (`static/app.js`, `static/styles.css`)**:
  - Protected inline code spans prior to inline Markdown formatting, added `h1`–`h6`, nested list rendering, merged multi-line paragraphs, scrollable `.table-wrap` tables, and automatic extraction of inline `<think>...</think>` blocks into the collapsible **Razonamiento** section.

## [0.20.0] - 2026-12-06

### Changed
- **Decoupled Static Frontend Assets (`src/llmctl/static/`, `web_spa.py`, `web_ui.py`)**:
  - Extracted the ~6,000-line monolithic `web_spa.py` string into standalone `index.html`, `styles.css`, `app.js`, and `favicon.svg` files loaded via `importlib.resources` (zero build, zero runtime dependencies) and served directly at `/static/*`, reducing `web_spa.py` to ~26 lines.
- **Persistent Homelab Web Sessions (`web_sessions.py`, `web_ui.py`, `privacy.py`)**:
  - Homelab login sessions are now persisted in SQLite (`sessions.db`, `0600` permissions, `PRAGMA secure_delete = ON`, SHA-256 hashed tokens) so `llmctl restart` preserves active logins without storing plaintext tokens; cleared on full privacy purge.
- **Automated Frontend JS Syntax & HTML Integrity Smoke Tests**:
  - Added pytest + CI verification running `node --check` on `src/llmctl/static/app.js` and validating unique HTML element IDs in `index.html`.

## [0.19.0] - 2026-12-06

### Added
- **Models Management View in Web UI (`web_models.py`, `web_ui.py`, `web_spa.py`)**:
  - New **Modelos** view to search Hugging Face GGUF repositories (`GET /api/models/search`), add presets with dynamic hardware-aware auto-tuning (`POST /api/models/add`), optimize existing presets (`POST /api/models/tune`), edit `models.ini` parameters inline (`PUT /api/models/<alias>`), and delete presets (`DELETE /api/models/<alias>`).
- **Persistent Project Document Library & RAG UI (`history.py`, `rag.py`, `web_ui.py`, `web_spa.py`)**:
  - Added `project_files` table in SQLite (`GET/POST/DELETE /api/projects/<id>/files`) with automatic RAG indexing by `project_id`, inclusion in `reindex_workspace_rag`, and physical cascade deletion.
  - Added **Documentos del proyecto (RAG local aislado)** card in the Project workspace with multi-file upload, live RAG chunk counter, and 1-click **Reindexar**.
- **Chat Context Indicator, Quick Session Controls & Markdown Export (`web_ui.py`, `web_spa.py`)**:
  - Added live estimated context window indicator (`#ctxUsagePill`), quick session settings popover (`temperature` & `system_prompt`), and 1-click **Exportar conversación (.md)**.
- **Attachment Previews in Chat Bubbles (`web_spa.py`)**:
  - User chat bubbles now render image thumbnails and file chips both on send and when reopening saved conversations.
- **System Health & Logs Viewer (`GET /api/system/health`, `web_models.py`, `web_spa.py`)**:
  - New **Diagnóstico y logs** view displaying `doctor` checks, active `llama-server` slots, RAG stats, and recent server log tail.

## [0.18.0] - 2026-12-06

### Added
- **Real SSE Streaming with MCP Tools (`web_ui.py`)**:
  - Replaced blocking `stream: False` tool-calling turns with live streaming (`stream_sse_json` + incremental `delta.tool_calls` assembly), so replies stream from token 1 even when MCP connectors are active and seamlessly continue streaming after tool execution.
- **Deep Upstream Cancellation (`http_client.py`, `web_ui.py`)**:
  - Added `cancel_check` to `stream_sse_json` so client disconnects close the upstream `llama-server` HTTP stream immediately and free the active slot.
- **Rich Markdown Rendering & Smart Streaming Scroll (`web_spa.py`)**:
  - Added language-labeled code blocks with 1-click **Copiar** button, ordered lists (`1.`), blockquotes (`>`), horizontal rules (`---`), strikethrough (`~~`), `requestAnimationFrame` stream coalescing, and smart auto-scroll that respects manual scroll position.
- **Edit Configured MCP Servers (`PUT /api/mcps/<id>`, `web_ui.py`, `web_spa.py`)**:
  - Added inline MCP editor on configured connector cards to update name, transport, command/args, URL, and env/headers while preserving existing credentials when left blank.

### Removed
- Removed disabled `"Fase 2"` placeholder items (*Aprendizaje guiado* and *Canvas*) from the chat composer `+` menu.

## [0.17.0] - 2026-12-06

### Added
- **Light & Dark Theme + Curated Palette + Geometric SVG Logo (`web_spa.py`)**:
  - Added a persistent light/dark mode toggle (`#themeToggleBtn`) with automatic `prefers-color-scheme` detection, full semantic CSS variables across both themes, a new neural-hexagon geometric `llmctl` logo (`FAVICON_SVG` & sidebar), and smoother continuity animations (`msgIn`, `springPop`, live VRAM loading shimmer, reduced-motion aware).
- **Cancel Active Queries & Rewind Chat History (`web_spa.py`, `web_ui.py`)**:
  - Added an animated Stop/Cancel button (`AbortController` + `Esc` shortcut + backend disconnect detection) to cancel in-flight chat or Deep Research requests immediately.
  - Added **`Volver aquí`** on every user message to rewind the conversation to that turn and restore the prompt for editing, plus **Copiar** and **Regenerar** actions on assistant responses.
- **Live VRAM Telemetry Endpoint (`GET /api/vram`) & Topbar Indicator (`web_ui.py`, `web_spa.py`)**:
  - Tracks real GPU VRAM consumption in real time (with live polling while loading a model and per-model VRAM delta measurement) and switches the model button seamlessly from **`Cargar`** to **`Liberar`**.
- **Configured MCP Server Search (`web_spa.py`)**:
  - Added an instant search bar (`#mcpSearchInput`) over configured MCP servers filtering by name, `/slug`, transport, command/URL, and exposed tools.

### Fixed
- **Router Loaded-State Alignment (`tester.py`, `web_spa.py`)**:
  - Fixed `_fetch_router_models_map` to query router `/models` first and match by both `id` and `aliases`, and added automatic status/VRAM sync on chat start/end and when opening the model picker so running models always show accurately as loaded in VRAM.
- **Auto-Swap on `model limit reached` (`service/base.py`, `troubleshoot.py`)**:
  - Automatically unloads previously loaded models and retries when `llama-server` router rejects `/models/load` due to `--models-max 1`.
- **Accurate Token Counting Before Compaction & Silent Context Handling (`context_budget.py`, `web_ui.py`, `web_spa.py`)**:
  - Resolves real `ctx-size` across preset -> global `[*]` section -> live router `/models` -> GGUF header and queries `/tokenize` before deciding whether compaction/chunking is needed, preventing unnecessary stalls (bounded chunks + `cancel_check`) and hiding internal mini-prompt progress messages from the user.
- **Clean, Minimal UI Error Messages (`troubleshoot.py`, `web_ui.py`, `web_spa.py`)**:
  - Added `simplify_error_message` / `cleanUiError` so UI error boxes and toasts show only a concise, human-readable message without raw JSON envelopes, HTTP codes, or internal URLs.
- **Clip Button Native File Explorer (`web_spa.py`)**:
  - Ensured the composer clip button always opens a clean native file picker (`openNativeFilePicker`) without folder/directory bias, and preserved the `@` / `/` chat placeholder across mode toggles.

## [0.16.0] - 2026-12-06

### Added
- **Local Hybrid RAG Engine (`rag.py`, `llmctl rag`, `/api/rag/{stats,reindex}`)**:
  - **Level 1 (always available, 0 extra VRAM)**: SQLite FTS5 + BM25 (`<5 ms` retrieval) indexing project conversations, project instructions, and user memory facts in `rag.db` (`0600`, `PRAGMA secure_delete = ON`) with strict `project_id` isolation and automatic cascading physical deletion.
  - **Level 2 (optional when an embedding preset exists in `models.ini`)**: dense float32 embeddings (`array('f')` BLOBs) via llama-server `/v1/embeddings` fused with BM25 via Reciprocal Rank Fusion (RRF).
- **Dynamic Context Budget Manager & Persistent Rolling Summaries (`context_budget.py`, `history.py`)**:
  - Resolves real `ctx-size` per model (`models.ini` + GGUF header fallback) and allocates dynamic token budgets: **15% instructions/memory, 25% project RAG/attachments, 45% recent history, 15% response headroom**.
  - Incrementally compacts evicted conversation turns into a persistent rolling summary stored in SQLite (`conversation_summaries`), avoiding redundant re-summarization across turns while keeping full cascade deletion.
- **Lazy MCP Tool Routing & `llmctl__search_tools` Meta-Tool (`mcp_client.py`, `web_ui.py`, `chat.py`)**:
  - Passes all tools directly when total MCP tools `<= 10`; when `> 10`, routes the top-K most relevant tools by pure-Python BM25 similarity and attaches `llmctl__search_tools` to dynamically activate additional tools on demand without burning thousands of schema tokens per turn.
- **Model-Ordered Scheduler Queue, Concurrency Limit & Configurable Run Retention (`scheduler.py`)**:
  - Groups due scheduled tasks by `model` (prioritizing models already loaded in VRAM) to eliminate unnecessary VRAM reloads, enforces a configurable concurrency limit (`max_concurrent=1` by default), and enforces per-task run retention (`max_runs`, `--max-runs`, default `50`) with physical pruning.

## [0.15.0] - 2026-12-05

### Added
- **Chat-Native `@` File, Folder & Mixed-Path Attachments (`context_paths.py`, Web UI & CLI)**:
  - Type **`@`** directly in the chat composer to open an interactive autocomplete menu for attaching files and folders without configuring a Filesystem MCP first.
  - **Mixed Paths (server `llmctl` + local device files/folders)**:
    - Attach local files or entire local folders (`webkitdirectory` picker or folder drag-and-drop) directly from your browser to a remote Homelab `llmctl` server via `POST /api/attachments/folder` — zero SSH or open ports required.
    - Also supports remote SSH mixed paths (`@usuario@equipo:/ruta` or `@nodo:/ruta` using a Hybrid Node's optional `ssh_target`) via `POST /api/attachments/path`.
  - Live server/host filesystem browsing via `GET /api/fs/browse?q=...` (`Tab` opens folders, `Enter` or **Adjuntar** bundles the folder/file into chat context) and automatic inline `@<path>` resolution in `/api/chat` and CLI `llmctl chat` (also supporting folders in `-f <dir>`).
- **Multiple Vaults & Multi-Path MCP Support (`mcp_client.py`, Web UI & CLI)**:
  - **Obsidian Vault** and **Filesystem** catalog cards now support connecting multiple named instances (`allow_multiple: True`) and multiple comma/newline-separated paths (`multi_arg`).
  - Added **`+ Ruta`** button on configured Stdio MCP cards (`POST /api/mcps/<id>/paths`) and CLI **`llmctl mcp add-path <mcp_ref> <path...>`** to append extra directories without recreating the connector.
  - Added optional `--ssh` / `--ssh-port` to `llmctl node add` and Web UI **Nodos híbridos** for `@nodo:/ruta` mixed paths.

### Improved
- **Discoverable Chat Placeholder**:
  - Updated the chat composer placeholder and CLI chat banner to explicitly teach both **`@`** (attach local/server files & folders) and **`/`** (MCP connectors & `/learn`).

### Fixed
- **Nextcloud MCP Direct Launch & Generic Placeholder**:
  - Updated the Nextcloud catalog preset to pass `--quiet nextcloud-mcp-server run --transport stdio --no-oauth` (previously missing `run --transport stdio`), bumped first-connect MCP discovery timeout to 45s for initial `uvx`/`npx` package downloads, and replaced the URL placeholder with a strictly generic example (`https://tu-nextcloud.ejemplo/nextcloud`).

## [0.14.0] - 2026-12-05

### Added
- **Hybrid Local + Remote Inference Mode (`nodes.py`, `llmctl node`, Web UI _Nodos híbridos_)**:
  - Run large models on a local laptop/workstation GPU while keeping all conversations, projects, user memory, schedules, and MCP connectors centralized on your Homelab server.
  - Register inference nodes via Tailscale URL or secure reverse SSH tunnel (`llmctl node bridge usuario@servidor` + `llmctl node add portatil http://127.0.0.1:18081`) from both CLI and the new **Nodos híbridos** Web UI view.
  - Online node models appear automatically in the model picker as `alias@node`; `/api/chat`, `/api/models/load`, `/api/models/unload`, Deep Research, and CLI `llmctl chat` route only LLM calls to the node while all state stays on the server.
- **Verified Local-to-Server Model Push (`push.py`, `llmctl push`)**:
  - Inspects local `.gguf` files (plus sibling `mmproj` and split shards), local `models.ini` aliases, or Ollama/LM Studio/Jan models (`--from`).
  - Probes the remote server's real GPU/VRAM/RAM via SSH (`llmctl --json gpu`) **before transferring any bytes**.
  - If the model fits, transfers via `rsync --partial --progress` (fallback `scp`), registers it with `llmctl add`, and auto-tunes it remotely with `llmctl tune --apply`.
  - If the model exceeds the server's capacity, aborts before copying, warns that the model should run locally, and prints exact Hybrid Mode commands.
- **MCP over SSH (`llmctl mcp add --ssh usuario@servidor`)**:
  - Run Stdio MCP connectors hosted on a remote Homelab server over SSH without exposing extra ports.

### Improved
- **Direct Nextcloud MCP Connector & Multi-Field Homelab Catalog**:
  - Upgraded the **Nextcloud** catalog card to connect directly via `uvx nextcloud-mcp-server` with 3 dedicated inputs (`NEXTCLOUD_HOST`, `NEXTCLOUD_USERNAME`, and `NEXTCLOUD_PASSWORD` App Password), eliminating the need to deploy a separate HTTP MCP container.
  - Added optional Bearer Token input fields to **Home Assistant** and **Paperless-ngx** catalog cards.
  - Detected HTML web pages returned by HTTP MCP URLs (`_parse_jsonrpc_http_body`) and added actionable troubleshooting guidance in `troubleshoot.py`.

## [0.13.0] - 2026-12-05

### Added
- **`/learn` Command in Web UI & CLI for User Context Memory**:
  - Type `/learn <fact>` or `/learn [preferencia|perfil|tecnologia|proyecto|contexto] <fact>` in either Web UI chat (with `/` autocomplete) or terminal `llmctl chat` to immediately save a personal memory fact into `user_memory.json` without extra model latency.
  - Type bare `/learn` after a chat turn to extract durable facts from the current conversation on demand.
  - Added top-level CLI shortcut `llmctl learn "<fact>" [-c category]`.
- **Full Web UI ↔ CLI Feature Alignment (`cli_workspace.py`)**:
  - `llmctl memory ls|add|rm|clear|on|off` — manage learned user context from the terminal.
  - `llmctl project ls|create|show|edit|rm` — manage isolated projects from the terminal, including `--file` instructions loading (`.md`, `.txt`, `.pdf`, `.docx`, etc.).
  - `llmctl mcp ls|catalog|add|connect|on|off|rm` — manage Stdio/HTTP MCP connectors from the terminal, plus `/<mcp>` invocation inside `llmctl chat`.
  - `llmctl schedule ls|add|run|runs|clear-runs|on|off|rm` — manage and trigger scheduled tasks from the terminal.
  - `llmctl notify show|set|test` — configure and test Telegram/Discord notifications from the terminal.
  - `llmctl chat --project <name|id>` and `llmctl chat --ephemeral` (temporary chat that skips history and user memory).

## [0.12.0] - 2026-12-05

### Added
- **Automatic Context-Overflow Chunking (`context_budget.py`)**:
  - Automatically detects the active model's `ctx-size` from `models.ini` and checks every chat turn (Web UI + terminal `llmctl chat`) before sending to `llama-server`.
  - When a prompt, large attachment, or long conversation exceeds `ctx-size`, `llmctl` automatically compacts older history into a rolling summary and splits oversized prompts along paragraph/line boundaries into bounded **mini-prompts** (Map-Reduce), streaming live progress (`event: status` pills in Web UI / `[INFO]` in CLI) before synthesizing the final answer.
  - Raised Web UI document attachment ceiling from 16k to 200k characters so large PDFs/DOCX/text files are processed in mini-prompts instead of being silently truncated.
- **Actionable Error Troubleshooting (`troubleshoot.py`)**:
  - Runtime, MCP, network, context, and VRAM errors now display OS-specific copy-pasteable fix instructions (e.g., installing `uv`/`uvx`, `node`/`npx`, `llama-server`, fixing `HTTP 401` auth headers, `Connection refused`, `n_ctx` limits, or OOM) directly inside MCP cards, Web UI chat errors, and CLI output.
- **Reorganized, User-Friendly Documentation (`docs/` + streamlined READMEs)**:
  - Restructured `README.md` and `README.es.md` into clean task-oriented overviews with 2-minute quickstarts and added focused guides in `docs/GETTING_STARTED.md`, `docs/HOMELAB_AND_MCPS.md`, `docs/PRIVACY_AND_DATA.md`, and `docs/CLI_REFERENCE.md`.

## [0.11.0] - 2026-12-05

### Added
- **Homelab MCP Connectors (`Nextcloud`, `Home Assistant`, `Paperless-ngx`)**:
  - Added 1-click HTTP MCP catalog presets under the new `Homelab` category, including **Nextcloud** (calendar, tasks, contacts, notes, and files) and **Paperless-ngx** (scanned documents & invoices) alongside **Home Assistant**.
- **Full User Data Sovereignty & Privacy (`Privacidad y datos` UI + `llmctl data` CLI)**:
  - New `privacy.py` module, `/api/privacy/{inventory,export,import,purge}` endpoints, Web UI **Privacidad y datos** view, and `llmctl data info|export|import|purge` CLI commands.
  - Inspect exact local file paths, sizes, and record counts (`100% local · 0 telemetry`), export all personal data as a portable `.zip` archive (with MCP secrets redacted by default), import/restore backups, and physically purge individual categories or all data.
- **Cascading Physical Deletion (`PRAGMA secure_delete = ON` + `VACUUM`)**:
  - Deleting a conversation or project now physically deletes its SQLite rows and cascade-deletes any user memory facts (`user_memory.json`) derived from those conversations (`delete_user_facts_by_conv_ids`), preventing zombie memory injection.
  - Enabled `PRAGMA secure_delete = ON` across both `history.db` and `schedules.db` plus `VACUUM` on purges so deleted data leaves zero residual bytes on disk.

### Improved
- **Collapsible MCP Tool List (`Leer más`)**:
  - Configured MCP cards show up to 6 tool badges by default with a compact `Leer más (+N)` / `Ver menos` toggle when servers expose many tools.
- **Simplified General Slash `/mcp` Invocation**:
  - The `/` composer menu now lists only general MCP connectors (`/<slug>`, e.g. `/nextcloud`, `/home-assistant`), granting the LLM access to all tools of that connector so the model decides which specific tool(s) to call.

## [0.10.0] - 2026-12-05

### Added
- **Homelab Mode & SSH Tunnel (`llmctl --set-homelab`, `llmctl config --set-homelab`, `llmctl tunnel`)**:
  - Interactive and scriptable CLI setup to expose the `llmctl` Web UI on a local LAN or Tailscale host (`bind_host`, `server_address`, `--login/--no-login`, `--ssh/--no-ssh`, `--ssh-target`, `--ssh-port`, `--allow-remote-stdio`, `--disable-homelab`) while keeping internal `llama-server` safely bound to `127.0.0.1`.
  - Optional Web UI login gate with PBKDF2-HMAC-SHA256 password hashing (200,000 iterations, constant-time verification), `HttpOnly; SameSite=Strict` session cookies (`llmctl_session`), `/api/auth/status`, `/api/auth/login`, `/api/auth/logout`, Bearer API key fallback, and dark-studio login overlay + logout button.
  - Remote Stdio MCP guard (`403 Forbidden` for non-loopback clients unless explicitly enabled via `--allow-remote-stdio`).
  - `llmctl tunnel [user@host]` opens a local SSH port-forward (`ssh -N -L ...`) to access a remote homelab Web UI securely over `127.0.0.1`.
- **Slash `/` MCP Invocation & Autocomplete in Chat**:
  - Typing `/` in the chat composer opens an interactive autocomplete menu of connected MCP servers (`/<slug>`) and tools (`/<slug>:<tool>`), with keyboard navigation (`ArrowUp`/`ArrowDown`/`Tab`/`Enter`/`Esc`).
  - Sending `/<slug> ...` or `/<slug>:<tool> ...` scopes the active MCP tool list exclusively to that server/tool, strips the slash prefix, and instructs the model to invoke it directly.
- **Projects as Expandable Folders, Full Editing & Instructions File Upload**:
  - Sidebar projects now behave as expandable colored folders listing their isolated conversations underneath with quick `+` new-chat, edit, and delete actions.
  - Full project editing (**name, color, description, instructions**) plus 1-click **Cargar archivo** button on both create and edit views supporting `.md`, `.txt`, `.pdf`, `.docx`, `.odt`, `.json`, `.yaml`, and `.csv` via `/api/attachments/extract` (`include_text=True, store=False`).

### Changed
- **Refocused MCP Catalog & Duplicate Connection Prevention**:
  - Removed coding/IDE-centric MCPs (`GitHub`, `Git`, `Context7 Docs`, `Playwright Browser`, `SQLite`, `PostgreSQL`, `Sequential Thinking`) and refocused the 1-click catalog on 8 personal/productivity/homelab connectors: `Fetch Web`, `Brave Search`, `Obsidian Vault`, `Notion`, `Todoist`, `Memory Graph`, `Filesystem`, and `Home Assistant` (HTTP).
  - Connected MCP servers no longer display duplicate Connect buttons in either the catalog or configured servers list (disconnected saved servers show `Reconectar`), and backend `POST /api/mcps` rejects duplicate names/slugs with `409 Conflict`.

## [0.9.0] - 2026-12-05

### Added
- **User Context Memory (`Memoria` view & `user_memory.json`)**:
  - Automatically learns durable user preferences, profile details, tech stack, and context in the background from non-temporary chats (`user_context.py`, owner-only `0600` storage, strictly disabled in Temporary Chats).
  - Injects known user context into chat system prompts with live SSE updates (`memory_updated`), plus full UI controls to toggle auto-learning, add facts manually, delete individual facts, or clear memory.
- **Isolated Projects Mode (`Proyectos` workspaces)**:
  - ChatGPT-style isolated project spaces (`projects` table + `project_id` on `web_conversations`) with custom per-project instructions, color tags, and cross-conversation context sharing strictly scoped within each project (zero cross-project or general-chat leakage).
- **1-Click Popular MCP Connectors Catalog**:
  - Built-in catalog of 12 popular MCP servers (`Fetch Web`, `Filesystem`, `Memory Graph`, `Context7 Docs`, `Playwright`, `Sequential Thinking`, `GitHub`, `Brave Search`, `Git Local`, `SQLite`, `PostgreSQL`, `Obsidian Vault`) with local `npx`/`uvx` runtime detection, category filters, and direct 1-click connect inside the Web UI.
- **Collapsible Scheduled Task Run History & Deletion**:
  - The `Historial` button now toggles an inline collapsible history drawer inside each scheduled task card.
  - Each execution run starts collapsed with a compact preview and expands on click to show full Markdown + `.docx`/`.md`/copy actions, alongside individual run deletion (`DELETE /api/schedules/runs/<id>`) and full task-history clearing (`DELETE /api/schedules/<task_id>/runs`).

## [0.8.4] - 2026-12-05

### Improved
- **Rich Telegram HTML Formatting & Clean Notification Headers**:
  - Removed raw `[OK]` / `[ERROR]` terminal prefixes from Telegram scheduled notifications; messages now open with a clean bold title (`<b>Title</b>`, or `⚠️ <b>Title</b>` on errors).
  - Added a linear, ReDoS-free Markdown-to-Telegram-HTML converter (`markdown_to_telegram_html`) supporting **bold**, *italic*, ~~strikethrough~~, `inline code`, fenced code blocks, headings, clean `•` bullet lists, native `<blockquote>` quotes, clickable links, and safe HTML escaping (`<`, `>`, `&`).
  - Long Telegram messages (>3900 chars) are split cleanly on paragraph boundaries instead of truncating mid-tag, with automatic clean plain-text fallback on HTTP 400.
  - Browser Push previews and Discord embed footers also strip raw Markdown noise for cleaner readability.

## [0.8.3] - 2026-12-05

### Added
- **All-in-One Model Installer & Hardware Auto-Tuner (`llmctl get [target]`)**:
  - Single-command pipeline: **remote/local GGUF `inspect`** (zero-download HTTP `Range` header parsing) → **real VRAM + KV-cache + RAM fit check** → **safety OOM gate** (blocks oversized downloads and recommends smaller quantizations from the same Hugging Face repo, overrideable with `--force`) → **confirmation** → atomic **`add` + optimal `tune` settings** (`ctx-size`, `n-gpu-layers`, `flash-attn`, `cache-type-k/v`, `cpu-moe`, `threads`, and auto-`mmproj-url`) → **router restart & `pull`/`load`** (`--no-pull`, `--no-restart`, `--json`, `-y`).
  - Supports Hugging Face specs (`org/repo[:quant]`), direct `.gguf` URLs, local `.gguf` files, and live interactive Hugging Face search (`llmctl get -i` or `llmctl get` without arguments).

## [0.8.2] - 2026-12-05

### Added
- **Per-Model CLI VRAM Control (`llmctl load [alias]` & `llmctl unload [alias | --all]`)**:
  - `llmctl load [alias]` loads a specific preset into VRAM via router `/models/load` (with automatic 1-token `/v1/chat/completions` fallback and interactive picker when `<alias>` is omitted).
  - `llmctl unload [alias | --all]` unloads a specific model from VRAM via `/models/unload`, opens an interactive picker of currently loaded models when `<alias>` is omitted in a TTY, or frees all models with `--all` (while preserving `llmctl free` and non-interactive `llmctl unload` backwards compatibility).
  - Added `load` and `unload` to grouped CLI help, command suggestions, and Bash/Zsh/Fish/PowerShell completions, backed by shared API helpers (`load_model_via_api`, `unload_model_via_api`, `list_loaded_router_models`) reused by both the CLI and Web UI.

## [0.8.1] - 2026-12-05

### Added
- **Live VRAM Load & Unload Controls in Web UI**:
  - New `POST /api/models/load` (via router `/models/load` with automatic 1-token `/v1/chat/completions` warm-load fallback) and `POST /api/models/unload` (single model or `all: true` via `try_api_unload`) endpoints, plus live GPU VRAM telemetry in `GET /api/config`.
  - The Web UI model picker now displays a live GPU VRAM usage bar, a 1-click **Liberar VRAM** button, and per-model **Cargar / Descargar** buttons.
- **Temporary Chats (`Chats temporales`)**:
  - Toggle temporary chat mode from the topbar (`Temporal`) or `+` tools menu: dashed visual indicator, skips SQLite persistence (`ephemeral: true`), and resets cleanly on refresh or new chat.
- **4-State Model Status Indicator (Yellow Warning State)**:
  - Model status dots now turn **yellow (`warn`)** whenever the selected model is online but lacks capabilities or context for the active option (e.g. Deep Research without Vision+Tools+Thinking or `<16k ctx`, attached images without `Vision`, or connected MCP servers without `Tools`).
- **Scalable Sidebar Pagination & Collapsible Accordions**:
  - **Conversaciones** and **Informes Deep Research** now collapse independently, paginate (`limit`/`offset`/`total`/`has_more`) with `"Ver más (N más)"` / `"Menos"`, and perform debounced server-side SQLite search across all saved items.
- **Dedicated Persistent Schedules Database (`schedules.db`)**:
  - Scheduled tasks and execution runs are now stored in `<config_dir>/schedules.db` (`0600` permissions), immune to `llmctl history --clear`, with automatic one-time migration from legacy rows in `history.db`.

### Fixed
- **Stale `llama.cpp` WebUI on normal `F5` refresh**: added `Clear-Site-Data: "cache"` + `no-store` headers on `GET /`, a self-unregistering Service Worker kill-switch on `/sw.js`, `/service-worker.js`, and `/registerSW.js`, and client-side Service Worker & Cache Storage cleanup on startup so `F5` always loads `llmctl`.
- Browser tab `<title>` simplified to strictly `llmctl`.

## [0.8.0] - 2026-12-04

### Added
- **Multimodal & Multi-Format Deep Research (`llmctl research`, `/research`, and Web UI)**:
  - Zero-dependency extraction for **PDF** (`pdftotext` + pure-Python fallback + Vision PNG rendering via `pdftoppm`), **DOCX, XLSX, PPTX, ODT/ODS/ODP, EPUB, HTML, Markdown, TXT, code, folders, and images** (with ZIP-bomb guard).
  - Editable multi-step research plans, agentic OpenAI `tools` web search & page reading (DuckDuckGo, SearXNG, Brave, Tavily, plus **OpenAlex & arXiv** scholarly APIs), **5-level academic rigor scale** (`--rigor 1..5`), `--local-only` offline research mode, and verified clickable inline citations.
  - Strict capability gate requiring **Vision + Tools + Thinking** (`--ignore-capabilities` override on CLI, or explicit `capabilities = vision,tools,thinking` in `models.ini`), plus automatic model badges (`Vision`, `Tools`, `Thinking`, `Code`, `Audio`, `Embed`, `MoE`, `Quant`, and live `ctx-size` / loaded status).
  - Native pure-Python **`.md` and valid OOXML `.docx` export** (`--out`, `--export`, `/export`, and 1-click Web UI download) with headings, tables, code blocks, lists, blockquotes, and clickable superscript `<w:hyperlink>` citations.
  - Persistent SQLite Deep Research report archive (`llmctl research --list | --show <id> | --export <id>`).
- **Local Web UI + Automatic Transparent Reverse Proxy (`llmctl web` & `llmctl service install --web-proxy`)**:
  - Minimalist responsive dark-studio Web UI with typewriter greeting, collapsible report/conversation filters, 3-state model status dots (green active, red unavailable, gray unselected), custom SVG favicon, fluid animations, and drag-and-drop multimodal uploads.
  - Persistent SQLite chat conversations (`web_conversations`) with automatic **90-day retention cleanup** alongside persistent Deep Research reports.
  - Transparent reverse proxy mode (`http://localhost:8080` -> `llama-server` on `:8081`) forwarding `/v1/*`, `/models*`, `/slots`, `/health`, `/infill`, and `/props` (including SSE streaming) so **Cline, OpenCode, Continue, Aider, `llmctl top`, and `llmctl chat` keep working on `:8080` with zero reconfiguration**.
  - Automatic login/boot startup across `systemd --user` (`llmctl-web.service` + `llama-server.service`), `launchd`, and `process` backends via `llmctl service install --web-proxy`.
- **Scheduled Tasks & Multi-Channel Notifications (`Programado` view & background cron daemon)**:
  - Streamlined recurring chat routines with hourly, daily, weekly, or 5-field custom cron schedules, suggestions, run history with `.docx`/`.md` export, and automatic completion alerts via **Telegram Bot, Discord Webhooks, and Browser Push Notifications (SSE + Notification API)**.
- **MCP Connectors (`Conectores MCP` view & zero-dependency JSON-RPC 2.0 client)**:
  - Add, test, toggle, and delete **Stdio** and **HTTP (JSON & Streamable SSE)** MCP servers (`0600` `mcps.json` with redacted API output), discover tools automatically, and invoke enabled MCP tools live during Web UI chat with streaming tool status pills.
- **Upgraded `llmctl chat`**: multi-format `-f/--file` extraction, `/attach <path>`, `/research <topic>`, `/export [path.docx|md]`, and `.docx` export in `/save`.

### Fixed
- `find_llama_server` now prioritizes managed/user-compiled binaries (`~/llama.cpp/build/bin/llama-server`, `~/.local/bin/llama-server`) over outdated system packages (e.g. `/usr/bin/llama-server` lacking `--models-preset`).
- `llmctl web --proxy --start-server` captures and surfaces `llama-server` stderr on startup failure and adds `Cache-Control: no-store` on `GET /` to prevent stale browser SPA caching.

## [0.7.0] - 2026-12-04

### Added
- **Bilingual CLI (`en` / `es`)**: lightweight zero-dependency i18n engine (`--lang auto|en|es`, `LLMCTL_LANG`, and `[ui].lang` in `config.toml`) with automatic OS locale detection.
- **Native GGUF v2/v3 header parser (`llmctl inspect`)**: reads architecture, quantization, layer count, attention heads/KV heads, context length, MoE metadata, chat template presence, and split-shard weights from **both local `.gguf` files AND remote Hugging Face repos / URLs via HTTP `Range` requests** (zero full-model download required).
- **Exact VRAM + KV-cache calculator & auto-tuner (`llmctl tune`)**: computes real VRAM = weights + KV cache (`f16` / `q8_0` / `q4_0`) + compute overhead against your GPU/RAM, recommends optimal `ctx-size`, `n-gpu-layers`, `flash-attn`, `cache-type-k/v`, `threads`, and `cpu-moe`, and applies them atomically with `--apply`.
- **1-command tool integrations (`llmctl env` & `llmctl integrate`)**: exports shell `OPENAI_BASE_URL`/`OPENAI_API_KEY` (`bash`, `zsh`, `fish`, `powershell`) and generates ready configs for **OpenCode, Continue, Cline, Aider, Zed, Claude Code, and `llama-swap`**.
- **Static `models.ini` linter (`llmctl validate`)**: catches router-only CLI flags mistakenly placed in `models.ini` (such as `models-max`), key typos (`ctx_size`, `ngl`), duplicate aliases, missing local files, and real VRAM/KV OOM risks.
- **Natural-language shell assistant (`llmctl cmd`)**: translates plain-language tasks into OS/shell-specific commands with optional `--explain` and safe interactive confirmation before execution.
- **Local SQLite history & benchmark regression tracking (`llmctl history`)**: logs chat turns and benchmark runs to `<state_dir>/history.db` (`0600` permissions, opt-out via `--no-log` / `LLMCTL_NO_HISTORY=1`) and shows tok/s deltas against prior runs in `llmctl bench`.
- **Zero-copy multi-app importers**: added `llmctl import lmstudio` and `llmctl import jan` alongside `import ollama`.
- **Upgraded `llmctl bench` & `llmctl top`**: long-context prefill stress tests (`--prompt-tokens N`), shareable GitHub Markdown reports (`--markdown`), and live `/slots` inference telemetry in `llmctl top`.
- **Upgraded `llmctl chat`**: multimodal vision input (`--image`, repeatable base64 `image_url`), text/code file attachments (`-f`/`--file`), `--no-think` reasoning toggle, and interactive REPL slash commands (`/help`, `/model`, `/save`, `/stats`, `/think`, `/clear`, `/system`).
- **Preset management commands**: `llmctl show [alias]` (inspect options, resolved GGUF file, and metadata summary) and `llmctl clone <source> <target> [key=value ...]` (duplicate presets with atomic overrides).

## [0.6.0] - 2026-12-04

### Added
- **`llmctl init`**: guided first-run onboarding wizard that detects hardware, initializes `config.toml` and `models.ini`, optionally installs `llama-server`, imports Ollama models or adds a first Hugging Face preset, and prints shell completion hints.
- **Interactive terminal UX engine (`ui.py`)**: arrow-key selector with live fuzzy filtering and pagination, animated progress spinner with elapsed timer, ANSI-aware adaptive tables, status badges, and automatic ASCII/non-TTY fallback.
- **Grouped help & typo suggestions**: `llmctl` / `llmctl --help` / `llmctl help` render categorized command reference with examples; unknown subcommands or preset aliases suggest closest matches (*"Did you mean?"*).
- **Optional alias pickers**: omitting `<alias>` in `pull`, `test`, `chat`, `rm`, or `set` opens an interactive preset selector.
- **Live hotkeys in `llmctl top`**: interactive controls to refresh, unload models, restart the service, or quit directly from the live dashboard, plus color-coded usage bars.
- **Global `-q/--quiet` and `-v/--verbose` flags**: script-friendly minimal output and stderr debug tracing.

### Security
- `config.toml` is now written with owner-only (`0600`) permissions on POSIX systems to protect stored API keys.

## [0.5.0] - 2026-12-04

### Added
- **`llmctl top`**: monitor en vivo de VRAM/Metal/Vulkan, RAM, CPU, estado del backend y modelos cargados en el router (`--interval`, `--once`, `--json`).
- **`llmctl import ollama`**: importación *zero-copy* de modelos GGUF (y proyectores `mmproj`) ya descargados por Ollama directamente a `models.ini`.
- **`llmctl scan <carpeta>`**: escaneo recursivo de directorios locales (LM Studio, Jan, descargas) con emparejamiento automático de `mmproj` y registro opcional con `--add`.
- **Workflows CI nativos por plataforma** (`ci-linux.yml`, `ci-macos.yml`, `ci-windows.yml`, `ci-deb.yml`, `ci-rpm.yml`) para que todos los badges del `README.md` funcionen de forma nativa en GitHub.

## [0.4.1] - 2026-12-04

### Changed
- Publicación oficial en PyPI bajo el nombre de distribución `llmctl-cli` (`uv tool install llmctl-cli`, `pipx install llmctl-cli`), manteniendo el comando `llmctl` y el módulo `llmctl`.
- `install.sh` y `install.ps1` instalan directamente desde PyPI sin requerir `git`.
- Añadido badge de PyPI en `README.md`.

## [0.4.0] - 2026-12-04

### Added
- **Soporte de modelos `.gguf` locales** (`llmctl add ./modelo.gguf [-n alias] [--mmproj ./mmproj.gguf]`): registra `model = <ruta absoluta>` (y `mmproj = <ruta absoluta>` opcional) en `models.ini` sin depender de Hugging Face.
- **Indicador de progreso en vivo en `llmctl pull`**: muestra tiempo transcurrido en terminal interactiva durante descargas/cargas largas, con soporte para presets locales y remotos.
- **Instalación remota en 1 comando sin clonar el repo**:
  - Linux / macOS: `curl -fsSL https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.sh | bash`
  - Windows (PowerShell): `irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex`
  - Universal con `uv` / `pipx`: `uv tool install git+https://github.com/Ana-Alonso/llmctl.git`
- **Archivo `LICENSE` (MIT)** y badges por plataforma/empaquetado en `README.md`.
- **Jobs `Package .deb` y `Package .rpm` en `ci.yml`** para validar empaquetado nativo en cada push.

### Fixed
- **CI Windows**: corregido el escape de barras invertidas (`\\`) en `test_systemd_render_unit`.
- **Build `.rpm` en Fedora container**: instalado `python3-rpm-macros` y añadido fallback de `%{python3_sitelib}` en `packaging/rpm/llmctl.spec`.
- **Workflow `release.yml`**: `publish-pypi` marcado como no bloqueante (`continue-on-error: true`) mientras no esté configurado el Trusted Publisher en PyPI.

## [0.3.0] - 2026-12-04

### Added
- Perfiles locales/remotos (`llmctl profile set|list|use|rm`) y autenticación Bearer (`--api-key` / `LLMCTL_API_KEY`).
- Detección de GPUs integradas/Vulkan (`vulkaninfo` + Windows CIM), conteo de núcleos físicos/lógicos de CPU y presets optimizados para equipos CPU-only (`--cpu-optimize`).
- Detección y alta automática de proyectores multimodales (`mmproj-url` con `--auto-mmproj` y en `add -i`).
- Edición atómica de presets (`llmctl set <alias> clave=valor [--unset clave]`).
- Productividad: `llmctl chat` (streaming SSE + pipes + REPL), `llmctl ps` (modelos en router) y `llmctl bench` (TTFT + tok/s comparativo).
- Instalador oficial de binarios `ggml-org/llama.cpp` (`llmctl server install|update|info`).

## [0.2.0] - 2026-12-04

### Changed
- Reescritura completa a paquete Python 3.11+ puro sin dependencias externas en runtime (`src/llmctl/`).
- Backends multiplataforma: `systemd` (Linux), `launchd` (macOS), `process` (Windows/contenedores/WSL) y `remote`.
- Subsistema `skill` nativo con descarga segura de tarballs de GitHub sin requerir `npx`.
- Protección de cachés compartidas en `llmctl rm --purge` y escritura atómica de `models.ini`.
- Autocompletado generado dinámicamente para Bash, Zsh, Fish y PowerShell.

## [0.1.0] - 2026-12-04

### Added
- Versión inicial en Bash + Python para Linux/Fedora con `systemd --user` y `nvidia-smi`.
