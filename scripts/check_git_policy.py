#!/usr/bin/env python3
"""Enforce repository Git & PR conventions (branch format, Conventional Commits, existing issue).

Works with Python 3.11+ stdlib only (zero external dependencies):
  - Local hooks: `.githooks/pre-commit`, `.githooks/commit-msg`, or `.pre-commit-config.yaml`
  - Server-side CI: `.github/workflows/ci-pr-policy.yml`
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ALLOWED_TYPES = (
    "feat",
    "fix",
    "docs",
    "chore",
    "refactor",
    "test",
    "ci",
    "perf",
    "build",
    "style",
)
_TYPES_PATTERN = "|".join(ALLOWED_TYPES)

PROTECTED_BRANCHES = frozenset({"main", "master"})
EXEMPT_AUTHORS = frozenset({"dependabot[bot]", "app/dependabot", "github-actions[bot]"})
EXEMPT_BRANCH_PREFIXES = ("dependabot/", "alert-autofix-")

BRANCH_RE = re.compile(
    rf"^(?P<type>{_TYPES_PATTERN})/(?P<issue>[1-9][0-9]*)-(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*)$"
)
CONVENTIONAL_RE = re.compile(rf"^(?P<type>{_TYPES_PATTERN})(?:\([#a-zA-Z0-9._/-]+\))?!?: \S.*$")
ISSUE_REF_RE = re.compile(
    r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)\s+#(?P<issue>[1-9][0-9]*)",
    re.IGNORECASE,
)
ISSUE_SCOPE_RE = re.compile(r"^[a-z]+\(#(?P<issue>[1-9][0-9]*)\)!?:")


def current_git_branch() -> str:
    """Return current branch name, or empty string when HEAD is detached."""
    proc = subprocess.run(
        ["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def validate_branch_name(
    branch: str, *, allow_exempt: bool = False
) -> tuple[bool, int | None, str]:
    """Validate branch against `<type>/<issue>-<slug>` and return `(ok, issue_num, message)`."""
    clean = branch.strip()
    if not clean:
        return True, None, "Detached HEAD detected; skipping branch check."
    if allow_exempt and clean.startswith(EXEMPT_BRANCH_PREFIXES):
        return True, None, f"Branch '{clean}' is exempt."
    if clean in PROTECTED_BRANCHES:
        return (
            False,
            None,
            f"Direct commits to '{clean}' are not allowed.\n"
            f"Create an issue branch first: git checkout -b feat/<issue>-<short-slug>\n"
            f"Example: git checkout -b feat/12-gpu-probe",
        )
    match = BRANCH_RE.match(clean)
    if not match:
        allowed = ", ".join(ALLOWED_TYPES)
        return (
            False,
            None,
            f"Invalid branch name: '{clean}'.\n"
            f"Expected format: <type>/<issue>-<kebab-slug>\n"
            f"Allowed types: {allowed}\n"
            f"Example: feat/12-gpu-probe, fix/42-windows-path",
        )
    return (
        True,
        int(match.group("issue")),
        f"Branch '{clean}' is valid (issue #{match.group('issue')}).",
    )


def validate_conventional_subject(
    subject: str, *, allow_merge_revert: bool = False
) -> tuple[bool, str]:
    """Validate a commit subject or PR title against Conventional Commits."""
    line = subject.strip()
    if not line:
        return False, "Empty commit message / PR title."
    if allow_merge_revert and (
        line.startswith("Merge ") or line.startswith('Revert "') or line.startswith("fixup! ")
    ):
        return True, "Merge/Revert commit allowed."
    if not CONVENTIONAL_RE.match(line):
        allowed = ", ".join(ALLOWED_TYPES)
        return (
            False,
            f"Invalid Conventional Commit format: '{line}'.\n"
            f"Expected: <type>(<optional-scope>): <description>\n"
            f"Allowed types: {allowed}\n"
            f"Example: feat(cli): add interactive preset selector or feat(#12): add gpu probe",
        )
    return True, f"Conventional Commit subject is valid: '{line}'."


def extract_body_issues(text: str) -> list[int]:
    """Extract unique issue numbers referenced via Closes/Fixes/Resolves/Refs #N."""
    seen: list[int] = []
    for match in ISSUE_REF_RE.finditer(text or ""):
        num = int(match.group("issue"))
        if num not in seen:
            seen.append(num)
    return seen


