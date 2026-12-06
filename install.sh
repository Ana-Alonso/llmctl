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

VENV_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/llmctl/venv"
LOCAL_BIN="$HOME/.local/bin"

# Ensure user tool directories are visible during this run (e.g. existing uv/pipx installs)
export PATH="$LOCAL_BIN:$HOME/.cargo/bin:$PATH"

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
    ./install.sh              Instala llmctl automáticamente (usa/instala uv, pipx o venv aislado)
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
  for bin_name in llmctl llmctl-hf llmctl-rm; do
    link_path="$LOCAL_BIN/$bin_name"
    if [[ -L "$link_path" ]]; then
      link_target="$(readlink "$link_path" 2>/dev/null || true)"
      if [[ "$link_target" == "$VENV_DIR/"* ]]; then
        rm -f "$link_path"
      fi
    fi
  done
  if [[ -d "$VENV_DIR" ]]; then
    rm -rf "$VENV_DIR"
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

bootstrap_uv() {
  if [[ "${LLMCTL_NO_AUTO_UV:-0}" == "1" ]]; then
    return 1
  fi
  echo "No se encontró 'uv' ni 'pipx'. Instalando 'uv' automáticamente en $LOCAL_BIN (sin sudo)..."
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh || return 1
  elif command -v wget >/dev/null 2>&1; then
    wget -qO- https://astral.sh/uv/install.sh | sh || return 1
  else
    return 1
  fi
  export PATH="$LOCAL_BIN:$HOME/.cargo/bin:$PATH"
  command -v uv >/dev/null 2>&1
}

install_with_uv() {
  if [[ "$MODE" == "editable" ]]; then
    uv tool install --force --editable "$TARGET"
  else
    uv tool install --force "$TARGET"
  fi
}

install_with_isolated_venv() {
  if ! command -v python3 >/dev/null 2>&1; then
    return 1
  fi
  echo "Creando entorno virtual aislado en $VENV_DIR (compatible con PEP 668)..."
  mkdir -p "$(dirname "$VENV_DIR")" "$LOCAL_BIN"
  if ! python3 -m venv "$VENV_DIR" 2>/dev/null; then
    echo "" >&2
    echo "Error: no se pudo crear un entorno virtual con 'python3 -m venv'." >&2
    echo "En Debian/Ubuntu instala el soporte de entornos virtuales o pipx y vuelve a ejecutar:" >&2
    echo "  sudo apt update && sudo apt install -y python3-venv" >&2
    echo "O instala uv directamente:" >&2
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    return 1
  fi
  if [[ "$MODE" == "editable" ]]; then
    "$VENV_DIR/bin/pip" install --upgrade --no-build-isolation --editable "$TARGET"
  else
    "$VENV_DIR/bin/pip" install --upgrade "$TARGET"
  fi
  for bin_name in llmctl llmctl-hf llmctl-rm; do
    if [[ -x "$VENV_DIR/bin/$bin_name" ]]; then
      ln -sf "$VENV_DIR/bin/$bin_name" "$LOCAL_BIN/$bin_name"
    fi
  done
}

echo "Instalando llmctl desde ${TARGET}..."

if command -v uv >/dev/null 2>&1; then
  install_with_uv
elif command -v pipx >/dev/null 2>&1; then
  if [[ "$MODE" == "editable" ]]; then
    pipx install --force --editable "$TARGET"
  else
    pipx install --force "$TARGET"
  fi
elif bootstrap_uv; then
  install_with_uv
elif install_with_isolated_venv; then
  :
else
  echo "Error: no se pudo instalar llmctl. Instala 'uv' (https://docs.astral.sh/uv/) o 'python3-venv' y vuelve a intentarlo." >&2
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
  echo "Añade $LOCAL_BIN a tu PATH (por ejemplo en ~/.bashrc o ~/.zshrc) y ejecuta: llmctl doctor"
fi
