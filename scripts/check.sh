#!/usr/bin/env bash
# Verificación completa: lint, tests y tipos del video. Corre todos los pasos aunque uno falle.
set -u

cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

PY=python
[ -x .venv/bin/python ] && PY=.venv/bin/python

fallo=0

paso() {
  local nombre="$1" salida
  shift
  if salida=$("$@" 2>&1); then
    echo "ok    $nombre"
  else
    echo "FALLA $nombre"
    printf '%s\n' "$salida" | tail -n 60
    fallo=1
  fi
}

lint() {
  if ! "$PY" -m ruff --version >/dev/null 2>&1; then
    echo "ruff no está instalado: $PY -m pip install -e \".[dev]\""
    return 1
  fi
  "$PY" -m ruff check .
}

tests() {
  "$PY" -m pytest -q
}

tipos() {
  if [ ! -d video/node_modules ]; then
    echo "Falta video/node_modules: cd video && npm ci"
    return 1
  fi
  (cd video && npm run --silent typecheck)
}

paso lint lint
paso tests tests
paso "tipos del video" tipos

exit "$fallo"
