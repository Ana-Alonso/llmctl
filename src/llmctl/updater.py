"""Self-updater and SSH hybrid-node update propagation for llmctl."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from llmctl import __version__
from llmctl.config import AppConfig
from llmctl.http_client import HttpError, request_json
from llmctl.nodes import InferenceNode, find_node, load_nodes

PACKAGE_NAME = "llmctl-cli"
GITHUB_LATEST_RELEASE_URL = "https://api.github.com/repos/Ana-Alonso/llmctl/releases/latest"
PYPI_JSON_URL = "https://pypi.org/pypi/llmctl-cli/json"
INSTALL_SH_URL = "https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.sh"

_SSH_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:\[\]-]{0,250}$")


@dataclass(slots=True)
class UpdateCheckResult:
    current_version: str
    latest_version: str
    update_available: bool
    release_url: str = ""
    source: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class UpdateActionResult:
    ok: bool
    method: str
    previous_version: str
    new_version: str
    restarted: bool = False
    output: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class NodeUpdateResult:
    node_id: str
    node_name: str
    slug: str
    status: str  # "updated" | "no_ssh" | "offline" | "error"
    ok: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_semver(raw: str) -> tuple[int, ...]:
    """Parse a version tag like `v0.30.0` into comparable integer parts."""
    clean = raw.strip().lstrip("vV")
    if not clean:
        return (0,)
    parts: list[int] = []
    for chunk in clean.split("."):
        m = re.match(r"^(\d+)", chunk.strip())
        if not m:
            break
        parts.append(int(m.group(1)))
    return tuple(parts) if parts else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True when *latest* is strictly greater than *current*."""
    a = parse_semver(latest)
    b = parse_semver(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


def check_latest_release(*, timeout: float = 6.0) -> UpdateCheckResult:
    """Query GitHub Releases (with PyPI fallback) to check whether a newer release exists."""
    current = __version__
    gh_err = ""
    try:
        gh_data = request_json(
            GITHUB_LATEST_RELEASE_URL,
            timeout=timeout,
            headers={"Accept": "application/vnd.github+json", "User-Agent": f"llmctl/{current}"},
        )
        if isinstance(gh_data, dict):
            tag = str(gh_data.get("tag_name") or "").strip().lstrip("vV")
            rel_url = str(gh_data.get("html_url") or "").strip()
            if tag:
                return UpdateCheckResult(
                    current_version=current,
                    latest_version=tag,
                    update_available=is_newer_version(tag, current),
                    release_url=rel_url,
                    source="github",
                )
    except (HttpError, OSError, ValueError) as exc:
        gh_err = str(exc)

    try:
        pypi_data = request_json(
            PYPI_JSON_URL,
            timeout=timeout,
            headers={"User-Agent": f"llmctl/{current}"},
        )
        info = pypi_data.get("info", {}) if isinstance(pypi_data, dict) else {}
        ver = str(info.get("version") or "").strip()
        if ver:
            return UpdateCheckResult(
                current_version=current,
                latest_version=ver,
                update_available=is_newer_version(ver, current),
                release_url=f"https://pypi.org/project/{PACKAGE_NAME}/{ver}/",
                source="pypi",
            )
    except (HttpError, OSError, ValueError) as exc:
        err = gh_err or str(exc)
        return UpdateCheckResult(
            current_version=current,
            latest_version=current,
            update_available=False,
            error=err,
        )

    return UpdateCheckResult(
        current_version=current,
        latest_version=current,
        update_available=False,
        error=gh_err,
    )


def _managed_venv_pip() -> Path | None:
    base = Path.home() / ".local" / "share" / "llmctl" / "venv"
    cand = base / ("Scripts/pip.exe" if os.name == "nt" else "bin/pip")
    return cand if cand.is_file() else None


def detect_install_method() -> str:
    """Detect how llmctl is installed on this host (`uv`, `venv`, `pipx`, or `pip`)."""
    exe_str = ""
    try:
        exe_str = str(Path(sys.executable).resolve()).replace("\\", "/").lower()
    except OSError:
        exe_str = str(sys.executable).replace("\\", "/").lower()
    if "/uv/tools/" in exe_str and shutil.which("uv"):
        return "uv"
    if "/pipx/venvs/" in exe_str and shutil.which("pipx"):
        return "pipx"
    venv_pip = _managed_venv_pip()
    if venv_pip is not None:
        try:
            if str(Path(sys.executable).resolve()).startswith(
                str(venv_pip.parent.parent.resolve())
            ):
                return "venv"
        except OSError:
            pass
    if shutil.which("uv"):
        return "uv"
    if shutil.which("pipx"):
        return "pipx"
    if venv_pip is not None:
        return "venv"
    return "pip"


def build_local_upgrade_command(method: str) -> list[str]:
    """Return the exact CLI command to upgrade llmctl locally for *method*."""
    if method == "uv":
        return ["uv", "tool", "install", "--upgrade", PACKAGE_NAME]
    if method == "pipx":
        return ["pipx", "upgrade", PACKAGE_NAME]
    if method == "venv":
        pip_bin = _managed_venv_pip()
        if pip_bin is not None:
            return [str(pip_bin), "install", "--upgrade", PACKAGE_NAME]
    return [sys.executable, "-m", "pip", "install", "--upgrade", PACKAGE_NAME]


def _probe_installed_version(timeout: float = 5.0) -> str:
    binary = shutil.which("llmctl")
    if not binary:
        return __version__
    try:
        proc = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        m = re.search(r"(\d+\.\d+\.\d+)", out)
        return m.group(1) if m else __version__
    except (OSError, subprocess.SubprocessError):
        return __version__


def schedule_detached_restart(*, delay_seconds: float = 1.0) -> bool:
    """Spawn a detached `llmctl restart` after *delay_seconds* so HTTP/daemon callers survive."""
    binary = shutil.which("llmctl")
    if not binary:
        return False
    wait_s = max(0.0, float(delay_seconds))
    helper = (
        "import subprocess, sys, time; "
        "time.sleep(float(sys.argv[1])); "
        "subprocess.run([sys.argv[2], 'restart'], check=False)"
    )
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        ) | getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            [sys.executable, "-c", helper, f"{wait_s:.2f}", binary], **popen_kwargs
        )
        # Reap the short-lived helper in a daemon thread so it never lingers as a <defunct> zombie.
        if hasattr(proc, "wait"):
            threading.Thread(target=proc.wait, daemon=True).start()
        return True
    except OSError:
        return False


