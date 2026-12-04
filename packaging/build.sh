#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG_DIR="$REPO_DIR/packaging"
OUT_DIR="$PKG_DIR/dist"
VERSION="0.1.0"
NAME="llmctl"

mkdir -p "$OUT_DIR"

build_deb() {
  if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "[AVISO] dpkg-deb no está instalado; omitiendo construcción de .deb."
    return 0
  fi

  local stage="$OUT_DIR/deb-stage"
  rm -rf "$stage"
  mkdir -p "$stage/DEBIAN" \
           "$stage/usr/bin" \
           "$stage/usr/lib/systemd/user" \
           "$stage/usr/share/zsh/vendor-completions" \
           "$stage/usr/share/bash-completion/completions" \
           "$stage/usr/share/doc/llmctl"

  cp "$PKG_DIR/deb/DEBIAN/control" "$stage/DEBIAN/control"
  cp "$REPO_DIR/bin/llmctl" "$REPO_DIR/bin/llmctl-hf" "$REPO_DIR/bin/llmctl-rm" "$stage/usr/bin/"
  chmod 0755 "$stage/usr/bin/llmctl" "$stage/usr/bin/llmctl-hf" "$stage/usr/bin/llmctl-rm"

  [ -d "$REPO_DIR/systemd" ] && cp -r "$REPO_DIR/systemd/." "$stage/usr/lib/systemd/user/" || true
  [ -f "$REPO_DIR/completions/_llmctl" ] && cp "$REPO_DIR/completions/_llmctl" "$stage/usr/share/zsh/vendor-completions/_llmctl" || true
  [ -f "$REPO_DIR/completions/llmctl.bash" ] && cp "$REPO_DIR/completions/llmctl.bash" "$stage/usr/share/bash-completion/completions/llmctl" || true
  [ -f "$REPO_DIR/README.md" ] && cp "$REPO_DIR/README.md" "$stage/usr/share/doc/llmctl/README.md" || true

  dpkg-deb --build "$stage" "$OUT_DIR/${NAME}_${VERSION}_all.deb"
  rm -rf "$stage"
  echo "[OK] Generado $OUT_DIR/${NAME}_${VERSION}_all.deb"
}

build_rpm() {
  if ! command -v rpmbuild >/dev/null 2>&1; then
    echo "[AVISO] rpmbuild no está instalado (instálalo con: sudo dnf install rpm-build); omitiendo construcción de .rpm."
    return 0
  fi

  local topdir="$OUT_DIR/rpmbuild"
  mkdir -p "$topdir"/{BUILD,RPMS,SOURCES,SPECS,SRPMS}

  local src_tar="$topdir/SOURCES/${NAME}-${VERSION}.tar.gz"
  tar --exclude="packaging/dist" \
      --exclude=".git" \
      --exclude="__pycache__" \
      -czf "$src_tar" \
      -C "$(dirname "$REPO_DIR")" \
      --transform "s|^$(basename "$REPO_DIR")|${NAME}-${VERSION}|" \
      "$(basename "$REPO_DIR")"

  cp "$PKG_DIR/rpm/llmctl.spec" "$topdir/SPECS/llmctl.spec"
  rpmbuild --define "_topdir $topdir" -ba "$topdir/SPECS/llmctl.spec"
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
