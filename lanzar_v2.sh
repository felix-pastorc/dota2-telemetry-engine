#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV_PY="$SCRIPT_DIR/.venv/bin/python3"
SYS_PY="/usr/bin/python3"

if [[ -x "$VENV_PY" ]]; then
    exec "$VENV_PY" "$SCRIPT_DIR/run_web.py" "$@"
elif "$SYS_PY" -c "import fastapi, uvicorn" >/dev/null 2>&1; then
    exec "$SYS_PY" "$SCRIPT_DIR/run_web.py" "$@"
else
    echo "Error: No se encontró fastapi/uvicorn ni en $VENV_PY ni en $SYS_PY." >&2
    echo "Ejecuta: $SYS_PY -m venv --system-site-packages \"$SCRIPT_DIR/.venv\" && \"$SCRIPT_DIR/.venv/bin/python3\" -m pip install -r \"$SCRIPT_DIR/requirements.txt\"" >&2
    exit 1
fi