def update_local_llmctl(
    *,
    restart: bool = False,
    detached_restart: bool = False,
    timeout: float = 180.0,
) -> UpdateActionResult:
    """Upgrade the local llmctl installation using its detected package manager."""
    prev = __version__
    method = detect_install_method()
    cmd = build_local_upgrade_command(method)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return UpdateActionResult(
            ok=False,
            method=method,
            previous_version=prev,
            new_version=prev,
            error=str(exc),
        )

    combined = "\n".join(p for p in (proc.stdout.strip(), proc.stderr.strip()) if p).strip()
    if proc.returncode != 0:
        return UpdateActionResult(
            ok=False,
            method=method,
            previous_version=prev,
            new_version=prev,
            output=combined[-1200:],
            error=f"El comando de actualización falló (código {proc.returncode}).",
        )

    new_ver = _probe_installed_version()
    restarted = False
    if restart:
        if detached_restart:
            restarted = schedule_detached_restart(delay_seconds=1.2)
        else:
            binary = shutil.which("llmctl")
            if binary:
                try:
                    rproc = subprocess.run(
                        [binary, "restart"],
                        capture_output=True,
                        text=True,
                        timeout=30.0,
                        check=False,
                    )
                    restarted = rproc.returncode == 0
                except (OSError, subprocess.SubprocessError):
                    restarted = False

    return UpdateActionResult(
        ok=True,
        method=method,
        previous_version=prev,
        new_version=new_ver,
        restarted=restarted,
        output=combined[-1200:],
    )


def validate_ssh_target(ssh_target: str) -> str:
    """Validate an SSH destination string (`user@host` or `host`) against flag/shell injection."""
    clean = ssh_target.strip()
    if not clean or clean.startswith("-") or not _SSH_TARGET_RE.match(clean):
        raise ValueError(
            "Destino SSH inválido. Usa el formato 'usuario@host' sin espacios ni caracteres "
            "especiales."
        )
    return clean


def build_remote_upgrade_shell(*, restart: bool = True) -> str:
    """Return a safe POSIX command that upgrades llmctl on a remote Linux/macOS node."""
    core = (
        'export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; '
        "if command -v uv >/dev/null 2>&1; then "
        f"uv tool install --upgrade {PACKAGE_NAME}; "
        "elif command -v pipx >/dev/null 2>&1; then "
        f"pipx upgrade {PACKAGE_NAME} || pipx install {PACKAGE_NAME}; "
        'elif [ -x "$HOME/.local/share/llmctl/venv/bin/pip" ]; then '
        f'"$HOME/.local/share/llmctl/venv/bin/pip" install --upgrade {PACKAGE_NAME}; '
        "else "
        f"curl -fsSL {INSTALL_SH_URL} | bash; "
        "fi"
    )
    if restart:
        core += " && (llmctl restart >/dev/null 2>&1 || true)"
    core += " && llmctl --version"
    return core


