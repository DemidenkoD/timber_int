#!/usr/bin/env bash
# Targeted frontend verification.
#
# Usage:
#   scripts/verify-frontend.sh [--build] <vitest paths...>
#   scripts/verify-frontend.sh --full [--no-build]
#
# Targeted mode runs: Vitest (paths) -> tsc --noEmit -> ESLint (paths).
# Full mode runs:     Vitest (all) -> npm run lint -> npm run build.
#
# Examples:
#   scripts/verify-frontend.sh src/map
#   scripts/verify-frontend.sh --full
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SCRIPT_PATH="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
cd "$ROOT_DIR/src/frontend"

FULL=0
BUILD=0
NO_BUILD=0
PATHS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --full)
      FULL=1
      shift
      ;;
    --build)
      BUILD=1
      shift
      ;;
    --no-build)
      NO_BUILD=1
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

if [[ $FULL -eq 0 && ${#PATHS[@]} -eq 0 ]]; then
  echo "verify-frontend: pass vitest paths or --full" >&2
  exit 2
fi

if [[ $FULL -eq 1 ]]; then
  echo "[verify-frontend] full suite"
  npm test -- --run
  echo "[verify-frontend] lint"
  npm run lint
  if [[ $NO_BUILD -eq 0 ]]; then
    echo "[verify-frontend] build (includes tsc)"
    npm run build
  fi
  echo "[verify-frontend] OK"
  exit 0
fi

echo "[verify-frontend] vitest: ${PATHS[*]}"
npx vitest run "${PATHS[@]}" --reporter=dot
echo "[verify-frontend] tsc"
npx tsc --noEmit
echo "[verify-frontend] eslint: ${PATHS[*]}"
npx eslint "${PATHS[@]}" --max-warnings 0
if [[ $BUILD -eq 1 ]]; then
  echo "[verify-frontend] build"
  npm run build
fi
echo "[verify-frontend] OK"
