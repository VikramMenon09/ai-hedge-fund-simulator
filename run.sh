#!/usr/bin/env bash
# One command to run AI Hedge Fund Simulator.
#   ./run.sh                 backend (8101) and, if frontend/ exists and node/npm are installed, the Vite dev server (5101)
#   ./run.sh --backend-only  backend only
#   ./run.sh --check         start nothing new: query /api/health on the running backend and exit
# Needs Python 3.12+ (nested same-quote f-strings, PEP 701; numpy 2.5 requires >=3.12). Set PYTHON=/path/to/python3.12+
# to choose the interpreter used to create backend/.venv.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
BACKEND="$ROOT/backend"
VENV="$BACKEND/.venv"
PORT=8101
FRONT_PORT=5101
MODE="${1:-}"
PY_MIN_MINOR=12

if [[ "$MODE" == "--check" ]]; then
  out="$(curl -fsS --max-time 10 "http://127.0.0.1:$PORT/api/health")" || { echo "health check FAILED: backend not reachable on 127.0.0.1:$PORT" >&2; exit 1; }
  echo "$out"
  exit 0
fi
if [[ -n "$MODE" && "$MODE" != "--backend-only" ]]; then
  echo "usage: ./run.sh [--backend-only|--check]" >&2; exit 2
fi

py_ok() {  # $1 = interpreter; true if it is Python 3.12+
  "$1" -c "import sys; sys.exit(0 if sys.version_info >= (3, $PY_MIN_MINOR) else 1)" 2>/dev/null
}

# 1. Python environment
if [[ ! -x "$VENV/bin/python" ]]; then
  PY="${PYTHON:-python3}"
  command -v "$PY" >/dev/null 2>&1 || { echo "Python not found ($PY). Install Python 3.$PY_MIN_MINOR+ or set PYTHON=/path/to/python3" >&2; exit 1; }
  py_ok "$PY" || { echo "$PY is $("$PY" -V 2>&1); this app needs Python 3.$PY_MIN_MINOR+. Set PYTHON=/path/to/python3.$PY_MIN_MINOR+" >&2; exit 1; }
  echo "creating $VENV with $("$PY" -V 2>&1) ..."
  "$PY" -m venv "$VENV"
fi
py_ok "$VENV/bin/python" || { echo "$VENV uses $("$VENV/bin/python" -V 2>&1); Python 3.$PY_MIN_MINOR+ is needed. Remove $VENV and re-run (optionally with PYTHON=...)" >&2; exit 1; }
if ! "$VENV/bin/python" -c "import fastapi, numpy, httpx, uvicorn" 2>/dev/null; then
  echo "installing Python dependencies from requirements.lock ..."
  "$VENV/bin/pip" install --quiet -r "$BACKEND/requirements.lock"
fi

# 2. Config
[[ -f "$ROOT/.env" ]] || { cp "$ROOT/.env.example" "$ROOT/.env"; echo "created .env from .env.example (no keys needed)"; }
mkdir -p "$BACKEND/data"

# 3. Validate config + initialise the database (migrations), without starting the server
(cd "$BACKEND" && "$VENV/bin/python" - <<'PY'
from app import config, db
config.load_env()
conn = db.connect()
print("database ok, schema_version =", db.migrate(conn))
db.seed_universe(conn)
print("keys:", {k: ("set" if v else "not set (feature off)") for k, v in config.key_status().items()})
print("sec user agent:", db.get_settings(conn)["sec_user_agent"])
PY
) || { echo "config validation failed" >&2; exit 1; }

if lsof -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo "port $PORT is already in use; stop the other process first" >&2; exit 1
fi

# Frontend prerequisites (decided before anything starts)
WANT_FRONT=0
if [[ "$MODE" != "--backend-only" && -f "$ROOT/frontend/package.json" ]]; then
  if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1; then
    WANT_FRONT=1
  else
    echo "NOTE: node/npm not found, so the frontend is skipped (install Node.js 20+ to get the UI). Continuing backend-only." >&2
  fi
fi

# Each server runs in its own process group (job control on), so cleanup can signal the whole group: npm -> sh -> vite
# included, which leaves no orphan on $FRONT_PORT. (Without job control, background jobs of a script also ignore SIGINT.)
set -m
PIDS=()
cleanup() {
  trap - INT TERM EXIT
  for p in "${PIDS[@]:-}"; do
    [[ -n "$p" ]] || continue
    kill -TERM -- "-$p" 2>/dev/null || kill -TERM "$p" 2>/dev/null || true
  done
  for _ in $(seq 1 50); do  # up to 5 s for a clean shutdown, then force
    alive=0
    for p in "${PIDS[@]:-}"; do [[ -n "$p" ]] && kill -0 -- "-$p" 2>/dev/null && alive=1; done
    [[ $alive == 0 ]] && break
    sleep 0.1
  done
  for p in "${PIDS[@]:-}"; do [[ -n "$p" ]] && kill -KILL -- "-$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

# 4. Backend: start, then wait for /api/health (up to ~20 s) while checking the process is alive
(cd "$BACKEND" && exec "$VENV/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port $PORT </dev/null) &
BACK_PID=$!
PIDS+=("$BACK_PID")
healthy=0
for _ in $(seq 1 40); do
  if ! kill -0 "$BACK_PID" 2>/dev/null; then
    echo "ERROR: the backend process exited during startup (see the output above and backend/data/app.log)" >&2
    exit 1
  fi
  if curl -fsS --max-time 2 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then healthy=1; break; fi
  sleep 0.5
done
if [[ $healthy != 1 ]]; then
  echo "ERROR: the backend did not answer /api/health on 127.0.0.1:$PORT within 20 s; stopping it" >&2
  exit 1
fi
echo "backend:  http://127.0.0.1:$PORT   (API docs: http://127.0.0.1:$PORT/docs)  pid $BACK_PID"

# 5. Frontend (optional)
if [[ $WANT_FRONT == 1 ]]; then
  if [[ ! -d "$ROOT/frontend/node_modules" ]]; then
    echo "installing frontend dependencies (npm install) ..."
    (cd "$ROOT/frontend" && npm install --no-audit --no-fund)
  fi
  # stdin from /dev/null: a background process group that reads the terminal would be stopped (SIGTTIN)
  (cd "$ROOT/frontend" && exec npm run dev -- --port $FRONT_PORT --host 127.0.0.1 </dev/null) &
  PIDS+=($!)
  echo "frontend: http://localhost:$FRONT_PORT"
fi

echo "Ctrl-C to stop."
wait
