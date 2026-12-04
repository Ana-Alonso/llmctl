#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
COMP_DIR="$HOME/.zsh/completions"
SYSTEMD_DIR="$HOME/.config/systemd/user"
CONF_DIR="$HOME/.config/llama.cpp"

MODE="copy"
if [[ "${1:-}" == "--link" ]]; then
  MODE="link"
elif [[ "${1:-}" == "--uninstall" ]]; then
  echo "Desinstalando llmctl..."
  rm -f "$BIN_DIR/llmctl" "$BIN_DIR/llmctl-hf" "$BIN_DIR/llmctl-rm" "$COMP_DIR/_llmctl"
  echo "Binarios y autocompletado eliminados (models.ini y caché intactos)."
  exit 0
fi

mkdir -p "$BIN_DIR" "$COMP_DIR" "$CONF_DIR"

install_file() {
  local src="$1" dst="$2"
  if [[ "$MODE" == "link" ]]; then
    ln -sf "$src" "$dst"
  else
    cp -f "$src" "$dst"
  fi
}

# 1. Binarios
for cmd in llmctl llmctl-hf llmctl-rm; do
  chmod +x "$REPO_DIR/bin/$cmd"
  install_file "$REPO_DIR/bin/$cmd" "$BIN_DIR/$cmd"
done

# 2. Autocompletado Zsh
install_file "$REPO_DIR/completions/_llmctl" "$COMP_DIR/_llmctl"

if [[ -f "$HOME/.zshrc" ]] && ! grep -q '~/.zsh/completions' "$HOME/.zshrc"; then
  cat << 'ZSH' >> "$HOME/.zshrc"

# Autocompletado personalizado (llmctl)
fpath=(~/.zsh/completions $fpath)
autoload -Uz compinit && compinit
ZSH
fi

# 3. Servicio systemd (si existe en el repo y no está ya en el sistema)
if [[ -f "$REPO_DIR/systemd/llama-server.service" ]]; then
  mkdir -p "$SYSTEMD_DIR"
  if [[ ! -f "$SYSTEMD_DIR/llama-server.service" ]]; then
    cp "$REPO_DIR/systemd/llama-server.service" "$SYSTEMD_DIR/"
    systemctl --user daemon-reload
    echo "Servicio systemd instalado. Actívalo con: systemctl --user enable --now llama-server"
  fi
fi

# 4. Crear models.ini vacío si es un PC nuevo
if [[ ! -f "$CONF_DIR/models.ini" ]]; then
  cat << 'INI' > "$CONF_DIR/models.ini"
[*]
# Configuración global del router llama-server
INI
fi

rm -f "$HOME"/.zcompdump*

# 5. Comprobación rápida de dependencias
echo ""
"$BIN_DIR/llmctl" doctor || true
echo ""
echo "Instalación completada (modo: $MODE)."
echo "Ejecuta 'exec zsh' para recargar el autocompletado y prueba con 'llmctl --help'."
