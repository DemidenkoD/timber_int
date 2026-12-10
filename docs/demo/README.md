# Timber Intelligence Platform — Playwright Product Demo

This directory contains a self-contained Playwright demo that drives the real local stack (`./app.sh start`), displays timed bottom text subtitles, optionally adds an ElevenLabs timber-cutter voiceover (`docs/demo/add-voiceover.py`), and records a 720p MP4 walkthrough of the platform's core lifecycle.

## What the demo covers

1. **Map & Weather Alarms** — Regional specialist signs in, views the MapLibre workspace with active warning zones, selects an alarm, and inspects weather evidence, candidate species, and matching stockpile targets.
2. **Create Acquisition Case** — Opens the multi-species case dialog, selects a stockpile-tracked species, enters expected volume (`12 m³`) and justification, and opens the newly created `OPEN` case.
3. **Assign Contractor & Outreach** — Reviews the deterministic contractor shortlist, assigns an approved contractor (`Set award`), and logs outbound contractor communication.
4. **Compliance Gate & Progress** — Submits `VALID` core compliance items to obtain a server-computed `PASSED` review, transitions `OPEN → IN_PROGRESS`, and demonstrates segregation of duties (owner cannot confirm transport).
5. **Transport Confirmation** — Independent manager signs in, enters the D-98 purchase-order confirmation reference and date, and advances the case to `IN_TRANSPORT`.
6. **Close Incoming Case & Global Stockpile** — Switches regions, opens an existing `IN_TRANSPORT` case from the Opportunities queue, closes it (`IN_TRANSPORT → CLOSED`) with verified acquired volume, and opens **Global → Stockpile** (plus Stock Detail and Change Log) to show both the new `On the road` volume and the newly closed `In stock` volume.

## Prerequisites

- Local stack running and healthy: `./app.sh start`
- Local user seed file `users.local` present at repo root (copied from `users.local.example`)
- `ffmpeg` installed (optional; used to transcode Playwright's `.webm` recording to `.mp4`)

## Run

```bash
./docs/demo/run-demo.sh
```

Useful flags:

- `--reseed` — runs `./app.sh seed reset` before recording so all seeded `IN_TRANSPORT` cases are available
- `--headed` — displays the browser window live while recording
- `--voiceover` — runs `docs/demo/add-voiceover.py` after encoding to synthesize ElevenLabs speech and sync video/SRT timings
- `--voice <name|id>` — overrides the ElevenLabs voice (default `auto`)

## Voiceover (`docs/demo/add-voiceover.py`)

The recorded `docs/demo/timber-platform-demo.mp4` includes a synchronized timber-cutter voiceover generated via ElevenLabs (`Bill`, voice ID `pqHfZKP75CvOlQylNhV4`, `eleven_multilingual_v2`).

- **API key loading:** Reads `ELEVENLABS_API_KEY` (or `.env` aliases) in memory at runtime without printing or committing secrets. Supports scoped keys with `text_to_speech`-only permissions via a built-in rugged male voice catalog fallback when `voices_read` is unavailable.
- **Credit-safe caching:** Caches per-cue MP3 files in `/tmp/timber-demo-voiceover-cache` keyed by SHA-256 of voice, model, settings, and normalized text.
- **Frame-accurate sync:** Freeze-pads silent video segments (`tpad`) where narration exceeds reading time so speech finishes cleanly before each subtitle transition, and updates `docs/demo/timber-platform-demo.srt` to match.

Useful voiceover commands:

```bash
python3 docs/demo/add-voiceover.py --list-voices
python3 docs/demo/add-voiceover.py --dry-run --in-place
./docs/demo/run-demo.sh --reseed --voiceover
```

> Free-tier note: Audio generated with the ElevenLabs Free plan is for non-commercial use and requires attribution to ElevenLabs if shared publicly.

Environment overrides:

- `DEMO_BASE_URL` (default `http://127.0.0.1:8080`)
- `USERS_SEED_FILE` (default `./users.local`)
- `ELEVENLABS_API_KEY` (optional override; falls back to `.env`)

## Outputs

- `docs/demo/timber-platform-demo.mp4` — 1280×720 H.264 video with embedded visual subtitles and synchronized AAC voiceover track
- `docs/demo/timber-platform-demo.srt` — synchronized SubRip subtitle transcript
