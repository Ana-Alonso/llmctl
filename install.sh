#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${LLMCTL_REPO_URL:-https://github.com/Ana-Alonso/llmctl.git}"
SCRIPT_PATH="${BASH_SOURCE[0]:-}"
REPO_DIR=""
if [[ -n "$SCRIPT_PATH" && -f "$SCRIPT_PATH" ]]; then
  CANDIDATE_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
  if [[ -f "$CANDIDATE_DIR/pyproject.toml" ]]; then
    REPO_DIR="$CANDIDATE_DIR"
  fi
fi

MODE="install"
case "${1:-}" in
  --link|--editable|-e) MODE="editable" ;;
  --uninstall)          MODE="uninstall" ;;
  -h|--help)
    cat << 'HELP'
Uso:
  Instalación remota en 1 comando (sin clonar el repo):
    curl -fsSL https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.sh | bash

  Desde un repositorio local:
    ./install.sh              Instala llmctl con uv tool, pipx o pip --user
    ./install.sh --link       Instalación editable apuntando al repo local
    ./install.sh --uninstall  Desinstala llmctl (conserva models.ini, config.toml y caché)
HELP
    exit 0
    ;;
esac

if [[ "$MODE" == "uninstall" ]]; then
  echo "Desinstalando llmctl..."
  if command -v uv >/dev/null 2>&1; then
    uv tool uninstall llmctl-cli 2>/dev/null || true
    uv tool uninstall llmctl 2>/dev/null || true
  fi
  if command -v pipx >/dev/null 2>&1; then
    pipx uninstall llmctl-cli 2>/dev/null || true
    pipx uninstall llmctl 2>/dev/null || true
  fi
  python3 -m pip uninstall -y llmctl-cli llmctl 2>/dev/null || true
  echo "llmctl desinstalado (models.ini, config.toml y caché intactos)."
  exit 0
fi

if [[ -n "$REPO_DIR" ]]; then
  TARGET="$REPO_DIR"
else
  TARGET="${LLMCTL_PACKAGE:-llmctl-cli}"
  if [[ "$MODE" == "editable" ]]; then
    echo "Error: --link requiere ejecutar install.sh desde un repositorio clonado." >&2
    exit 1
  fi
fi

echo "Instalando llmctl desde ${TARGET}..."

if command -v uv >/dev/null 2>&1; then
  if [[ "$MODE" == "editable" ]]; then
    uv tool install --force --editable "$TARGET"
  else
    uv tool install --force "$TARGET"
  fi
elif command -v pipx >/dev/null 2>&1; then
  if [[ "$MODE" == "editable" ]]; then
    pipx install --force --editable "$TARGET"
  else
    pipx install --force "$TARGET"
  fi
elif command -v python3 >/dev/null 2>&1; then
  if [[ "$MODE" == "editable" ]]; then
    python3 -m pip install --user --no-build-isolation --editable "$TARGET"
  else
    python3 -m pip install --user --upgrade "$TARGET"
  fi
else
  echo "Error: se requiere 'uv', 'pipx' o 'python3' (>= 3.11) instalado." >&2
  exit 1
fi

echo ""
echo "Instalación completada (modo: $MODE)."
if command -v llmctl >/dev/null 2>&1; then
  llmctl --version
  llmctl doctor || true
  echo ""
  echo "Activa el autocompletado de tu shell con:"
  echo "  Bash:       eval \"\$(llmctl completion bash)\""
  echo "  Zsh:        llmctl completion zsh > ~/.zsh/completions/_llmctl"
  echo "  Fish:       llmctl completion fish > ~/.config/fish/completions/llmctl.fish"
else
  echo "Añade ~/.local/bin a tu PATH y ejecuta: llmctl doctor"
fi
