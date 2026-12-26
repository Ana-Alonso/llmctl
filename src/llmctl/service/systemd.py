"""Linux systemd --user service backend."""

from __future__ import annotations

import contextlib
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from llmctl.config import AppConfig, ensure_available_server_ports, find_free_port
from llmctl.presets import ensure_ini
from llmctl.service.base import (
    ServiceActionResult,
    ServiceBackend,
    ServiceStatus,
    build_server_argv,
    build_web_proxy_argv,
    is_in_container,
    probe_api_status,
)

UNIT_NAME = "llama-server.service"
WEB_UNIT_NAME = "llmctl-web.service"


def _systemd_quote(arg: str) -> str:
    if not arg or any(ch.isspace() or ch in {'"', "'", "\\", "$", "%"} for ch in arg):
        escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
        return f'"{escaped}"'
    return arg


def _systemd_web_path(home: Path | None = None) -> str:
    """Build a deterministic PATH for llmctl-web.service including ~/.local/bin for uvx/npx MCPs."""
    user_home = home if home is not None else Path.home()
    candidates = [
        str(user_home / ".local" / "bin"),
        str(user_home / ".cargo" / "bin"),
        "/usr/local/sbin",
        "/usr/local/bin",
        "/usr/sbin",
        "/usr/bin",
        "/sbin",
        "/bin",
    ]
    for tool in ("uvx", "uv", "npx", "node"):
        found = shutil.which(tool)
        if found:
            parent = str(Path(found).parent)
            if parent and parent not in candidates:
                candidates.insert(2, parent)
    deduped: list[str] = []
    for entry in candidates:
        if entry and entry not in deduped:
            deduped.append(entry)
    return ":".join(deduped)


def _server_lib_dir(binary: Path) -> Path | None:
    """Return the directory containing sibling `.so` libraries for *binary*, if any."""
    candidates: list[Path] = []
    try:
        resolved = binary.resolve().parent
        candidates.append(resolved)
    except OSError:
        pass
    parent = binary.parent
    if parent not in candidates:
        candidates.append(parent)
    for folder in candidates:
        try:
            if folder.is_dir() and any(folder.glob("*.so*")):
                return folder
        except OSError:
            continue
    return None


def _diagnose_systemd_failure(unit: str, log_tail: str, port: int, api_root: str) -> str:
    """Turn raw systemd/journalctl output into an actionable Spanish diagnosis."""
    low = log_tail.lower()
    hint = ""
    if any(
        tok in low
        for tok in (
            "address already in use",
            "failed to bind",
            "couldn't bind",
            "could not bind",
            "bind http server socket",
        )
    ):
        suggested_port = 8090
        with contextlib.suppress(OSError):
            suggested_port = find_free_port("*", port + 1)
        hint = (
            f"El puerto {port} ya está ocupado por otro servicio. "
            f"Cámbialo en un comando con: llmctl config --port {suggested_port} && llmctl restart"
        )
    elif "cannot open shared object file" in low or "libllama" in low or "libggml" in low:
        hint = (
            "Faltan librerías compartidas junto a llama-server. "
            "Ejecuta 'llmctl server install --force' o 'llmctl service install && llmctl on'."
        )
    elif (
        "illegal instruction" in low
        or "sigill" in low
        or "status=4/ill" in low
        or "signal=ill" in low
    ):
        hint = (
            "Tu CPU no soporta una instrucción de este binario precompilado (ej. AVX2/F16C). "
            "Necesitas un binario compilado sin AVX2 o ejecutar el modelo en un nodo con GPU."
        )
    elif "models.ini" in low or "preset" in low or "invalid argument" in low:
        hint = "Revisa tu configuración de presets con 'llmctl validate'."
    else:
        hint = (
            f"Revisa el detalle completo con 'llmctl logs' (o 'journalctl --user -u {unit} -n 30')."
        )

    excerpt = ""
    if log_tail.strip():
        raw_lines = [ln.strip() for ln in log_tail.strip().splitlines() if ln.strip()]
        err_lines = [
            ln
            for ln in raw_lines
            if any(
                k in ln.lower()
                for k in (
                    "couldn't bind",
                    "could not bind",
                    "address already in use",
                    "failed to bind",
                    "cannot open shared object",
                    "illegal instruction",
                    "exiting due to",
                    " e srv ",
                )
            )
        ]
        chosen = err_lines[-3:] if err_lines else raw_lines[-4:]
        excerpt = "\n  Log: " + " | ".join(chosen)
    return f"{unit} no respondió en {api_root}.{excerpt}\n  Sugerencia: {hint}"


