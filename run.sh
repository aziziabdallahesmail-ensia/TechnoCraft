#!/usr/bin/env bash
# One-command local run: installs deps (first time), builds the UI, runs the pipeline and serves everything.
#   ./run.sh            -> http://127.0.0.1:8000
#   PORT=8010 ./run.sh  -> other port
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
PY="${PYTHON:-python3}"

if [ ! -d .venv ]; then
  echo "==> creating Python virtualenv"
  "$PY" -m venv .venv
fi
echo "==> installing Python dependencies"
.venv/bin/pip install -q -r backend/requirements.txt

if [ ! -d frontend/dist ] || [ "${REBUILD_UI:-0}" = "1" ]; then
  echo "==> building the web interface"
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi

echo "==> running the pipeline (writes outputs/y_pred_anomalies.csv) and starting the platform on :$PORT"
cd backend
exec ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
