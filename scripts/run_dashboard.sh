#!/usr/bin/env bash
# Start the dashboard detached, bound to localhost only.
#
# Streamlit's default bind address is 0.0.0.0, which puts an unauthenticated
# dashboard on every interface the laptop has - including whatever public IP a
# VPN hands out. This is a local tool, so it listens on loopback only.
#
#   ./scripts/run_dashboard.sh          start (or restart)
#   ./scripts/run_dashboard.sh stop     stop
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${PORT:-8501}"
LOG="logs/dashboard.log"
mkdir -p logs

stop() {
    if [ -f .dashboard.pid ]; then
        pid=$(cat .dashboard.pid)
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
            sleep 1
        fi
        rm -f .dashboard.pid
    fi
}

case "${1:-start}" in
    stop)
        stop
        echo "dashboard stopped"
        ;;
    start|restart)
        stop
        GOLD_HOST="${GOLD_HOST:-localhost}" \
        setsid nohup ./.venv/bin/streamlit run dashboard/app.py \
            --server.headless true \
            --server.address 127.0.0.1 \
            --server.port "$PORT" \
            --browser.gatherUsageStats false \
            > "$LOG" 2>&1 < /dev/null &
        echo $! > .dashboard.pid
        sleep 5
        if curl -sf -o /dev/null "http://127.0.0.1:$PORT/_stcore/health"; then
            echo "dashboard up on http://127.0.0.1:$PORT (pid $(cat .dashboard.pid))"
        else
            echo "dashboard failed to start; last log lines:" >&2
            tail -10 "$LOG" >&2
            exit 1
        fi
        ;;
    *)
        echo "usage: $0 [start|stop|restart]" >&2
        exit 2
        ;;
esac