def is_systemd_user_available() -> bool:
    """Return True when systemd --user is present and responsive on the host."""
    if is_in_container() or not shutil.which("systemctl"):
        return False
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "list-units", "--no-pager"],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class SystemdBackend(ServiceBackend):
    """Manage llama-server as a systemd --user unit on Linux."""

    name = "systemd"

    def __init__(self, config: AppConfig, *, unit_dir: Path | None = None) -> None:
        super().__init__(config)
        self.unit_dir = (
            unit_dir if unit_dir is not None else Path.home() / ".config" / "systemd" / "user"
        )

    @property
    def unit_path(self) -> Path:
        return self.unit_dir / UNIT_NAME

    @property
    def web_unit_path(self) -> Path:
        return self.unit_dir / WEB_UNIT_NAME

    def _existing_exec_argv(self) -> list[str] | None:
        if not self.unit_path.is_file():
            return None
        try:
            text = self.unit_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("ExecStart="):
                raw = stripped[len("ExecStart=") :].strip().replace("%%", "%")
                try:
                    parts = shlex.split(raw)
                except ValueError:
                    return None
                if parts and Path(parts[0]).is_file():
                    return parts
        return None

    @staticmethod
    def _replace_host_and_port_in_argv(argv: list[str], *, host: str, port: int) -> list[str]:
        out: list[str] = []
        i = 0
        replaced_port = False
        replaced_host = False
        while i < len(argv):
            tok = argv[i]
            if tok == "--port" and i + 1 < len(argv):
                out.extend(["--port", str(port)])
                replaced_port = True
                i += 2
                continue
            if tok.startswith("--port="):
                out.extend(["--port", str(port)])
                replaced_port = True
                i += 1
                continue
            if tok == "--host" and i + 1 < len(argv):
                out.extend(["--host", host])
                replaced_host = True
                i += 2
                continue
            if tok.startswith("--host="):
                out.extend(["--host", host])
                replaced_host = True
                i += 1
                continue
            out.append(tok)
            i += 1
        if not replaced_host:
            out.extend(["--host", host])
        if not replaced_port:
            out.extend(["--port", str(port)])
        return out

    @staticmethod
    def _set_managed_flag(argv: list[str], flag: str, value: str | None) -> list[str]:
        """Set (or remove when *value* is None) a single-valued flag in an existing argv."""
        out: list[str] = []
        i = 0
        while i < len(argv):
            tok = argv[i]
            if tok == flag and i + 1 < len(argv):
                i += 2
                continue
            if tok.startswith(flag + "="):
                i += 1
                continue
            out.append(tok)
            i += 1
        if value is not None:
            out.extend([flag, value])
        return out

    def render_unit(self) -> str:
        target_port = self.config.web_upstream_port if self.config.web_proxy else self.config.port
        existing = self._existing_exec_argv()
        if (
            existing
            and self.config.web_proxy
            and (
                self.config.server_binary is None or Path(existing[0]) == self.config.server_binary
            )
        ):
            argv = self._replace_host_and_port_in_argv(existing, host="127.0.0.1", port=target_port)
            # Keep user-added flags but re-apply config-managed ones so edits are not ignored.
            argv = self._set_managed_flag(argv, "--models-max", str(self.config.models_max))
            argv = self._set_managed_flag(argv, "--api-key", self.config.api_key or None)
        elif self.config.web_proxy:
            argv = build_server_argv(
                self.config, host_override="127.0.0.1", port_override=target_port
            )
        else:
            argv = build_server_argv(self.config, port_override=target_port)
        exec_start = " ".join(_systemd_quote(part) for part in argv)
        env_line = ""
        lib_dir = _server_lib_dir(Path(argv[0]))
        if lib_dir is not None:
            env_line = f'Environment="LD_LIBRARY_PATH={lib_dir}"\n'
        return (
            "[Unit]\n"
            "Description=llama.cpp Local Router Server (managed by llmctl)\n"
            "After=network.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"{env_line}"
            f"ExecStart={exec_start}\n"
            "Restart=on-failure\n"
            "RestartSec=5\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def render_web_unit(self) -> str:
        argv = build_web_proxy_argv(self.config)
        exec_start = " ".join(_systemd_quote(part) for part in argv)
        web_path = _systemd_web_path().replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
        return (
            "[Unit]\n"
            "Description=llmctl Web UI & Deep Research Proxy (managed by llmctl)\n"
            "After=network.target llama-server.service\n"
            "Requires=llama-server.service\n\n"
            "[Service]\n"
            "Type=simple\n"
            f'Environment="PATH={web_path}"\n'
            f"ExecStart={exec_start}\n"
            "Restart=on-failure\n"
            "RestartSec=3\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def _run_systemctl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["systemctl", "--user", *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def install(self) -> ServiceActionResult:
        ensure_ini(self.config.models_ini)
        try:
            content = self.render_unit()
        except FileNotFoundError as exc:
            return ServiceActionResult(ok=False, message=str(exc), backend=self.name)

        self.unit_dir.mkdir(parents=True, exist_ok=True)
        self.unit_path.write_text(content, encoding="utf-8")
        if self.config.web_proxy:
            self.web_unit_path.write_text(self.render_web_unit(), encoding="utf-8")
        elif self.web_unit_path.exists():
            self._run_systemctl("disable", "--now", "llmctl-web")
            self.web_unit_path.unlink(missing_ok=True)

        proc = self._run_systemctl("daemon-reload")
        if proc.returncode != 0:
            err = proc.stderr.strip()
            return ServiceActionResult(
                ok=False,
                message=f"Unit escrita en {self.unit_path}, pero falló daemon-reload: {err}",
                backend=self.name,
            )
        if self.config.web_proxy:
            self._run_systemctl("enable", "llama-server", "llmctl-web")
            return ServiceActionResult(
                ok=True,
                message=(
                    f"Servicios systemd instalados y habilitados: {self.unit_path} "
                    f"(:{self.config.web_upstream_port}) + {self.web_unit_path} "
                    f"(Web UI + proxy en :{self.config.port})."
                ),
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=f"Servicio systemd instalado en {self.unit_path}.",
            backend=self.name,
        )

    def uninstall(self) -> ServiceActionResult:
        self._run_systemctl("disable", "--now", "llmctl-web")
        self._run_systemctl("disable", "--now", "llama-server")
        removed = False
        if self.web_unit_path.exists():
            self.web_unit_path.unlink()
            removed = True
        if self.unit_path.exists():
            self.unit_path.unlink()
            removed = True
        if removed:
            self._run_systemctl("daemon-reload")
            return ServiceActionResult(
                ok=True,
                message=f"Servicio systemd eliminado ({self.unit_path}).",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message="No había unit systemd instalada en el usuario.",
            backend=self.name,
        )

    def _ensure_units_synced(self) -> tuple[ServiceActionResult | None, bool]:
        """Install or refresh unit files when missing or out of sync with current config."""
        needs_install = not self.unit_path.exists() or (
            self.config.web_proxy and not self.web_unit_path.exists()
        )
        if not needs_install:
            try:
                cur_unit = self.unit_path.read_text(encoding="utf-8", errors="replace")
                desired_unit = self.render_unit()
                if cur_unit != desired_unit:
                    needs_install = True
                elif self.config.web_proxy:
                    cur_web = self.web_unit_path.read_text(encoding="utf-8", errors="replace")
                    if cur_web != self.render_web_unit():
                        needs_install = True
            except (OSError, FileNotFoundError):
                needs_install = True
        if needs_install:
            res = self.install()
            if not res.ok:
                return res, False
            return None, True
        return None, False

    def _read_journal_tail(self, unit: str, *, lines: int = 20) -> str:
        if not shutil.which("journalctl"):
            return ""
        base_cmd = [
            "journalctl",
            "--user",
            "-u",
            unit,
            "-n",
            str(lines),
            "--no-pager",
            "--output=cat",
        ]
        # Bound scan to the last 5 minutes first so low-power CPUs don't time out on huge journals
        for extra in (["--since", "5 minutes ago"], []):
            try:
                proc = subprocess.run(
                    [*base_cmd, *extra],
                    capture_output=True,
                    text=True,
                    timeout=6.0,
                    check=False,
                )
                out = (proc.stdout or "").strip()
                if out:
                    return out
            except (OSError, subprocess.SubprocessError):
                continue
        return ""

    def _ensure_ports_available(self) -> int | None:
        """Auto-reassign occupied non-llmctl ports before starting or restarting systemd units."""
        api_ok, _ = probe_api_status(self.config)
        if api_ok and self._run_systemctl("is-active", "llama-server").returncode == 0:
            return None
        old_port = self.config.port
        try:
            changed, _new_port, _new_up = ensure_available_server_ports(self.config)
        except OSError:
            return None
        return old_port if changed else None

    def _unit_crashed(self, unit: str) -> bool:
        proc = self._run_systemctl("show", "-p", "ActiveState,SubState", "--value", unit)
        if proc.returncode != 0:
            return False
        vals = [ln.strip().lower() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        if len(vals) >= 2:
            active_state, sub_state = vals[0], vals[1]
            if active_state in {"failed", "inactive"} or sub_state in {
                "failed",
                "auto-restart",
                "dead",
            }:
                return True
        return False

    def _wait_until_ready(self, *, timeout_s: float = 4.0) -> tuple[bool, str]:
        """Wait for the HTTP API to answer, failing fast with journalctl logs if systemd crashes."""
        units = ["llama-server", "llmctl-web"] if self.config.web_proxy else ["llama-server"]
        deadline = time.monotonic() + max(0.5, timeout_s)
        while True:
            for unit in units:
                if self._unit_crashed(unit):
                    tail = self._read_journal_tail(unit)
                    return False, _diagnose_systemd_failure(
                        unit, tail, self.config.port, self.config.api_root
                    )
            web_ok = (
                not self.config.web_proxy
                or self._run_systemctl("is-active", "llmctl-web").returncode == 0
            )
            if web_ok:
                api_ok, _ = probe_api_status(self.config)
                if api_ok:
                    return True, ""
            if time.monotonic() >= deadline:
                break
            time.sleep(0.2)
        for unit in units:
            if self._unit_crashed(unit):
                tail = self._read_journal_tail(unit)
                return False, _diagnose_systemd_failure(
                    unit, tail, self.config.port, self.config.api_root
                )
        web_ok = (
            not self.config.web_proxy
            or self._run_systemctl("is-active", "llmctl-web").returncode == 0
        )
        if web_ok:
            api_ok, _ = probe_api_status(self.config)
            if api_ok:
                return True, ""
        primary_unit = "llmctl-web" if self.config.web_proxy else "llama-server"
        tail = self._read_journal_tail(primary_unit)
        if not tail and primary_unit != "llama-server":
            tail = self._read_journal_tail("llama-server")
        return False, _diagnose_systemd_failure(
            primary_unit, tail, self.config.port, self.config.api_root
        )

    def start(self) -> ServiceActionResult:
        had_existing_unit = self.unit_path.exists()
        reassigned_from = self._ensure_ports_available()
        sync_err, units_changed = self._ensure_units_synced()
        if sync_err is not None:
            return sync_err
        # If llama-server is already running with an older unit (e.g. before web_proxy moved it to
        # the upstream port), restart it first so it releases the public port for llmctl-web.
        llama_verb = (
            "restart"
            if had_existing_unit
            and units_changed
            and self._run_systemctl("is-active", "llama-server").returncode == 0
            else "start"
        )
        proc = self._run_systemctl(llama_verb, "llama-server")
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo iniciar llama-server vía systemd.",
                backend=self.name,
            )
        if self.config.web_proxy:
            web_verb = "restart" if units_changed else "start"
            wproc = self._run_systemctl(web_verb, "llmctl-web")
            if wproc.returncode != 0:
                return ServiceActionResult(
                    ok=False,
                    message=wproc.stderr.strip() or "No se pudo iniciar llmctl-web vía systemd.",
                    backend=self.name,
                )
        ready, err_msg = self._wait_until_ready()
        if not ready:
            return ServiceActionResult(ok=False, message=err_msg, backend=self.name)
        port_note = (
            f" [puerto {reassigned_from} ocupado; reasignado a :{self.config.port}]"
            if reassigned_from is not None
            else ""
        )
        if self.config.web_proxy:
            return ServiceActionResult(
                ok=True,
                message=(
                    f"Web UI + proxy activo en {self.config.api_root} "
                    f"(llama-server interno en :{self.config.web_upstream_port}, "
                    f"systemd --user).{port_note}"
                ),
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=f"llama-server activo en {self.config.api_root} (systemd --user).{port_note}",
            backend=self.name,
        )

    def stop(self) -> ServiceActionResult:
        if self.config.web_proxy or self.web_unit_path.exists():
            self._run_systemctl("stop", "llmctl-web")
        proc = self._run_systemctl("stop", "llama-server")
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo detener llama-server.",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message="llama-server detenido (VRAM libre).",
            backend=self.name,
        )

    def restart(self) -> ServiceActionResult:
        if not self.unit_path.exists():
            return self.start()
        reassigned_from = self._ensure_ports_available()
        sync_err, _units_changed = self._ensure_units_synced()
        if sync_err is not None:
            return sync_err
        proc = self._run_systemctl("restart", "llama-server")
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo reiniciar llama-server.",
                backend=self.name,
            )
        if self.config.web_proxy:
            wproc = self._run_systemctl("restart", "llmctl-web")
            if wproc.returncode != 0:
                return ServiceActionResult(
                    ok=False,
                    message=wproc.stderr.strip() or "No se pudo reiniciar llmctl-web.",
                    backend=self.name,
                )
        ready, err_msg = self._wait_until_ready()
        if not ready:
            return ServiceActionResult(ok=False, message=err_msg, backend=self.name)
        port_note = (
            f" [puerto {reassigned_from} ocupado; reasignado a :{self.config.port}]"
            if reassigned_from is not None
            else ""
        )
        if self.config.web_proxy:
            return ServiceActionResult(
                ok=True,
                message=(
                    f"Web UI + proxy reiniciado en {self.config.api_root} "
                    f"(llama-server interno en :{self.config.web_upstream_port}, "
                    f"systemd --user).{port_note}"
                ),
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=(
                f"llama-server reiniciado en {self.config.api_root} (systemd --user).{port_note}"
            ),
            backend=self.name,
        )

    def restart_llama_router(self) -> ServiceActionResult:
        """Restart ONLY the llama-server unit to reload models.ini without touching llmctl-web."""
        if not self.unit_path.exists():
            return ServiceActionResult(
                ok=False,
                message="Unidad llama-server no instalada en systemd.",
                backend=self.name,
            )
        proc = self._run_systemctl("restart", "llama-server")
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo reiniciar llama-server.",
                backend=self.name,
            )
        ready, err_msg = self._wait_until_ready()
        if not ready:
            return ServiceActionResult(ok=False, message=err_msg, backend=self.name)
        return ServiceActionResult(
            ok=True,
            message="llama-server recargado con los presets actualizados de models.ini.",
            backend=self.name,
        )

    def status(self) -> ServiceStatus:
        active_proc = self._run_systemctl("is-active", "llama-server")
        is_running = active_proc.returncode == 0
        pid: int | None = None
        if is_running:
            pid_proc = self._run_systemctl("show", "-p", "MainPID", "--value", "llama-server")
            raw_pid = pid_proc.stdout.strip()
            if raw_pid.isdigit() and int(raw_pid) > 0:
                pid = int(raw_pid)

        web_running = False
        if self.config.web_proxy or self.web_unit_path.exists():
            web_running = self._run_systemctl("is-active", "llmctl-web").returncode == 0

        api_ok, models = probe_api_status(self.config)
        if is_running and self.config.web_proxy:
            web_tag = "Web UI+proxy ON" if web_running else "Web UI+proxy OFF"
            detail = f"activo (systemd --user, {web_tag})"
        elif is_running:
            detail = "activo (systemd --user)"
        else:
            detail = f"inactivo ({active_proc.stdout.strip() or 'stopped'})"
        return ServiceStatus(
            backend=self.name,
            running=is_running,
            api_reachable=api_ok,
            api_root=self.config.api_root,
            pid=pid,
            detail=detail,
            loaded_models=models,
        )

    def logs(self, *, follow: bool = True, lines: int = 50) -> int:
        if not shutil.which("journalctl"):
            return 1
        cmd = ["journalctl", "--user", "-u", "llama-server"]
        if self.config.web_proxy or self.web_unit_path.exists():
            cmd.extend(["-u", "llmctl-web"])
        cmd.extend(["-n", str(lines), "--no-pager"])
        if follow:
            cmd.append("-f")
        try:
            return subprocess.run(cmd, check=False).returncode
        except KeyboardInterrupt:
            return 0

    def info(self) -> dict[str, object]:
        base = super().info()
        base["unit_path"] = str(self.unit_path)
        base["unit_installed"] = self.unit_path.exists()
        base["web_proxy"] = self.config.web_proxy
        base["web_unit_path"] = str(self.web_unit_path)
        base["web_unit_installed"] = self.web_unit_path.exists()
        return base
