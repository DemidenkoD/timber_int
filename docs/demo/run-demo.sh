#!/usr/bin/env bash
set -euo pipefail

DEMO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$DEMO_DIR/../.." && pwd)"
cd "$ROOT_DIR"

RESEED=0
HEADED=0
VOICEOVER=0
VOICE="auto"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --reseed) RESEED=1; shift ;;
    --headed) HEADED=1; shift ;;
    --voiceover) VOICEOVER=1; shift ;;
    --voice)
      if [[ $# -lt 2 ]]; then
        echo "Missing argument for --voice" >&2
        exit 1
      fi
      VOICE="$2"
      shift 2
      ;;
    --voice=*)
      VOICE="${1#*=}"
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Usage: ./docs/demo/run-demo.sh [--reseed] [--headed] [--voiceover] [--voice <name_or_id>]

Records a subtitled Playwright walkthrough of the Timber Intelligence Platform
into docs/demo/timber-platform-demo.mp4 (and .srt).

Options:
  --reseed             Run ./app.sh seed reset before recording
  --headed             Show the browser window while recording
  --voiceover          Add an ElevenLabs voiceover via docs/demo/add-voiceover.py
  --voice <name|id>    ElevenLabs voice name or voice_id (default: auto)
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

BASE_URL="${DEMO_BASE_URL:-http://127.0.0.1:8080}"
if ! curl -fsS -m 4 "${BASE_URL}/api/v1/health/ready" >/dev/null 2>&1; then
  echo "[demo] Local stack is not reachable at ${BASE_URL}." >&2
  echo "[demo] Start it first with: ./app.sh start" >&2
  exit 1
fi

if [[ "$RESEED" -eq 1 ]]; then
  echo "[demo] Resetting deterministic seed data..."
  ./app.sh seed reset
fi

PW_ARGS=(test --config docs/demo/playwright.demo.config.ts)
if [[ "$HEADED" -eq 1 ]]; then
  PW_ARGS+=(--headed)
fi

rm -f "$DEMO_DIR/.raw-demo.webm"
echo "[demo] Running Playwright demo walkthrough against ${BASE_URL}..."
DEMO_BASE_URL="$BASE_URL" npx playwright "${PW_ARGS[@]}"

RAW_WEBM="$DEMO_DIR/.raw-demo.webm"
OUT_MP4="$DEMO_DIR/timber-platform-demo.mp4"
OUT_WEBM="$DEMO_DIR/timber-platform-demo.webm"

if [[ ! -f "$RAW_WEBM" ]]; then
  echo "[demo] ERROR: Expected recorded video at $RAW_WEBM" >&2
  exit 1
fi

if command -v ffmpeg >/dev/null 2>&1; then
  if [[ "$VOICEOVER" -eq 1 ]]; then
    SILENT_MP4="$DEMO_DIR/.silent-demo.mp4"
    echo "[demo] Encoding temporary silent MP4 with ffmpeg..."
    ffmpeg -y -hide_banner -loglevel error \
      -i "$RAW_WEBM" \
      -c:v libx264 -preset medium -crf 24 -pix_fmt yuv420p \
      -movflags +faststart -an \
      "$SILENT_MP4"
    rm -f "$RAW_WEBM"
    echo "[demo] Generating ElevenLabs voiceover (${VOICE})..."
    python3 "$DEMO_DIR/add-voiceover.py" \
      --input "$SILENT_MP4" \
      --srt "$DEMO_DIR/timber-platform-demo.srt" \
      --output "$OUT_MP4" \
      --out-srt "$DEMO_DIR/timber-platform-demo.srt" \
      --voice "$VOICE"
    rm -f "$SILENT_MP4"
    echo "[demo] Saved voiced video: docs/demo/timber-platform-demo.mp4"
  else
    echo "[demo] Encoding MP4 with ffmpeg..."
    ffmpeg -y -hide_banner -loglevel error \
      -i "$RAW_WEBM" \
      -c:v libx264 -preset medium -crf 24 -pix_fmt yuv420p \
      -movflags +faststart -an \
      "$OUT_MP4"
    rm -f "$RAW_WEBM"
    echo "[demo] Saved video: docs/demo/timber-platform-demo.mp4"
  fi
else
  mv -f "$RAW_WEBM" "$OUT_WEBM"
  echo "[demo] ffmpeg not found; saved WebM: docs/demo/timber-platform-demo.webm"
  if [[ "$VOICEOVER" -eq 1 ]]; then
    echo "[demo] WARNING: --voiceover skipped because ffmpeg is not installed." >&2
  fi
fi

echo "[demo] Saved subtitles: docs/demo/timber-platform-demo.srt"
