# Contributing to llmctl

Thank you for your interest in contributing to `llmctl`!

## Design Principles

- **Zero third-party runtime dependencies**: `src/llmctl/` must use the Python 3.11+ standard library only.
- **Cross-platform by default**: Changes should work cleanly on Linux, macOS, and Windows (avoid assuming POSIX-only paths or tools without fallbacks).
- **Safe file writes**: Configuration and preset writes (`config.toml`, `models.ini`) should be atomic, and files containing credentials must use `0600` permissions on POSIX.

## Local Setup & Git Hooks

```bash
git clone https://github.com/Ana-Alonso/llmctl.git
cd llmctl
uv sync --all-groups
make install-hooks     # activates .githooks/ (branch format, Conventional Commits, ruff & ty)
```

*(If you use the `pre-commit` CLI, `.pre-commit-config.yaml` is also supported via `pre-commit install`.)*

## Branch, Commit & Issue Policy

Both local hooks and the `PR Policy` GitHub Actions workflow enforce:

1. **An existing GitHub Issue**: Open an issue first (or pick an existing one) before starting work. The CI verifies via the GitHub API that the referenced issue `#N` actually exists.
2. **Branch format**: `<type>/<issue>-<kebab-slug>` (no direct commits to `main`).
   - Allowed types: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `ci`, `perf`, `build`, `style`
   - Examples: `feat/12-gpu-probe`, `fix/42-windows-path`, `docs/7-update-readme`
3. **Commit messages & PR title**: [Conventional Commits](https://www.conventionalcommits.org/) (`<type>(<optional-scope>): <description>`, e.g. `feat(cli): add interactive selector` or `feat(#12): add gpu probe`).
4. **PR body**: Link the issue using `Closes #12`, `Fixes #12`, or `Refs #12`.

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

1. Open or pick an existing GitHub Issue (`#N`).
2. Fork the repository and create a branch from `main` matching `<type>/<issue>-<slug>` (e.g. `feat/12-my-feature`).
3. Write or update unit tests in `tests/` covering your changes.
4. Open a pull request with a Conventional Commit title and `Closes #<N>` in the description.
