"""Tests for v0.27.1: PEP 668-safe install.sh & install.ps1 with auto-uv & isolated venv."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_install_scripts_auto_bootstrap_uv_and_avoid_bare_system_pip() -> None:
    sh_src = (ROOT / "install.sh").read_text(encoding="utf-8")
    ps_src = (ROOT / "install.ps1").read_text(encoding="utf-8")

    # Both scripts auto-bootstrap uv when uv/pipx are missing
    assert "https://astral.sh/uv/install.sh" in sh_src
    assert "https://astral.sh/uv/install.ps1" in ps_src

    # install.sh must never invoke bare `python3 -m pip install --user` against system Python
    assert "python3 -m pip install --user" not in sh_src
    assert "python3 -m venv" in sh_src
    assert "LLMCTL_NO_AUTO_UV" in sh_src
    assert "PEP 668" in sh_src

    # install.ps1 also uses isolated venv fallback instead of bare system pip --user
    assert "pip install --user" not in ps_src
    assert "-m venv" in ps_src


def test_install_sh_syntax_and_uninstall_cleans_managed_venv(tmp_path: Path) -> None:
    bash = shutil.which("bash")
    if not bash or sys.platform == "win32":
        return

    # 1. Bash syntax check
    chk = subprocess.run(
        [bash, "-n", str(ROOT / "install.sh")],
        check=False,
        capture_output=True,
        text=True,
    )
    assert chk.returncode == 0, chk.stderr

    # 2. Verify --uninstall removes managed venv + symlinks, preserving unrelated bins
    fake_home = tmp_path / "home"
    venv_bin = fake_home / ".local" / "share" / "llmctl" / "venv" / "bin"
    local_bin = fake_home / ".local" / "bin"
    venv_bin.mkdir(parents=True)
    local_bin.mkdir(parents=True)

    for name in ("llmctl", "llmctl-hf", "llmctl-rm"):
        target = venv_bin / name
        target.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        target.chmod(0o755)
        (local_bin / name).symlink_to(target)

    keep_bin = local_bin / "unrelated-tool"
    keep_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    env = {
        "HOME": str(fake_home),
        "PATH": "/usr/bin:/bin",
        "XDG_DATA_HOME": str(fake_home / ".local" / "share"),
    }
    res = subprocess.run(
        [bash, str(ROOT / "install.sh"), "--uninstall"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert res.returncode == 0, res.stderr
    assert not (fake_home / ".local" / "share" / "llmctl" / "venv").exists()
    for name in ("llmctl", "llmctl-hf", "llmctl-rm"):
        assert not (local_bin / name).exists()
    assert keep_bin.exists()

    # 3. Verify install.sh delegates to uv when uv is in ~/.local/bin even if not in initial PATH
    fake_uv = local_bin / "uv"
    log_file = tmp_path / "uv_args.txt"
    fake_uv.write_text(
        f'#!/bin/sh\necho "$@" >> "{log_file}"\n',
        encoding="utf-8",
    )
    fake_uv.chmod(0o755)

    # Provide a local stub for llmctl so post-install checks never invoke any host /usr/bin/llmctl
    fake_llmctl = local_bin / "llmctl"
    fake_llmctl.write_text("#!/bin/sh\necho 'llmctl 0.0.0-test'\nexit 0\n", encoding="utf-8")
    fake_llmctl.chmod(0o755)

    res_inst = subprocess.run(
        [bash, str(ROOT / "install.sh"), "--keep-ollama", "--no-server"],
        check=False,
        capture_output=True,
        text=True,
        env={
            "HOME": str(fake_home),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin").split(":")[0] + ":/usr/bin:/bin",
            "LLMCTL_NO_AUTO_UV": "1",
        },
    )
    assert res_inst.returncode == 0, res_inst.stderr
    recorded = log_file.read_text(encoding="utf-8")
    assert "tool install --force" in recorded
