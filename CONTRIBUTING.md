# Contributing to llmctl

Thank you for your interest in contributing to `llmctl`!

## Design Principles

- **Zero third-party runtime dependencies**: `src/llmctl/` must use the Python 3.11+ standard library only.
- **Cross-platform by default**: Changes should work cleanly on Linux, macOS, and Windows (avoid assuming POSIX-only paths or tools without fallbacks).
- **Safe file writes**: Configuration and preset writes (`config.toml`, `models.ini`) should be atomic, and files containing credentials must use `0600` permissions on POSIX.

## Local Setup

```bash
git clone https://github.com/Ana-Alonso/llmctl.git
cd llmctl
uv sync --all-groups
```

## Running Checks

Before opening a pull request, make sure all checks pass:

```bash
make lint          # ruff format --check, ruff check, ty check src/
make test-cov      # pytest with >= 80% coverage requirement
```

To auto-format code:

```bash
make format
```

## Pull Request Process

1. Fork the repository and create a branch from `main` (e.g. `feat/my-feature` or `fix/my-bug`).
2. Write or update unit tests in `tests/` covering your changes.
3. Follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `chore:`, `test:`).
4. Open a pull request describing what changed, why, and how it was tested.
