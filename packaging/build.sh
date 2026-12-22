#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG_DIR="$REPO_DIR/packaging"
OUT_DIR="$PKG_DIR/dist"
NAME="llmctl"

VERSION="$(python3 - "$REPO_DIR/pyproject.toml" << 'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as fh:
    print(tomllib.load(fh)["project"]["version"])
PY
)"

mkdir -p "$OUT_DIR"

write_launcher() {
  local dst="$1" entry="$2"
  cat > "$dst" << EOF
#!/usr/bin/env python3
import sys
from llmctl.cli import ${entry}

if __name__ == "__main__":
    sys.exit(${entry}())
EOF
  chmod 0755 "$dst"
}

generate_completions_into() {
  local target_dir="$1"
  mkdir -p "$target_dir"
  PYTHONPATH="$REPO_DIR/src" python3 -m llmctl completion bash > "$target_dir/llmctl.bash"
  PYTHONPATH="$REPO_DIR/src" python3 -m llmctl completion zsh > "$target_dir/_llmctl"
  PYTHONPATH="$REPO_DIR/src" python3 -m llmctl completion fish > "$target_dir/llmctl.fish"
}

build_deb() {
  if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "[ERROR] dpkg-deb no está instalado; no se puede construir el paquete .deb." >&2
    return 1
  fi

  local stage="$OUT_DIR/deb-stage"
  local comp_tmp="$OUT_DIR/completions-tmp"
  rm -rf "$stage" "$comp_tmp"
  generate_completions_into "$comp_tmp"

  mkdir -p "$stage/DEBIAN" \
           "$stage/usr/bin" \
           "$stage/usr/lib/python3/dist-packages" \
           "$stage/usr/share/zsh/vendor-completions" \
           "$stage/usr/share/bash-completion/completions" \
           "$stage/usr/share/fish/vendor_completions.d" \
           "$stage/usr/share/doc/llmctl"

  sed "s/@VERSION@/${VERSION}/g" "$PKG_DIR/deb/DEBIAN/control" > "$stage/DEBIAN/control"
  cp -r "$REPO_DIR/src/llmctl" "$stage/usr/lib/python3/dist-packages/llmctl"
  find "$stage/usr/lib/python3/dist-packages/llmctl" -name "__pycache__" -type d -exec rm -rf {} +
  local dist_info="$stage/usr/lib/python3/dist-packages/llmctl_cli-${VERSION}.dist-info"
  mkdir -p "$dist_info"
  cat > "$dist_info/METADATA" <<EOF
Metadata-Version: 2.1
Name: llmctl-cli
Version: ${VERSION}
Summary: Cross-platform CLI for llama-server router and GGUF models
License: MIT
Requires-Python: >=3.11
EOF

  write_launcher "$stage/usr/bin/llmctl" "main"
  write_launcher "$stage/usr/bin/llmctl-hf" "main_add_compat"
  write_launcher "$stage/usr/bin/llmctl-rm" "main_rm_compat"

  cp "$comp_tmp/_llmctl" "$stage/usr/share/zsh/vendor-completions/_llmctl"
  cp "$comp_tmp/llmctl.bash" "$stage/usr/share/bash-completion/completions/llmctl"
  cp "$comp_tmp/llmctl.fish" "$stage/usr/share/fish/vendor_completions.d/llmctl.fish"
  [ -f "$REPO_DIR/README.md" ] && cp "$REPO_DIR/README.md" "$stage/usr/share/doc/llmctl/README.md" || true

  dpkg-deb --build "$stage" "$OUT_DIR/${NAME}_${VERSION}_all.deb"
  rm -rf "$stage" "$comp_tmp"
  echo "[OK] Generado $OUT_DIR/${NAME}_${VERSION}_all.deb"
}

build_rpm() {
  if ! command -v rpmbuild >/dev/null 2>&1; then
    echo "[ERROR] rpmbuild no está instalado (instálalo con: sudo dnf install rpm-build); no se puede construir el paquete .rpm." >&2
    return 1
  fi

  local topdir="$OUT_DIR/rpmbuild"
  rm -rf "$topdir"
  mkdir -p "$topdir"/{BUILD,RPMS,SOURCES,SPECS,SRPMS,TMP}

  local src_tar="$topdir/SOURCES/${NAME}-${VERSION}.tar.gz"
  tar --exclude="packaging/dist" \
      --exclude=".git" \
      --exclude=".venv" \
      --exclude="__pycache__" \
      --exclude=".pytest_cache" \
      --exclude=".ruff_cache" \
      --exclude=".coverage" \
      --exclude="htmlcov" \
      --exclude="build" \
      --exclude="*.pyc" \
      --exclude="*.pyo" \
      --exclude="dist" \
      -czf "$src_tar" \
      -C "$(dirname "$REPO_DIR")" \
      --transform "s|^$(basename "$REPO_DIR")|${NAME}-${VERSION}|" \
      "$(basename "$REPO_DIR")"

  sed "s/@VERSION@/${VERSION}/g" "$PKG_DIR/rpm/llmctl.spec" > "$topdir/SPECS/llmctl.spec"
  rpmbuild --define "_topdir $topdir" --define "_tmppath $topdir/TMP" -ba "$topdir/SPECS/llmctl.spec"
  find "$topdir/RPMS" -name "*.rpm" -exec cp {} "$OUT_DIR/" \;
  echo "[OK] RPMs copiados a $OUT_DIR/"
}

case "${1:-all}" in
  deb) build_deb ;;
  rpm) build_rpm ;;
  all) build_deb; build_rpm ;;
  *)
    echo "Uso: $0 [all|deb|rpm]"
    exit 1
    ;;
esac
