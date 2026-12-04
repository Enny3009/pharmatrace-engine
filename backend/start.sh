#!/usr/bin/env bash
# PharmaTrace backend for local development.
#
# Infrastructure (Postgres, Redis, RabbitMQ, MinIO, Mailpit) runs in Docker; the API, the
# Celery worker and Celery beat run from .venv. The API reloads on code changes; after
# changing worker or task code, run ./start.sh restart.
#
#   ./start.sh            start everything and follow the logs (Ctrl+C stops the backend)
#   ./start.sh -d         start everything in the background and return
#   ./start.sh stop       stop API, worker and beat (infrastructure keeps running)
#   ./start.sh restart    stop, then start in the background
#   ./start.sh status     show what is running
#   ./start.sh logs       follow the combined log
#
# Logs (fresh on every start; the previous run is kept as *.log.1):
#   logs/backend.log      everything, each line tagged [api] [worker] [beat] [setup]
#   logs/api.log  logs/worker.log  logs/beat.log  logs/setup.log (Docker + migrations)
set -Eeuo pipefail

cd "$(dirname "$0")"
BACKEND_DIR=$(pwd)
COMPOSE=(docker compose -f ../docker-compose.yml)
LOG_DIR=$BACKEND_DIR/logs
RUN_DIR=$BACKEND_DIR/var/run
SERVICES=(api worker beat)
INFRA=(postgres redis rabbitmq minio mailpit)
API_PORT=8000

mkdir -p "$LOG_DIR" "$RUN_DIR" var/prometheus

# --------------------------------------------------------------------------- helpers
say() { printf '%(%Y-%m-%d %H:%M:%S)T [%-6s] %s\n' -1 setup "$*" | tee -a "$LOG_DIR/backend.log"; }
die() { say "ERROR: $*"; exit 1; }

# Tags every line with a timestamp and the service name, writing to its own log and the combined one.
tag_lines() {
    local name=$1 line
    while IFS= read -r line; do
        printf '%(%Y-%m-%d %H:%M:%S)T [%-6s] %s\n' -1 "$name" "$line"
    done | tee -a "$LOG_DIR/$name.log" >>"$LOG_DIR/backend.log"
}
export -f tag_lines
export LOG_DIR

