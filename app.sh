#!/usr/bin/env bash
# app.sh — the only supported local lifecycle entry point (D-16).
# Idempotent, volume-preserving, never prints secrets.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

COMPOSE="${COMPOSE_CMD:-docker compose}"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env}"
# Compose interpolates ${ENV_FILE} and honours COMPOSE_FILE from the environment.
export ENV_FILE
[[ -n "${COMPOSE_FILE:-}" ]] && export COMPOSE_FILE

log() { printf '[app] %s\n' "$*" >&2; }
die() { printf '[app] ERROR: %s\n' "$*" >&2; exit 1; }

require_docker() {
  command -v docker >/dev/null 2>&1 || die "docker is required"
  docker info >/dev/null 2>&1 || die "docker daemon is not reachable"
}

ensure_env() {
  if [[ ! -f "$ENV_FILE" ]]; then
    if [[ -f "$ROOT_DIR/.env.example" ]]; then
      cp "$ROOT_DIR/.env.example" "$ENV_FILE"
      chmod 600 "$ENV_FILE"
      log "created .env from .env.example — set local passwords and keys"
    else
      die ".env is missing and .env.example was not found"
    fi
  fi
}

wait_for_db() {
  local tries="${1:-60}"
  log "waiting for database"
  for ((i = 1; i <= tries; i++)); do
    if $COMPOSE exec -T db pg_isready -U "${POSTGRES_USER:-timber}" -d "${POSTGRES_DB:-timber}" >/dev/null 2>&1; then
      log "database ready"
      return 0
    fi
    sleep 2
  done
  die "database did not become ready"
}

load_env() {
  [[ -f "$ENV_FILE" ]] || return 0
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
}

migrate() {
  log "applying database migrations"
  # A freshly created Postgres volume starts a temporary server for init, then
  # restarts it. `docker compose ... --wait` can report the temporary server as
  # healthy, so the first migration attempt may hit "connection refused" even
  # though the database is about to accept connections. Retry instead of
  # failing the whole start.
  local attempt=1
  until $COMPOSE run --rm --no-deps -e RUN_MIGRATIONS=1 api alembic upgrade head; do
    if [ "$attempt" -ge 5 ]; then
      die "database migrations failed after $attempt attempts"
    fi
    attempt=$((attempt + 1))
    log "database not ready for migrations yet; retrying ($attempt/5)"
    sleep 3
  done
}

# Seed only an empty database. Re-seeding on every start would silently revert
# admin edits to seeded regions/contractors (T1-05, T1-17); the loader is
# idempotent, so an explicit `./app.sh seed` is always safe when needed.
seed_if_empty() {
  local count
  count="$($COMPOSE exec -T db psql \
    -U "${POSTGRES_USER:-timber}" -d "${POSTGRES_DB:-timber}" -tAc \
    "SELECT count(*) FROM regions WHERE mode = 'LIVE'" 2>/dev/null | tr -d '[:space:]')" || count=""
  if [[ -z "$count" ]]; then
    log "seed skipped: regions table not queryable yet"
    return 0
  fi
  if [[ "$count" != "0" ]]; then
    log "seed skipped: demo dataset already present"
    return 0
  fi
  log "loading deterministic demo dataset"
  $COMPOSE run --rm --no-deps api python -m app.seed load
}

wait_for_health() {
  local tries="${1:-90}"
  log "waiting for stack health"
  for ((i = 1; i <= tries; i++)); do
    if $COMPOSE exec -T api python -c \
      "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=3)" \
      >/dev/null 2>&1; then
      log "stack healthy"
      return 0
    fi
    sleep 2
  done
  log "stack did not report healthy; run './app.sh logs api'"
  return 1
}

cmd_start() {
  require_docker
  ensure_env
  load_env
  log "building images"
  $COMPOSE build
  log "starting database"
  $COMPOSE up -d db
  wait_for_db
  migrate
  seed_if_empty
  log "starting services"
  $COMPOSE up -d
  wait_for_health || exit 1
  cmd_status
}

cmd_stop() {
  require_docker
  log "stopping services (volumes preserved)"
  $COMPOSE stop
}

cmd_restart() {
  require_docker
  log "restarting services (stop + start)"
  cmd_stop
  cmd_start
}

cmd_status() {
  require_docker
  load_env
  $COMPOSE ps
  log "application: http://localhost:${APP_PORT:-8080}"
}

cmd_reset() {
  require_docker
  local assume_yes="false"
  [[ "${1:-}" == "--yes" || "${1:-}" == "-y" ]] && assume_yes="true"
  if [[ "$assume_yes" != "true" ]]; then
    printf 'This deletes the database and private storage volumes. Type "reset" to continue: ' >&2
    read -r answer
    [[ "$answer" == "reset" ]] || die "reset cancelled"
  fi
  log "removing containers and named volumes (destructive)"
  $COMPOSE down -v --remove-orphans
  log "reset complete — run './app.sh start' to rebuild"
}

cmd_seed() {
  require_docker
  load_env
  local mode="${1:-load}"
  case "$mode" in
    load|reset) ;;
    *) die "seed accepts only 'load' or 'reset'" ;;
  esac
  log "running seed ($mode)"
  $COMPOSE run --rm --no-deps api python -m app.seed "$mode"
}

cmd_logs() {
  require_docker
  if [[ $# -gt 0 ]]; then
    $COMPOSE logs -f --tail=200 "$@"
  else
    $COMPOSE logs -f --tail=200
  fi
}

usage() {
  cat <<'EOF'
Usage: ./app.sh <command> [args]

Commands:
  start            Build, migrate, seed an empty DB, start (idempotent)
  seed [reset]     Load the deterministic demo dataset (reset = seeded rows only)
  stop             Stop services; named volumes are preserved
  restart          Recreate services and wait for health
  status           Show service status and application URL
  logs [service]   Follow logs (optionally for one service)
  reset [--yes]    Destructive: remove containers and named volumes

Environment:
  COMPOSE_CMD      Override compose command (default: "docker compose")
  ENV_FILE         Alternative env file (default: ./.env)
EOF
}

main() {
  local cmd="${1:-}"
  [[ $# -gt 0 ]] && shift || true
  case "$cmd" in
    start) cmd_start ;;
    stop) cmd_stop ;;
    restart) cmd_restart ;;
    status) cmd_status ;;
    logs) cmd_logs "$@" ;;
    seed) cmd_seed "$@" ;;
    reset) cmd_reset "$@" ;;
    ""|-h|--help|help) usage ;;
    *) usage >&2; die "unknown command: $cmd" ;;
  esac
}

main "$@"