def verify_github_issue_exists(
    repo: str, issue_number: int, *, token: str | None = None
) -> tuple[bool, str]:
    """Verify via GitHub API that *issue_number* exists in *repo* and is an Issue (not a PR)."""
    url = f"https://api.github.com/repos/{repo}/issues/{issue_number}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "llmctl-git-policy",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return (
                False,
                f"Issue #{issue_number} does not exist in {repo}. "
                f"Open an issue first before submitting a pull request.",
            )
        return False, f"GitHub API returned HTTP {exc.code} while checking issue #{issue_number}."
    except Exception as exc:
        return False, f"Failed to reach GitHub API for issue #{issue_number}: {exc}"

    if not isinstance(data, dict):
        return False, f"Unexpected GitHub API response for issue #{issue_number}."
    if "pull_request" in data:
        return (
            False,
            f"#{issue_number} in {repo} is a Pull Request, not an Issue. "
            f"Reference a real Issue number.",
        )
    state = str(data.get("state", "unknown"))
    title = str(data.get("title", "")).strip()
    return True, f"Verified issue #{issue_number} ({state}): {title}"


def check_pr_policy(
    *,
    repo: str,
    branch: str,
    title: str,
    body: str = "",
    author: str = "",
    token: str | None = None,
    skip_api: bool = False,
) -> tuple[bool, list[str]]:
    """Run full PR validation: author exemption, branch format, title, and issue existence."""
    messages: list[str] = []
    if author.strip() in EXEMPT_AUTHORS:
        return True, [f"Author '{author}' is exempt from PR policy checks."]
    if branch.strip().startswith(EXEMPT_BRANCH_PREFIXES):
        return True, [f"Branch '{branch}' is exempt from PR policy checks."]

    errors: list[str] = []

    branch_ok, branch_issue, branch_msg = validate_branch_name(branch, allow_exempt=True)
    (messages if branch_ok else errors).append(branch_msg)

    title_ok, title_msg = validate_conventional_subject(title, allow_merge_revert=False)
    (messages if title_ok else errors).append(title_msg)

    body_issues = extract_body_issues(body)
    issues_to_check: list[int] = []
    if branch_issue is not None:
        issues_to_check.append(branch_issue)
    title_scope_match = ISSUE_SCOPE_RE.match(title.strip())
    if title_scope_match:
        t_num = int(title_scope_match.group("issue"))
        if t_num not in issues_to_check:
            issues_to_check.append(t_num)
    for num in body_issues:
        if num not in issues_to_check:
            issues_to_check.append(num)

    if not issues_to_check:
        errors.append(
            "No linked issue found. Include the issue number in the branch name "
            "(e.g. feat/12-short-slug) or PR body (e.g. 'Closes #12')."
        )
    elif not skip_api:
        for num in issues_to_check:
            ok, issue_msg = verify_github_issue_exists(repo, num, token=token)
            (messages if ok else errors).append(issue_msg)

    if errors:
        return False, [*messages, *errors]
    return True, messages


def _first_commit_subject(msg_path: Path) -> str:
    for raw in msg_path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        return stripped
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate repository Git and PR policies.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_branch = sub.add_parser("branch", help="Validate branch naming (<type>/<issue>-<slug>)")
    p_branch.add_argument("--name", default="", help="Branch name (defaults to current git HEAD)")

    p_msg = sub.add_parser("commit-msg", help="Validate Conventional Commit message file")
    p_msg.add_argument("path", help="Path to commit message file")

    p_pr = sub.add_parser(
        "pr", help="Validate PR branch, title, and issue existence via GitHub API"
    )
    p_pr.add_argument("--repo", required=True, help="GitHub repository (owner/name)")
    p_pr.add_argument("--branch", required=True, help="PR head branch name")
    p_pr.add_argument("--title", required=True, help="PR title")
    p_pr.add_argument("--body", default="", help="PR body text")
    p_pr.add_argument("--author", default="", help="PR author login")
    p_pr.add_argument("--skip-api", action="store_true", help="Skip GitHub API issue lookup")

    args = parser.parse_args(argv)

    if args.cmd == "branch":
        branch_name = args.name or current_git_branch()
        ok, _, msg = validate_branch_name(branch_name, allow_exempt=False)
        stream = sys.stdout if ok else sys.stderr
        print(msg, file=stream)
        return 0 if ok else 1

    if args.cmd == "commit-msg":
        subject = _first_commit_subject(Path(args.path))
        ok, msg = validate_conventional_subject(subject, allow_merge_revert=True)
        stream = sys.stdout if ok else sys.stderr
        print(msg, file=stream)
        return 0 if ok else 1

    if args.cmd == "pr":
        body_text = args.body or os.environ.get("PR_BODY", "")
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None
        ok, msgs = check_pr_policy(
            repo=args.repo,
            branch=args.branch,
            title=args.title,
            body=body_text,
            author=args.author,
            token=token,
            skip_api=args.skip_api,
        )
        stream = sys.stdout if ok else sys.stderr
        for line in msgs:
            print(line, file=stream)
        return 0 if ok else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
