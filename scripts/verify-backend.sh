#!/usr/bin/env bash
# Targeted backend verification with the per-suite test databases wired.
#
# Usage:
#   scripts/verify-backend.sh [--db NAME] [--full] [pytest paths...]
#
# Examples:
#   scripts/verify-backend.sh --db timber_t172_test tests/backend/seed
#   scripts/verify-backend.sh --db timber_t172_test --full
#
# The script never touches the live `timber` database. Use one database per
# task/agent; create it first with:
#   docker compose exec -T db createdb -U timber timber_t172_test
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SCRIPT_PATH="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
cd "$ROOT_DIR/src/backend"

DB="${TIMBER_TEST_DB:-timber_agent_test}"
FULL=0
PATHS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --db)
      [[ $# -ge 2 ]] || { echo "verify-backend: --db needs a name" >&2; exit 2; }
      DB="$2"
      shift 2
      ;;
    --full)
      FULL=1
      shift
      ;;
    -h|--help)
      sed -n '2,13p' "$SCRIPT_PATH" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      PATHS+=("$1")
      shift
      ;;
  esac
done

if [[ $FULL -eq 1 ]]; then
  PATHS=("../../tests/backend")
elif [[ ${#PATHS[@]} -eq 0 ]]; then
  echo "verify-backend: pass pytest paths or --full" >&2
  exit 2
fi

normalise_path() {
  local path="$1"
  case "$path" in
    /*) printf '%s' "$path" ;;
    ../../*|../*) printf '%s' "$path" ;;
    src/backend/*) printf '%s' "../../${path#src/backend/}" ;;
    tests/*) printf '%s' "../../$path" ;;
    *) printf '%s' "$path" ;;
  esac
}

NORMALISED=()
for path in "${PATHS[@]}"; do
  NORMALISED+=("$(normalise_path "$path")")
done

URL="postgresql+psycopg://timber:timber@127.0.0.1:5433/${DB}"
export APP_ENV=test
export DATABASE_URL="$URL"
export TEST_DATABASE_URL="$URL"
export ACCEPTANCE_TEST_DATABASE_URL="$URL"
export ALERTS_TEST_DATABASE_URL="$URL"
export AUDIT_DATABASE_URL="$URL"
export AUTH_TEST_DATABASE_URL="$URL"
export CHANGES_TEST_DATABASE_URL="$URL"
export EXPORT_DATABASE_URL="$URL"
export FORECAST_TEST_DATABASE_URL="$URL"
export OVERVIEW_TEST_DATABASE_URL="$URL"
export REGIONS_TEST_DATABASE_URL="$URL"
export REPLAY_TEST_DATABASE_URL="$URL"
export RULES_TEST_DATABASE_URL="$URL"
export STOCKPILE_TEST_DATABASE_URL="$URL"
export WORKER_TEST_DATABASE_URL="$URL"
export WORKFLOW_DATABASE_URL="$URL"
export REQUIRE_TEST_DB=1
export JWT_SECRET="${JWT_SECRET:-test-only-jwt-secret-not-for-production}"
export STORAGE_PATH="${STORAGE_PATH:-/tmp/opencode/timber-${DB}-storage}"
mkdir -p "$STORAGE_PATH"

echo "[verify-backend] db=${DB} paths=${NORMALISED[*]}"
echo "[verify-backend] if the database is missing: docker compose exec -T db createdb -U timber ${DB}"

uv run --extra dev python -m pytest "${NORMALISED[@]}" -q --tb=short