is_running() {
    local pid_file=$RUN_DIR/$1.pid
    [[ -f $pid_file ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

# Starts a command in its own process group so stop() can end it together with its children.
launch() {
    local name=$1
    shift
    setsid bash -c 'name=$1; shift; "$@" 2>&1 | tag_lines "$name"' _ "$name" "$@" </dev/null &
    echo $! >"$RUN_DIR/$name.pid"
}

stop() {
    local name pid stopped=0
    for name in "${SERVICES[@]}"; do
        if is_running "$name"; then
            pid=$(cat "$RUN_DIR/$name.pid")
            kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
            for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
            kill -KILL -- "-$pid" 2>/dev/null || true
            stopped=1
            say "stopped $name"
        fi
        rm -f "$RUN_DIR/$name.pid"
    done
    [[ $stopped == 1 ]] || say "nothing was running"
}

status() {
    local name
    for name in "${SERVICES[@]}"; do
        if is_running "$name"; then
            echo "  $name: running (pid $(cat "$RUN_DIR/$name.pid"))"
        else
            echo "  $name: stopped"
        fi
    done
    if curl -fsS "http://localhost:$API_PORT/api/v1/health/ready" >/dev/null 2>&1; then
        echo "  API ready: http://localhost:$API_PORT/api/v1/docs"
    fi
    "${COMPOSE[@]}" ps --format 'table {{.Service}}\t{{.Status}}' "${INFRA[@]}"
}

# Waits until every infrastructure container reports healthy. Health checks can flap for a few
# seconds (RabbitMQ under load), so this polls for up to 2 minutes instead of failing at once.
wait_for_infra() {
    local svc cid health pending
    for _ in $(seq 1 60); do
        pending=()
        for svc in "${INFRA[@]}"; do
            cid=$("${COMPOSE[@]}" ps -q "$svc" 2>/dev/null || true)
            health=""
            if [[ -n $cid ]]; then
                health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)
            fi
            [[ $health == healthy || $health == running ]] || pending+=("$svc:${health:-missing}")
        done
        if [[ ${#pending[@]} -eq 0 ]]; then
            say "infrastructure healthy"
            return
        fi
        sleep 2
    done
    die "infrastructure not healthy after 2 minutes: ${pending[*]} (see: docker compose logs ${pending[0]%%:*})"
}

# Any unexpected failure: say so on the terminal, not only in the log files.
on_error() {
    local code=$?
    printf '\nstart.sh failed (exit %s). Last log lines:\n' "$code" >&2
    tail -n 15 "$LOG_DIR/backend.log" >&2 || true
    exit "$code"
}

follow() {
    echo "Following $LOG_DIR/backend.log (Ctrl+C to stop following)"
    tail -n 50 -F "$LOG_DIR/backend.log"
}

start() {
    local detach=${1:-}
    [[ -x .venv/bin/python ]] || die "No .venv found. Run: python3.12 -m venv .venv && .venv/bin/pip install -e \".[dev]\""
    [[ -f .env ]] || die "No backend/.env found. Run: cp .env.example .env"
    for name in "${SERVICES[@]}"; do
        is_running "$name" && die "$name is already running. Use ./start.sh restart or ./start.sh stop"
    done

    # Fresh logs for this run; keep the previous run next to them.
    for f in "$LOG_DIR"/*.log; do [[ -e $f ]] && mv -f "$f" "$f.1"; done
    : >"$LOG_DIR/backend.log"

    # The Docker copies of the app would hold ports 8000 / 3001 and consume the same queues.
    local running
    running=$("${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -xE 'api|worker|beat|web' || true)
    if [[ -n $running ]]; then
        say "stopping the Docker app containers so the local ones can take over: $(echo $running)"
        "${COMPOSE[@]}" stop api worker beat web >/dev/null 2>&1
    fi
    if (exec 3<>"/dev/tcp/127.0.0.1/$API_PORT") 2>/dev/null; then
        die "port $API_PORT is already in use by another program"
    fi

    say "starting infrastructure: ${INFRA[*]}"
    "${COMPOSE[@]}" up -d "${INFRA[@]}" 2>&1 | tag_lines setup
    wait_for_infra

    say "applying database migrations"
    .venv/bin/alembic upgrade head 2>&1 | tag_lines setup

    # Settings come from .env; these point the local processes at the Docker infrastructure.
    export PYTHONUNBUFFERED=1
    export EMAIL_BACKEND=smtp SMTP_HOST=127.0.0.1 SMTP_PORT="${MAILPIT_SMTP_HOST_PORT:-1026}"

    say "starting api, worker and beat"
    launch api .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "$API_PORT" \
        --reload --reload-dir app --proxy-headers --forwarded-allow-ips 127.0.0.1
    rm -f var/prometheus/*.db
    PROMETHEUS_MULTIPROC_DIR=$BACKEND_DIR/var/prometheus launch worker \
        .venv/bin/celery -A app.workers.celery_app.celery_app worker --loglevel=info \
        -Q q.pharma.outbox,q.pharma.compliance,q.pharma.notifications,q.pharma.reports --concurrency=4
    launch beat .venv/bin/celery -A app.workers.celery_app.celery_app beat --loglevel=info \
        --schedule="$BACKEND_DIR/var/celerybeat-schedule"

    for _ in $(seq 1 60); do
        curl -fsS "http://localhost:$API_PORT/api/v1/health/live" >/dev/null 2>&1 && break
        is_running api || die "the API exited during start-up; see $LOG_DIR/api.log"
        sleep 1
    done
    curl -fsS "http://localhost:$API_PORT/api/v1/health/live" >/dev/null 2>&1 \
        || die "the API did not answer within 60 s; see $LOG_DIR/api.log"

    say "backend ready: API http://localhost:$API_PORT/api/v1/docs · Mailpit http://localhost:8026 · RabbitMQ http://localhost:15672"
    say "logs: $LOG_DIR/backend.log"

    if [[ $detach == -d || $detach == --detach ]]; then
        echo "Running in the background. Stop with ./start.sh stop"
        return
    fi
    trap 'echo; stop; exit 0' INT TERM
    echo "Ctrl+C stops the backend."
    tail -n +1 -F "$LOG_DIR/backend.log" &
    wait $!
}

trap on_error ERR

case "${1:-start}" in
    start) start "${2:-}" ;;
    -d | --detach) start -d ;;
    stop) stop ;;
    restart) stop; start -d ;;
    status) status ;;
    logs) follow ;;
    *)
        sed -n '2,19p' "$0"
        exit 1
        ;;
esac
