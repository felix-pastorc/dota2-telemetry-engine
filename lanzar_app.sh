#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

read_env_var() {
    local key="$1"
    local env_file="$SCRIPT_DIR/.env"
    [[ -f "$env_file" ]] || return 1
    local line
    line="$(grep -E "^[[:space:]]*${key}=" "$env_file" | tail -n 1 || true)"
    [[ -n "$line" ]] || return 1
    line="${line#*=}"
    line="${line%$'\r'}"
    line="$(printf '%s' "$line" | sed -E 's/^[[:space:]]*["'\'']?//; s/["'\'']?[[:space:]]*$//')"
    printf '%s' "$line"
}

WEB_HOST="${WEB_HOST:-$(read_env_var WEB_HOST || echo '127.0.0.1')}"
WEB_PORT="${WEB_PORT:-$(read_env_var WEB_PORT || echo '8050')}"
WEB_HOST="${WEB_HOST:-127.0.0.1}"
WEB_PORT="${WEB_PORT:-8050}"

URL="http://${WEB_HOST}:${WEB_PORT}"
STATUS_URL="${URL}/api/status"
SHUTDOWN_URL="${URL}/api/shutdown"
LOG_FILE="$SCRIPT_DIR/logs/web_server.log"
PID_FILE="$SCRIPT_DIR/logs/web_server.pid"
PY_BIN="/usr/bin/python3"

notify() {
    local urgency="$1"
    local msg="$2"
    if [[ "${IA_DOTA_NO_OPEN:-0}" != "1" ]] && command -v notify-send >/dev/null 2>&1; then
        notify-send -u "$urgency" -i ia-dota-v2 "IA DOTA v2" "$msg" || true
    fi
}

server_ready() {
    "$PY_BIN" -c '
import sys, urllib.request
try:
    with urllib.request.urlopen(sys.argv[1], timeout=1.0) as r:
        sys.exit(0 if r.status == 200 else 1)
except Exception:
    sys.exit(1)
' "$STATUS_URL" >/dev/null 2>&1
}

open_ui() {
    local mode="${1:-default}"
    if [[ "${IA_DOTA_NO_OPEN:-0}" == "1" ]]; then
        return 0
    fi
    if [[ "$mode" == "app" ]] && command -v brave-browser >/dev/null 2>&1; then
        nohup brave-browser --app="$URL" >/dev/null 2>&1 < /dev/null &
    else
        nohup xdg-open "$URL" >/dev/null 2>&1 < /dev/null &
    fi
}

stop_server() {
    "$PY_BIN" -c '
import sys, urllib.request
req = urllib.request.Request(sys.argv[1], data=b"{}", method="POST")
try:
    with urllib.request.urlopen(req, timeout=1.5):
        pass
except Exception:
    pass
' "$SHUTDOWN_URL" >/dev/null 2>&1 || true

    local i
    for ((i = 0; i < 12; i++)); do
        if ! server_ready; then
            break
        fi
        sleep 0.25
    done

    if [[ -f "$PID_FILE" ]]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
            local cmdline
            cmdline="$(ps -p "$pid" -o args= 2>/dev/null || true)"
            if [[ "$cmdline" == *"run_web.py"* ]]; then
                kill -TERM "$pid" 2>/dev/null || true
                sleep 0.5
            fi
        fi
        rm -f "$PID_FILE"
    fi

    notify normal "Servidor detenido correctamente."
    exit 0
}

MODE="default"
case "${1:-}" in
    --stop)
        stop_server
        ;;
    --app-window)
        MODE="app"
        ;;
    "")
        ;;
    *)
        echo "Uso: $0 [--app-window | --stop]" >&2
        exit 2
        ;;
esac

if server_ready; then
    open_ui "$MODE"
    exit 0
fi

mkdir -p "$SCRIPT_DIR/logs"
EXTRA_ARGS=(--no-browser --host "$WEB_HOST" --port "$WEB_PORT")
if [[ "${IA_DOTA_NO_PRELOAD:-0}" == "1" ]]; then
    EXTRA_ARGS+=(--no-preload)
fi

nohup "$SCRIPT_DIR/lanzar_v2.sh" "${EXTRA_ARGS[@]}" >> "$LOG_FILE" 2>&1 < /dev/null &
SERVER_PID=$!
printf '%s\n' "$SERVER_PID" > "$PID_FILE"

for ((i = 0; i < 48; i++)); do
    if server_ready; then
        open_ui "$MODE"
        exit 0
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        break
    fi
    sleep 0.25
done

rm -f "$PID_FILE"
notify critical "No se pudo iniciar el servidor. Revisa logs/web_server.log"
exit 1
