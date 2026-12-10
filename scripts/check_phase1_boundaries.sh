#!/usr/bin/env bash
# Phase 1 boundary check (C-01, AC-01, AC-16).
# Fails if AI provider code, SDKs or AI settings leak into Phase 1 paths.
# Phase 2 may live only under src/backend/app/ai/, which does not exist yet.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

fail=0

scan_paths=(src/backend/app)
exclude_args=(--exclude-dir=ai --exclude-dir=__pycache__)

pattern='google[_.-]?gen(ai|erativeai)|generativelanguage|google[.]genai|from[[:space:]]+google[[:space:]]+import[[:space:]]+genai|gemini|GEMINI_API_KEY|AI_ENABLED|AI_MODEL'

if command -v grep >/dev/null 2>&1; then
  for path in "${scan_paths[@]}"; do
    [[ -d "$path" ]] || continue
    if grep -RInE "${exclude_args[@]}" --include='*.py' -i "$pattern" "$path"; then
      echo "AI provider reference found outside src/backend/app/ai/ in $path" >&2
      fail=1
    fi
  done

  if [[ -f src/backend/pyproject.toml ]]; then
    if grep -nEi 'google-genai|google-generativeai|generativelanguage|google[.]genai|gemini' src/backend/pyproject.toml; then
      echo "AI provider dependency declared in src/backend/pyproject.toml" >&2
      fail=1
    fi
  fi
fi

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi

echo "Phase 1 boundary clean."
