#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="install"

case "${1:-}" in
  --link|--editable|-e) MODE="editable" ;;
  --uninstall)          MODE="uninstall" ;;
  -h|--help)
    cat << 'HELP'
Uso: ./install.sh [--link | --uninstall]

  (sin flags)   Instala llmctl con uv tool, pipx o python3 -m pip --user
  --link        Instalación editable apuntando al repositorio local
  --uninstall   Desinstala llmctl (conserva models.ini, config.toml y caché)
HELP
    exit 0
    ;;
esac

if [[ "$MODE" == "uninstall" ]]; then
  echo "Desinstalando llmctl..."
  if command -v uv >/dev/null 2>&1; then
    uv tool uninstall llmctl 2>/dev/null || true
  fi
  if command -v pipx >/dev/null 2>&1; then
    pipx uninstall llmctl 2>/dev/null || true
  fi
  python3 -m pip uninstall -y llmctl 2>/dev/null || true
  echo "llmctl desinstalado (models.ini, config.toml y caché intactos)."
  exit 0
fi

if command -v uv >/dev/null 2>&1; then
  if [[ "$MODE" == "editable" ]]; then
    uv tool install --force --editable "$REPO_DIR"
  else
    uv tool install --force "$REPO_DIR"
  fi
elif command -v pipx >/dev/null 2>&1; then
  if [[ "$MODE" == "editable" ]]; then
    pipx install --force --editable "$REPO_DIR"
  else
    pipx install --force "$REPO_DIR"
  fi
else
  if [[ "$MODE" == "editable" ]]; then
    python3 -m pip install --user --no-build-isolation --editable "$REPO_DIR"
  else
    python3 -m pip install --user "$REPO_DIR"
  fi
fi

echo ""
echo "Instalación completada (modo: $MODE)."
if command -v llmctl >/dev/null 2>&1; then
  llmctl doctor || true
  echo ""
  echo "Activa el autocompletado de tu shell con:"
  echo "  Bash:       eval \"\$(llmctl completion bash)\""
  echo "  Zsh:        llmctl completion zsh > ~/.zsh/completions/_llmctl"
  echo "  Fish:       llmctl completion fish > ~/.config/fish/completions/llmctl.fish"
  echo "  PowerShell: llmctl completion powershell | Out-String | Invoke-Expression"
else
  echo "Añade ~/.local/bin a tu PATH y ejecuta: llmctl doctor"
fi
