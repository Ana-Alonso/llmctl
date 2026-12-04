"""Tests for scripts/check_git_policy.py (branch format, commits, and GitHub issue check)."""

from __future__ import annotations

import importlib.util
import io
import json
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "check_git_policy.py"
_SPEC = importlib.util.spec_from_file_location("check_git_policy", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
policy: Any = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(policy)


def test_validate_branch_name() -> None:
    ok, issue, _ = policy.validate_branch_name("feat/12-gpu-probe")
    assert ok is True
    assert issue == 12

    ok, issue, _ = policy.validate_branch_name("fix/404-windows-path-fix")
    assert ok is True
    assert issue == 404

    # Detached HEAD allowed
    ok, issue, _ = policy.validate_branch_name("")
    assert ok is True
    assert issue is None

    # Direct commits to main blocked
    ok, _, msg = policy.validate_branch_name("main")
    assert ok is False
    assert "not allowed" in msg

    # Missing issue number or bad slug rejected
    for bad in ("feat/no-issue", "feat/0-zero", "random-branch", "feat/12-UpperCase", "bug/12-x"):
        ok, _, _ = policy.validate_branch_name(bad)
        assert ok is False, bad

    # Dependabot exempt only when allow_exempt=True
    assert policy.validate_branch_name("dependabot/uv/ruff-0.12", allow_exempt=True)[0] is True
    assert policy.validate_branch_name("dependabot/uv/ruff-0.12", allow_exempt=False)[0] is False


def test_validate_conventional_subject() -> None:
    assert policy.validate_conventional_subject("feat: add init wizard")[0] is True
    assert policy.validate_conventional_subject("fix(cli): handle empty preset")[0] is True
    assert policy.validate_conventional_subject("feat(#12): detect Vulkan iGPU")[0] is True
    assert policy.validate_conventional_subject("refactor(ui)!: drop old helper")[0] is True
    assert policy.validate_conventional_subject("Merge branch 'main'", allow_merge_revert=True)[0]
    assert policy.validate_conventional_subject('Revert "feat: x"', allow_merge_revert=True)[0]

    assert policy.validate_conventional_subject("added stuff")[0] is False
    assert policy.validate_conventional_subject("feat:no-space")[0] is False
    assert (
        policy.validate_conventional_subject("Merge branch 'main'", allow_merge_revert=False)[0]
        is False
    )


def test_extract_body_issues() -> None:
    body = "Summary\n\nCloses #12\nAlso refs #34 and fixes #12."
    assert policy.extract_body_issues(body) == [12, 34]
    assert policy.extract_body_issues("No links here") == []


def test_verify_github_issue_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeResp:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._data = json.dumps(payload).encode("utf-8")

        def read(self) -> bytes:
            return self._data

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    # Real issue -> OK
    monkeypatch.setattr(
        policy.urllib.request,
        "urlopen",
        lambda req, timeout=None: _FakeResp({"number": 12, "state": "open", "title": "Add probe"}),
    )
    ok, msg = policy.verify_github_issue_exists("Ana-Alonso/llmctl", 12, token="tok")
    assert ok is True
    assert "#12" in msg

    # Pull request returned by /issues endpoint -> rejected
    monkeypatch.setattr(
        policy.urllib.request,
        "urlopen",
        lambda req, timeout=None: _FakeResp({"number": 5, "pull_request": {"url": "..."}}),
    )
    ok, msg = policy.verify_github_issue_exists("Ana-Alonso/llmctl", 5)
    assert ok is False
    assert "Pull Request" in msg

    # 404 -> rejected
    def _raise_404(req: Any, timeout: Any = None) -> Any:
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", Message(), io.BytesIO(b"{}"))

    monkeypatch.setattr(policy.urllib.request, "urlopen", _raise_404)
    ok, msg = policy.verify_github_issue_exists("Ana-Alonso/llmctl", 999)
    assert ok is False
    assert "does not exist" in msg


def test_check_pr_policy_and_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Dependabot is exempt
    ok, _ = policy.check_pr_policy(
        repo="Ana-Alonso/llmctl",
        branch="dependabot/github_actions/actions/checkout-7",
        title="chore(deps): bump actions/checkout",
        author="dependabot[bot]",
        skip_api=False,
    )
    assert ok is True

    # Valid PR with mocked GitHub API issue check
    monkeypatch.setattr(
        policy,
        "verify_github_issue_exists",
        lambda repo, num, token=None: (True, f"Verified #{num}"),
    )
    ok, msgs = policy.check_pr_policy(
        repo="Ana-Alonso/llmctl",
        branch="feat/12-gpu-probe",
        title="feat(hardware): detect Vulkan iGPU",
        body="Closes #12",
        author="contributor",
    )
    assert ok is True
    assert any("#12" in m for m in msgs)

    # Valid PR with (#N) scope in title also verified against GitHub API
    checked: list[int] = []
    monkeypatch.setattr(
        policy,
        "verify_github_issue_exists",
        lambda repo, num, token=None: (checked.append(num), (True, f"Verified #{num}"))[1],
    )
    ok, _ = policy.check_pr_policy(
        repo="Ana-Alonso/llmctl",
        branch="feat/12-gpu-probe",
        title="feat(#15): detect Vulkan iGPU",
        body="",
        author="contributor",
    )
    assert ok is True
    assert checked == [12, 15]

    # CLI commit-msg and branch subcommands
    msg_file = tmp_path / "COMMIT_EDITMSG"
    msg_file.write_text("# comment\nfix(cli): handle missing alias\n", encoding="utf-8")
    assert policy.main(["commit-msg", str(msg_file)]) == 0
    assert policy.main(["branch", "--name", "fix/7-missing-alias"]) == 0
    assert policy.main(["branch", "--name", "main"]) == 1