def propagate_update_to_node(
    node: InferenceNode,
    *,
    restart: bool = True,
    timeout: float = 180.0,
    ssh_bin: str | None = None,
) -> NodeUpdateResult:
    """Upgrade llmctl on a registered hybrid node over SSH."""
    if not node.ssh_target.strip():
        return NodeUpdateResult(
            node_id=node.id,
            node_name=node.name,
            slug=node.slug,
            status="no_ssh",
            ok=False,
            detail="Sin SSH configurado (edita el nodo para añadir usuario@host).",
        )
    try:
        target = validate_ssh_target(node.ssh_target)
    except ValueError as exc:
        return NodeUpdateResult(
            node_id=node.id,
            node_name=node.name,
            slug=node.slug,
            status="error",
            ok=False,
            detail=str(exc),
        )

    binary = ssh_bin or shutil.which("ssh") or "ssh"
    port = max(1, min(65535, int(node.ssh_port or 22)))
    remote_cmd = build_remote_upgrade_shell(restart=restart)
    cmd = [
        binary,
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        "-p",
        str(port),
        target,
        remote_cmd,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return NodeUpdateResult(
            node_id=node.id,
            node_name=node.name,
            slug=node.slug,
            status="offline",
            ok=False,
            detail="Tiempo agotado al conectar por SSH (nodo apagado o inaccesible).",
        )
    except OSError as exc:
        return NodeUpdateResult(
            node_id=node.id,
            node_name=node.name,
            slug=node.slug,
            status="error",
            ok=False,
            detail=str(exc),
        )

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode == 0:
        last_line = out.splitlines()[-1].strip() if out else "Actualizado"
        return NodeUpdateResult(
            node_id=node.id,
            node_name=node.name,
            slug=node.slug,
            status="updated",
            ok=True,
            detail=last_line,
        )

    low_err = err.lower()
    if any(
        tok in low_err
        for tok in (
            "connection refused",
            "timed out",
            "no route to host",
            "could not resolve",
            "network is unreachable",
        )
    ):
        return NodeUpdateResult(
            node_id=node.id,
            node_name=node.name,
            slug=node.slug,
            status="offline",
            ok=False,
            detail=err.splitlines()[-1] if err else "Nodo inalcanzable por SSH.",
        )
    detail = (err or out or f"SSH exit {proc.returncode}").splitlines()[-1][:240]
    return NodeUpdateResult(
        node_id=node.id,
        node_name=node.name,
        slug=node.slug,
        status="error",
        ok=False,
        detail=detail,
    )


def queue_node_update_via_sync(
    config: AppConfig,
    node: InferenceNode,
    *,
    target_version: str = "",
) -> NodeUpdateResult:
    """Queue an automatic update on an auto-registered child node for its next sync heartbeat."""
    from llmctl.nodes import save_node

    eff_ver = target_version.strip().lstrip("vV") or __version__
    node.pending_update_version = eff_ver
    save_node(config, node)
    return NodeUpdateResult(
        node_id=node.id,
        node_name=node.name,
        slug=node.slug,
        status="queued",
        ok=True,
        detail=(
            f"Actualización a v{eff_ver} programada vía auto-sync "
            "(el nodo se actualizará automáticamente en su próximo latido ≤30s)."
        ),
    )


def _collect_update_node_pairs(
    config: AppConfig,
    *,
    all_users: bool = False,
) -> list[tuple[AppConfig, InferenceNode]]:
    configs: list[AppConfig] = [config]
    if all_users:
        try:
            from llmctl.users import config_for_user, list_users

            configs.extend(
                config_for_user(config, u.id) for u in list_users(config) if u.id != "default"
            )
        except Exception:
            pass
    seen: set[str] = set()
    out: list[tuple[AppConfig, InferenceNode]] = []
    for cfg in configs:
        for nd in load_nodes(cfg):
            if not nd.enabled:
                continue
            dedup_key = (
                f"ssh:{nd.ssh_target.strip().lower()}:{nd.ssh_port}"
                if nd.ssh_target.strip()
                else f"id:{nd.id}"
            )
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            out.append((cfg, nd))
    return out


def collect_update_nodes(
    config: AppConfig,
    *,
    all_users: bool = False,
) -> list[InferenceNode]:
    """Return enabled hybrid nodes for this config (optionally aggregated across all users)."""
    return [nd for _cfg, nd in _collect_update_node_pairs(config, all_users=all_users)]


def propagate_update_to_nodes(
    config: AppConfig,
    *,
    node_ref: str | None = None,
    restart: bool = True,
    timeout: float = 180.0,
    all_users: bool = False,
    target_version: str = "",
) -> list[NodeUpdateResult]:
    """Propagate an llmctl update via SSH or auto-sync heartbeat queue for linked child nodes."""

    def _dispatch(owner_cfg: AppConfig, nd: InferenceNode) -> NodeUpdateResult:
        if nd.ssh_target.strip():
            return propagate_update_to_node(nd, restart=restart, timeout=timeout)
        if nd.auto_registered or bool(nd.last_seen_at.strip()):
            return queue_node_update_via_sync(owner_cfg, nd, target_version=target_version)
        return propagate_update_to_node(nd, restart=restart, timeout=timeout)

    if node_ref:
        owner_cfg = config
        node = find_node(config, node_ref)
        if node is None and all_users:
            try:
                from llmctl.users import config_for_user, list_users

                for u in list_users(config):
                    if u.id == "default":
                        continue
                    ucfg = config_for_user(config, u.id)
                    node = find_node(ucfg, node_ref)
                    if node is not None:
                        owner_cfg = ucfg
                        break
            except Exception:
                node = None
        if node is None:
            raise KeyError(f"Nodo '{node_ref}' no encontrado.")
        return [_dispatch(owner_cfg, node)]
    pairs = _collect_update_node_pairs(config, all_users=all_users)
    return [_dispatch(owner_cfg, nd) for owner_cfg, nd in pairs]


def uninstall_local_llmctl(
    config: AppConfig,
    *,
    purge_data: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Stop services, uninstall llmctl package/venv/symlinks, and optionally purge user data."""
    removed_paths: list[str] = []
    preserved_paths: list[str] = []
    actions: list[str] = []
    errors: list[str] = []

    # 1. Stop and remove service units (systemd / launchd / background process)
    if not dry_run:
        try:
            from llmctl.service import select_backend

            backend = select_backend(config)
            backend.stop()
            if hasattr(backend, "uninstall"):
                backend.uninstall()
            actions.append("service_stopped_and_uninstalled")
        except Exception as exc:
            errors.append(f"service: {exc}")

    # 2. Uninstall package via uv / pipx / pip BEFORE deleting the managed venv
    # so `sys.executable -m pip uninstall` remains runnable if executing from that venv.
    method = detect_install_method()
    uninstall_cmds: list[list[str]] = []
    if shutil.which("uv"):
        uninstall_cmds.append(["uv", "tool", "uninstall", PACKAGE_NAME])
    if shutil.which("pipx"):
        uninstall_cmds.append(["pipx", "uninstall", PACKAGE_NAME])
    if method in {"pip", "venv"} or not uninstall_cmds:
        uninstall_cmds.append([sys.executable, "-m", "pip", "uninstall", "-y", PACKAGE_NAME])
    for cmd in uninstall_cmds:
        actions.append(" ".join(cmd))
        if dry_run:
            continue
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=60.0, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"{cmd[0]}: {exc}")

    # 3. Remove managed venv + ~/.local/bin symlinks pointing to it
    venv_dir = Path.home() / ".local" / "share" / "llmctl" / "venv"
    local_bin = Path.home() / ".local" / "bin"
    for bin_name in ("llmctl", "llmctl-hf", "llmctl-rm"):
        link = local_bin / bin_name
        if link.is_symlink():
            try:
                target = str(link.resolve())
                if str(venv_dir) in target:
                    if not dry_run:
                        link.unlink(missing_ok=True)
                    removed_paths.append(str(link))
            except OSError:
                pass
    if venv_dir.exists():
        if not dry_run:
            shutil.rmtree(venv_dir, ignore_errors=True)
        removed_paths.append(str(venv_dir))

    # 4. Data/config directories
    data_dirs = [
        config.config_file.parent,
        config.state_dir,
        config.log_dir,
    ]
    seen_dirs: set[Path] = set()
    for d in data_dirs:
        resolved = d.resolve()
        if resolved in seen_dirs or not d.exists():
            continue
        seen_dirs.add(resolved)
        if purge_data:
            if not dry_run:
                shutil.rmtree(d, ignore_errors=True)
            removed_paths.append(str(d))
        else:
            preserved_paths.append(str(d))

    return {
        "ok": True,
        "method": method,
        "purge_data": purge_data,
        "dry_run": dry_run,
        "actions": actions,
        "removed_paths": removed_paths,
        "preserved_paths": preserved_paths,
        "errors": errors,
    }
