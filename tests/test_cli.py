"""End-to-end CLI command tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from llmctl import cli
from llmctl.presets import add_preset


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 0
    assert "llmctl" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "llmctl" in capsys.readouterr().out


def test_cli_add_ls_rm_shared_cache_safety(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ini = tmp_path / "models.ini"
    cache = tmp_path / "hf_hub"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))

    # Add two aliases pointing to the same HF repo
    assert (
        cli.main(
            [
                "add",
                "unsloth/Shared-GGUF",
                "-n",
                "m1",
                "--file",
                "a.gguf",
                "--no-restart",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "add",
                "unsloth/Shared-GGUF",
                "-n",
                "m2",
                "--file",
                "b.gguf",
                "--no-restart",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )

    repo_cache = cache / "models--unsloth--Shared-GGUF"
    repo_cache.mkdir(parents=True)
    (repo_cache / "blob.bin").write_bytes(b"1234")

    # ls --json works with --json after subcommand
    capsys.readouterr()
    assert cli.main(["ls", "--json", "--ini", str(ini)]) == 0
    ls_data = json.loads(capsys.readouterr().out)
    assert [p["name"] for p in ls_data["presets"]] == ["m1", "m2"]

    # rm m1 --purge MUST NOT delete shared cache because m2 still uses it
    capsys.readouterr()
    assert cli.main(["rm", "m1", "--purge", "--no-restart", "--json", "--ini", str(ini)]) == 0
    rm1 = json.loads(capsys.readouterr().out)
    assert rm1["shared_cache_preserved"] is True
    assert repo_cache.is_dir()

    # rm m2 --purge CAN now delete the cache
    capsys.readouterr()
    assert cli.main(["rm", "m2", "--purge", "--no-restart", "--json", "--ini", str(ini)]) == 0
    rm2 = json.loads(capsys.readouterr().out)
    assert rm2["shared_cache_preserved"] is False
    assert rm2["freed_bytes"] == 4
    assert not repo_cache.exists()


def test_cli_clean_dry_run_and_yes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ini = tmp_path / "models.ini"
    cache = tmp_path / "hub"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    add_preset(ini, "keep", "org/Keep-GGUF")

    orphan = cache / "models--org--Orphan-GGUF"
    orphan.mkdir(parents=True)
    (orphan / "f.gguf").write_bytes(b"0" * 100)

    assert cli.main(["clean", "--dry-run", "--json", "--ini", str(ini)]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["dry_run"] is True
    assert len(dry["orphans"]) == 1
    assert orphan.is_dir()

    assert cli.main(["clean", "--yes", "--json", "--ini", str(ini)]) == 0
    cleaned = json.loads(capsys.readouterr().out)
    assert cleaned["freed_bytes"] == 100
    assert not orphan.exists()


def test_cli_completions_all_shells(capsys: pytest.CaptureFixture[str]) -> None:
    for shell in ("bash", "zsh", "fish", "powershell"):
        assert cli.main(["completion", shell]) == 0
        out = capsys.readouterr().out
        assert "llmctl" in out
        assert "logs" in out


def test_cli_gpu_doctor_config_and_compat(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = tmp_path / "config.toml"
    ini = tmp_path / "models.ini"

    assert cli.main(["config", "--init", "--config", str(cfg)]) == 0
    assert cfg.is_file()
    capsys.readouterr()

    assert cli.main(["config", "--show", "--json", "--config", str(cfg), "--ini", str(ini)]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["models_ini"] == str(ini)

    assert cli.main(["gpu", "--json"]) == 0
    gpu_data = json.loads(capsys.readouterr().out)
    assert "ram_total_gb" in gpu_data

    assert cli.main(["doctor", "--json", "--ini", str(ini), "--backend", "process"]) == 0
    doc_data = json.loads(capsys.readouterr().out)
    assert doc_data["ok"] is True

    # Compat entrypoint llmctl-hf / llmctl-rm
    assert (
        cli.main_add_compat(["org/Test-GGUF", "-n", "t1", "--no-restart", "--ini", str(ini)]) == 0
    )
    assert cli.main_rm_compat(["t1", "--no-restart", "--ini", str(ini)]) == 0


def test_cli_human_outputs_and_subcommands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ini = tmp_path / "models.ini"
    skills_dir = tmp_path / "skills"
    monkeypatch.setenv("LLMCTL_SKILLS_DIR", str(skills_dir))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))

    # Empty ls, gpu, doctor human output
    assert cli.main(["ls", "--ini", str(ini)]) == 0
    assert cli.main(["gpu"]) == 0
    assert cli.main(["doctor", "--ini", str(ini), "--backend", "process"]) == 0
    assert cli.main(["service", "info", "--backend", "process", "--ini", str(ini)]) == 0

    # Skill local add, list, names-only, rm
    local_skill = tmp_path / "my-skill"
    local_skill.mkdir()
    (local_skill / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
    assert cli.main(["skill", "add", str(local_skill)]) == 0
    capsys.readouterr()
    assert cli.main(["skill", "list", "--names-only"]) == 0
    assert capsys.readouterr().out.strip() == "my-skill"
    assert cli.main(["skill", "list"]) == 0
    assert cli.main(["skill", "rm", "my-skill"]) == 0

    # Pull mocked HTTP
    capsys.readouterr()
    monkeypatch.setattr(cli, "request_json", lambda url, **kw: {"choices": []})
    assert cli.main(["pull", "demo-model", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    # Remote status, free, logs & unsupported start/stop/restart
    monkeypatch.setattr(
        "llmctl.service.remote.probe_api_status",
        lambda cfg: (True, ["qwen-coder"]),
    )
    monkeypatch.setattr(
        "llmctl.service.remote.try_api_unload",
        lambda cfg: (True, "VRAM liberada vía API"),
    )
    assert cli.main(["status", "--backend", "remote", "--api-url", "http://10.0.0.5:8080"]) == 0
    assert cli.main(["free", "--backend", "remote", "--api-url", "http://10.0.0.5:8080"]) == 0
    assert cli.main(["on", "--backend", "remote", "--api-url", "http://10.0.0.5:8080"]) == 1
    assert cli.main(["off", "--backend", "remote", "--api-url", "http://10.0.0.5:8080"]) == 1
    assert cli.main(["restart", "--backend", "remote", "--api-url", "http://10.0.0.5:8080"]) == 1
    assert (
        cli.main(
            ["logs", "--no-follow", "--backend", "remote", "--api-url", "http://10.0.0.5:8080"]
        )
        == 1
    )

    # Interactive menu -> option 3 (ls) and cancel
    monkeypatch.setattr("builtins.input", lambda _: "3")
    assert cli.main(["-i", "--ini", str(ini)]) == 0
    monkeypatch.setattr("builtins.input", lambda _: "x")
    assert cli.main(["-i", "--ini", str(ini)]) == 0


def test_cli_skill_run_test_human_and_rm_interactive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ini = tmp_path / "models.ini"
    cache = tmp_path / "hub"
    skills_dir = tmp_path / "skills"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.setenv("LLMCTL_SKILLS_DIR", str(skills_dir))
    add_preset(ini, "demo", "org/Demo-GGUF")

    # skill run with --file
    sk_dir = skills_dir / "lint-skill"
    sk_dir.mkdir(parents=True)
    (sk_dir / "SKILL.md").write_text("# Lint\n", encoding="utf-8")
    ctx_file = tmp_path / "sample.py"
    ctx_file.write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(
        "llmctl.skills.request_json",
        lambda url, **kw: {
            "choices": [{"message": {"content": "LGTM", "reasoning_content": "checked"}}]
        },
    )
    assert cli.main(["skill", "run", "lint-skill", "demo", "-p", "check", "-f", str(ctx_file)]) == 0
    assert cli.main(["skill", "run", "lint-skill", "demo", "--json"]) == 0
    assert cli.main(["skill", "import"]) == 0
    assert cli.main(["skill", "import", "--json"]) == 0

    # test human output
    monkeypatch.setattr(
        "llmctl.tester.request_json",
        lambda url, **kw: {
            "choices": [{"message": {"content": "Funciona"}}],
            "timings": {"predicted_per_second": 45.0, "prompt_per_second": 100.0},
        },
    )
    assert cli.main(["test", "demo", "--text", "--ini", str(ini)]) == 0

    # rm -i interactive
    answers = iter(["1", "n"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert cli.main(["rm", "-i", "--no-restart", "--ini", str(ini)]) == 0

    # clean when empty
    assert cli.main(["clean", "--ini", str(ini)]) == 0
