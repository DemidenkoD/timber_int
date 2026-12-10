#!/usr/bin/env python3
"""Add a synchronized ElevenLabs lumberjack/timber-cutter voiceover to the demo video.

Reads the API key from the environment or repo-root ``.env`` in memory (never prints or
logs secrets), normalizes SRT cues for natural spoken delivery, caches per-cue MP3 files
to protect free-tier credits, extends video segments cleanly so narration never collides
with subtitle changes, and writes an updated ``.mp4`` + ``.srt``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ELEVENLABS_BASE = "https://api.elevenlabs.io/v1"
SAMPLE_RATE = 44_100
CHANNELS = 2
SAMPLE_WIDTH = 2  # 16-bit PCM
DEFAULT_MODEL = "eleven_multilingual_v2"
DEFAULT_CACHE_DIR = "/tmp/timber-demo-voiceover-cache"

ENV_KEY_ALIASES = (
    "ELEVENLABS_API_KEY",
    "ELEVENLABS_KEY",
    "ELEVEN_LABS_API_KEY",
    "ELEVEN_LABS_KEY",
    "XI_API_KEY",
)

# Preferred premade/classic rugged male voices ordered roughly by timber-cutter character fit.
PREFERRED_VOICE_NAMES = (
    "bill",
    "wyatt",
    "callum",
    "sawyer",
    "clyde",
    "brian",
    "george",
    "marcus",
    "adam",
    "charlie",
    "liam",
)

# Built-in fallback catalog when the API key lacks `voices_read` permission.
FALLBACK_LUMBERJACK_VOICES: list[dict[str, Any]] = [
    {
        "voice_id": "pqHfZKP75CvOlQylNhV4",
        "name": "Bill (Mature Weathered Woodsman)",
        "category": "premade",
        "labels": {"gender": "male", "age": "old", "accent": "american", "description": "mature weathered"},
        "description": "Mature, weathered, steady American male voice suited for a seasoned woodsman.",
    },
    {
        "voice_id": "FrS6cKLB1wg4WYgPa9GW",
        "name": "Wyatt - Seasoned Mentor",
        "category": "professional",
        "labels": {"gender": "male", "age": "old", "accent": "american", "description": "rugged mentor"},
        "description": "Weathered, seasoned American male mentor voice (Bill Infinity replacement).",
    },
    {
        "voice_id": "N2lVS1w4EtoT3dr4eOWO",
        "name": "Callum (Gravelly Husky Logger)",
        "category": "premade",
        "labels": {"gender": "male", "age": "middle_aged", "accent": "american", "description": "gravelly husky"},
        "description": "Gravelly, husky middle-aged American male character voice.",
    },
    {
        "voice_id": "8dEUmyPMdDdK91vboYih",
        "name": "Sawyer - Midnight Storyteller",
        "category": "professional",
        "labels": {"gender": "male", "age": "middle_aged", "accent": "american", "description": "deep rugged"},
        "description": "Deep, rugged American male storyteller voice (Brian Infinity replacement).",
    },
    {
        "voice_id": "nPczCjzI2devNBz1zQrb",
        "name": "Brian (Deep Resonant Narrator)",
        "category": "premade",
        "labels": {"gender": "male", "age": "middle_aged", "accent": "american", "description": "deep resonant"},
        "description": "Deep, resonant middle-aged American male voice.",
    },
    {
        "voice_id": "JBFqnCBsd6RMkjVDRZzb",
        "name": "George (Warm Raspy Storyteller)",
        "category": "premade",
        "labels": {"gender": "male", "age": "middle_aged", "accent": "british", "description": "warm raspy"},
        "description": "Warm, slightly raspy middle-aged male storyteller voice.",
    },
    {
        "voice_id": "fs2OqxduwXgp9foh2xjK",
        "name": "Callum - Husky Trickster",
        "category": "professional",
        "labels": {"gender": "male", "age": "middle_aged", "accent": "american", "description": "husky gravelly"},
        "description": "Husky, gravelly male voice (Callum Infinity replacement).",
    },
]

POSITIVE_VOICE_KEYWORDS = {
    "gravelly": 14,
    "raspy": 14,
    "gruff": 14,
    "rugged": 14,
    "lumberjack": 16,
    "woodsman": 16,
    "hoarse": 10,
    "weathered": 12,
    "earthy": 12,
    "rough": 10,
    "husky": 10,
    "deep": 8,
    "baritone": 8,
    "mature": 7,
    "old": 6,
    "middle_aged": 6,
    "middle aged": 6,
    "storyteller": 5,
    "narration": 4,
    "narrative": 4,
    "american": 4,
    "authoritative": 4,
    "calm": 3,
}

NEGATIVE_VOICE_KEYWORDS = {
    "female": -100,
    "woman": -50,
    "girl": -50,
    "child": -60,
    "young": -12,
    "soft": -8,
    "high": -10,
    "whisper": -15,
    "upbeat": -6,
    "cute": -15,
    "princess": -40,
}


@dataclass
class SrtCue:
    """Single parsed SRT subtitle entry."""

    index: int
    start_s: float
    end_s: float
    chapter: str
    raw_text: str
    spoken_text: str


def _strip_env_value(raw: str) -> str:
    val = raw.strip()
    if not val:
        return ""
    if (val[0] == val[-1]) and val[0] in ("'", '"'):
        return val[1:-1].strip()
    if " #" in val:
        val = val.split(" #", 1)[0].strip()
    return val


def load_api_key(root_dir: Path) -> str:
    """Load the ElevenLabs API key from environment variables or repo-root ``.env``."""
    for name in ENV_KEY_ALIASES:
        val = os.environ.get(name, "").strip()
        if val:
            return val

    for env_key, env_val in os.environ.items():
        upper = env_key.upper()
        if "ELEVEN" in upper and any(tok in upper for tok in ("KEY", "API", "TOKEN")):
            if env_val.strip():
                return env_val.strip()

    env_path = root_dir / ".env"
    if env_path.is_file():
        candidates: dict[str, str] = {}
        try:
            content = env_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SystemExit(
                f"Unable to read .env file ({exc.__class__.__name__}); set ELEVENLABS_API_KEY in the environment."
            ) from None
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("export "):
                stripped = stripped[len("export ") :].strip()
            if "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            key_name = k.strip()
            val = _strip_env_value(v)
            if val:
                candidates[key_name.upper()] = val

        for alias in ENV_KEY_ALIASES:
            if alias in candidates:
                return candidates[alias]
        for k_upper, val in candidates.items():
            if "ELEVEN" in k_upper and any(tok in k_upper for tok in ("KEY", "API", "TOKEN")):
                return val

    raise SystemExit(
        "ElevenLabs API key not found. Set ELEVENLABS_API_KEY in the environment or in .env."
    )


def _api_request(
    method: str,
    path: str,
    api_key: str,
    payload: dict[str, Any] | None = None,
    accept: str = "application/json",
    timeout: int = 60,
) -> bytes:
    url = f"{ELEVENLABS_BASE}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "xi-api-key": api_key,
        "Accept": accept,
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        body_text = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
                body_text = json.dumps(parsed.get("detail", parsed))
            except json.JSONDecodeError:
                body_text = raw.strip()
        except Exception:
            body_text = exc.reason
        raise RuntimeError(f"ElevenLabs API {method} {path} failed (HTTP {exc.code}): {body_text}") from None


def fetch_subscription(api_key: str) -> dict[str, Any] | None:
    """Return ElevenLabs subscription info, or None if the key lacks user_read scope."""
    try:
        raw = _api_request("GET", "/user/subscription", api_key)
        return json.loads(raw.decode("utf-8"))
    except RuntimeError as exc:
        msg = str(exc)
        if "HTTP 401" in msg or "HTTP 403" in msg:
            return None
        raise


def fetch_voices(api_key: str) -> tuple[list[dict[str, Any]], bool]:
    """Fetch accessible voices, or fall back to built-in rugged voices if ``voices_read`` is missing."""
    try:
        raw = _api_request("GET", "/voices", api_key)
    except RuntimeError as exc:
        msg = str(exc)
        if "HTTP 401" in msg or "HTTP 403" in msg:
            print(
                "Voice listing unavailable (API key lacks voices_read); "
                "using built-in timber-cutter voice catalog."
            )
            return list(FALLBACK_LUMBERJACK_VOICES), False
        raise
    data = json.loads(raw.decode("utf-8"))
    voices = data.get("voices", [])
    if not isinstance(voices, list) or not voices:
        raise RuntimeError("No voices returned by ElevenLabs GET /v1/voices.")
    return voices, True


def score_lumberjack_voice(voice: dict[str, Any]) -> tuple[int, str]:
    """Heuristically rank a voice for rugged timber-cutter / woodsman character."""
    name = str(voice.get("name", "")).strip()
    name_lower = name.lower()
    base_name = re.split(r"\s*[-–—(]\s*", name_lower, maxsplit=1)[0].strip()
    labels = voice.get("labels") or {}
    if not isinstance(labels, dict):
        labels = {}
    description = str(voice.get("description") or "")

    text_blob = " ".join(
        [
            name_lower,
            description.lower(),
            " ".join(f"{k} {v}".lower() for k, v in labels.items()),
        ]
    )

    score = 0
    reasons: list[str] = []

    gender = str(labels.get("gender", "")).lower().strip()
    if gender == "male":
        score += 30
        reasons.append("male")
    elif gender == "female":
        score -= 100
        reasons.append("female")

    for rank, pref in enumerate(PREFERRED_VOICE_NAMES):
        if base_name == pref or name_lower.startswith(f"{pref} "):
            bonus = 45 - rank * 3
            score += bonus
            reasons.append(f"preferred:{pref}")
            break

    for kw, weight in POSITIVE_VOICE_KEYWORDS.items():
        if kw in text_blob:
            score += weight
            if weight >= 8:
                reasons.append(kw)

    for kw, weight in NEGATIVE_VOICE_KEYWORDS.items():
        if kw in text_blob and kw != gender:
            score += weight

    return score, ", ".join(reasons)


def pick_lumberjack_voice(
    voices: list[dict[str, Any]], requested: str, from_api: bool = True
) -> dict[str, Any]:
    """Select either a requested voice (ID or name) or the best-fit timber-cutter voice."""
    if requested.lower() != "auto":
        req_norm = requested.strip().lower()
        for v in voices:
            if str(v.get("voice_id", "")).lower() == req_norm:
                return v
        for v in voices:
            if str(v.get("name", "")).strip().lower() == req_norm:
                return v
        for v in voices:
            name_norm = str(v.get("name", "")).strip().lower()
            if name_norm.startswith(req_norm):
                return v
        if not from_api and re.fullmatch(r"[A-Za-z0-9]{15,30}", requested.strip()):
            return {
                "voice_id": requested.strip(),
                "name": f"Custom voice ({requested.strip()})",
                "category": "direct_id",
                "labels": {},
                "description": "",
            }
        available = ", ".join(f"{v.get('name')} ({v.get('voice_id')})" for v in voices[:12])
        raise SystemExit(f"Requested voice '{requested}' not found. Sample voices: {available}")

    if not from_api:
        return voices[0]

    ranked = sorted(
        voices,
        key=lambda v: (score_lumberjack_voice(v)[0], str(v.get("name", ""))),
        reverse=True,
    )
    return ranked[0]


def _is_fatal_tts_error(msg: str) -> bool:
    lower = msg.lower()
    return any(
        tok in lower
        for tok in ("missing_permissions", "invalid_api_key", "quota_exceeded", "insufficient")
    )


def _is_voice_unavailable_error(msg: str) -> bool:
    lower = msg.lower()
    return (
        any(code in msg for code in ("HTTP 400", "HTTP 402", "HTTP 403", "HTTP 404"))
        and any(
            tok in lower
            for tok in (
                "voice_not_found",
                "payment_required",
                "paid_plan",
                "free_users",
                "not_found",
                "deprecated",
                "library",
            )
        )
    )


def prepare_spoken_text(raw_text: str) -> str:
    """Clean subtitle text for natural spoken narration while staying faithful to captions."""
    text = raw_text.strip()
    text = re.sub(r"^\[[^\]]+\]\s*", "", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*m³", r"\1 cubic meters", text)
    text = re.sub(r"\bIN_PROGRESS\b", "In Progress", text)
    text = re.sub(r"\bIN_TRANSPORT\b", "In Transport", text)
    text = re.sub(r"\bOPEN\b", "Open", text)
    text = re.sub(r"\bCLOSED\b", "Closed", text)
    text = re.sub(r"\bPASSED\b", "Passed", text)
    text = re.sub(r"\bSUCCESS\b", "Success", text)
    text = re.sub(r"#1\b", "number one", text)
    text = re.sub(r"\bLtda\.?", "Limitada", text)
    text = re.sub(r"\b([A-Z]{3})-([A-Z]{3})-(\d{4})\b", r"\1 \2 \3", text)
    text = text.replace(" — ", ", ").replace("—", ", ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_srt_time(ts: str) -> float:
    m = re.fullmatch(r"(\d{2}):(\d{2}):(\d{2}),(\d{3})", ts.strip())
    if not m:
        raise ValueError(f"Invalid SRT timestamp: {ts!r}")
    h, mins, s, ms = (int(m.group(i)) for i in range(1, 5))
    return h * 3600 + mins * 60 + s + ms / 1000.0


def format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours = ms_total // 3_600_000
    minutes = (ms_total % 3_600_000) // 60_000
    secs = (ms_total % 60_000) // 1000
    millis = ms_total % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def parse_srt(srt_path: Path) -> list[SrtCue]:
    """Parse an SRT file into ordered ``SrtCue`` objects."""
    content = srt_path.read_text(encoding="utf-8")
    blocks = re.split(r"\r?\n\s*\r?\n", content.strip())
    cues: list[SrtCue] = []
    for block in blocks:
        lines = [ln.rstrip("\r") for ln in block.splitlines() if ln.strip()]
        if len(lines) < 3:
            continue
        index = int(lines[0].strip())
        times = lines[1].split("-->")
        if len(times) != 2:
            raise ValueError(f"Malformed SRT timing line in cue {index}: {lines[1]!r}")
        start_s = parse_srt_time(times[0])
        end_s = parse_srt_time(times[1])
        raw_text = " ".join(lines[2:]).strip()
        chapter_match = re.match(r"^\[([^\]]+)\]\s*(.*)$", raw_text)
        chapter = chapter_match.group(1) if chapter_match else ""
        spoken = prepare_spoken_text(raw_text)
        cues.append(
            SrtCue(
                index=index,
                start_s=start_s,
                end_s=end_s,
                chapter=chapter,
                raw_text=raw_text,
                spoken_text=spoken,
            )
        )
    if not cues:
        raise RuntimeError(f"No subtitle cues parsed from {srt_path}.")
    return cues


def synthesize_cue(
    api_key: str,
    voice_id: str,
    model_id: str,
    text: str,
    previous_text: str,
    next_text: str,
    cache_dir: Path,
) -> tuple[Path, bool]:
    """Synthesize a single cue MP3 via ElevenLabs, using sha256 disk caching."""
    voice_settings: dict[str, Any] = {
        "stability": 0.55,
        "similarity_boost": 0.78,
        "style": 0.20,
        "use_speaker_boost": True,
        "speed": 0.96,
    }
    cache_payload = {
        "voice_id": voice_id,
        "model_id": model_id,
        "text": text,
        "previous_text": previous_text,
        "next_text": next_text,
        "voice_settings": voice_settings,
        "output_format": "mp3_44100_128",
    }
    digest = hashlib.sha256(json.dumps(cache_payload, sort_keys=True).encode("utf-8")).hexdigest()
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached_path = cache_dir / f"{digest}.mp3"
    if cached_path.is_file() and cached_path.stat().st_size > 1024:
        return cached_path, True

    body: dict[str, Any] = {
        "text": text,
        "model_id": model_id,
        "voice_settings": dict(voice_settings),
    }
    if previous_text:
        body["previous_text"] = previous_text
    if next_text:
        body["next_text"] = next_text

    path = f"/text-to-speech/{urllib.parse.quote(voice_id)}?output_format=mp3_44100_128"
    try:
        audio_bytes = _api_request("POST", path, api_key, payload=body, accept="audio/mpeg", timeout=90)
    except RuntimeError as exc:
        msg = str(exc)
        if ("HTTP 400" in msg or "HTTP 422" in msg) and any(
            k in msg.lower() for k in ("speed", "style", "voice_settings")
        ):
            fallback_settings = {
                "stability": 0.55,
                "similarity_boost": 0.78,
                "use_speaker_boost": True,
            }
            body["voice_settings"] = fallback_settings
            audio_bytes = _api_request(
                "POST", path, api_key, payload=body, accept="audio/mpeg", timeout=90
            )
        else:
            raise

    tmp_file = cached_path.with_suffix(".mp3.tmp")
    tmp_file.write_bytes(audio_bytes)
    tmp_file.replace(cached_path)
    return cached_path, False


def ffprobe_media(media_path: Path) -> tuple[float, bool]:
    """Return ``(duration_seconds, has_audio_stream)`` via ``ffprobe``."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-show_entries",
        "stream=codec_type",
        "-of",
        "json",
        str(media_path),
    ]
    raw = subprocess.check_output(cmd, text=True)
    info = json.loads(raw)
    duration = float(info["format"]["duration"])
    streams = info.get("streams", [])
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    return duration, has_audio


def decode_to_pcm(mp3_path: Path) -> bytes:
    """Decode an MP3 file to 44.1 kHz stereo 16-bit signed little-endian PCM."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(mp3_path),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        str(CHANNELS),
        "pipe:1",
    ]
    return subprocess.check_output(cmd)


def print_voices(api_key: str) -> None:
    """Print subscription status, accessible voices, and the auto-selected lumberjack voice."""
    sub = fetch_subscription(api_key)
    if sub is not None:
        used = int(sub.get("character_count", 0))
        limit = int(sub.get("character_limit", 0))
        remaining = max(0, limit - used)
        tier = sub.get("tier", "unknown")
        print(f"Subscription tier: {tier} | Credits remaining: {remaining} / {limit} (used: {used})")
    else:
        print("Subscription info unavailable (API key lacks user_read permission); continuing.")

    voices, from_api = fetch_voices(api_key)
    selected = pick_lumberjack_voice(voices, "auto", from_api=from_api)
    source_label = "Accessible voices" if from_api else "Built-in timber-cutter voice catalog"
    print(f"{source_label} ({len(voices)}):")
    for v in voices:
        score, reasons = score_lumberjack_voice(v)
        labels = v.get("labels") or {}
        label_str = ", ".join(f"{k}={val}" for k, val in labels.items()) if isinstance(labels, dict) else ""
        desc = (v.get("description") or "").strip().replace("\n", " ")
        if len(desc) > 100:
            desc = desc[:97] + "..."
        marker = " *AUTO*" if v.get("voice_id") == selected.get("voice_id") else ""
        print(
            f"- {v.get('name')} ({v.get('voice_id')}) [{v.get('category', 'unknown')}] "
            f"score={score}{marker}"
        )
        if label_str or reasons:
            print(f"    labels: {label_str or '-'} | match: {reasons or '-'}")
        if desc:
            print(f"    desc: {desc}")
    print(f"\nAuto-selected timber-cutter voice: {selected.get('name')} ({selected.get('voice_id')})")


def build_synced_voiceover(
    input_mp4: Path,
    srt_path: Path,
    output_mp4: Path,
    out_srt: Path,
    api_key: str,
    requested_voice: str,
    model_id: str,
    cache_dir: Path,
    dry_run: bool,
    allow_revoice: bool,
) -> None:
    """Synthesize cues, freeze-pad video segments where needed, mux audio, and write updated SRT."""
    if not input_mp4.is_file():
        raise SystemExit(f"Input video not found: {input_mp4}")
    if not srt_path.is_file():
        raise SystemExit(f"Input SRT not found: {srt_path}")

    cues = parse_srt(srt_path)
    total_chars = sum(len(c.spoken_text) for c in cues)

    sub = fetch_subscription(api_key)
    if sub is not None:
        used = int(sub.get("character_count", 0))
        limit = int(sub.get("character_limit", 0))
        remaining = max(0, limit - used)
        print(f"ElevenLabs tier: {sub.get('tier', 'unknown')} | Credits remaining: {remaining} / {limit}")
    else:
        remaining = None

    voices, from_api = fetch_voices(api_key)
    voice = pick_lumberjack_voice(voices, requested_voice, from_api=from_api)
    voice_id = str(voice["voice_id"])
    voice_name = str(voice.get("name", voice_id))
    score, reasons = score_lumberjack_voice(voice)
    print(f"Selected voice: {voice_name} ({voice_id}) [score={score}; {reasons or 'manual'}]")
    print(f"Model: {model_id} | Cues: {len(cues)} | Total spoken characters: {total_chars}")

    if dry_run:
        for c in cues:
            print(f"  {c.index:2d} [{c.start_s:6.2f}..{c.end_s:6.2f}] ({len(c.spoken_text):3d} ch) {c.spoken_text}")
        return

    video_duration, has_audio = ffprobe_media(input_mp4)
    if has_audio and not allow_revoice:
        raise SystemExit(
            f"Input video {input_mp4} already has an audio stream. Pass a silent video or --allow-revoice."
        )
    if remaining is not None and total_chars > remaining and "flash" not in model_id:
        print(
            f"Warning: {total_chars} chars exceeds {remaining} remaining credits; consider --model eleven_flash_v2_5.",
            file=sys.stderr,
        )

    cue_mp3s: list[Path] = []
    audio_durations: list[float] = []
    cache_hits = 0
    for idx, cue in enumerate(cues):
        prev_text = cues[idx - 1].spoken_text if idx > 0 else ""
        next_text = cues[idx + 1].spoken_text if idx + 1 < len(cues) else ""
        if idx == 0 and requested_voice.lower() == "auto" and not from_api:
            last_err: RuntimeError | None = None
            mp3_path: Path | None = None
            hit = False
            for cand in FALLBACK_LUMBERJACK_VOICES:
                cand_id = str(cand["voice_id"])
                cand_name = str(cand.get("name", cand_id))
                try:
                    mp3_path, hit = synthesize_cue(
                        api_key=api_key,
                        voice_id=cand_id,
                        model_id=model_id,
                        text=cue.spoken_text,
                        previous_text=prev_text,
                        next_text=next_text,
                        cache_dir=cache_dir,
                    )
                    if cand_id != voice_id:
                        voice_id = cand_id
                        voice_name = cand_name
                        print(f"Locked working timber-cutter voice: {voice_name} ({voice_id})")
                    break
                except RuntimeError as exc:
                    msg = str(exc)
                    if _is_fatal_tts_error(msg):
                        raise
                    if _is_voice_unavailable_error(msg):
                        print(f"Voice {cand_name} ({cand_id}) unavailable on this account: {msg}")
                        last_err = exc
                        continue
                    raise
            if mp3_path is None:
                raise last_err if last_err is not None else RuntimeError("No fallback voice succeeded.")
        else:
            mp3_path, hit = synthesize_cue(
                api_key=api_key,
                voice_id=voice_id,
                model_id=model_id,
                text=cue.spoken_text,
                previous_text=prev_text,
                next_text=next_text,
                cache_dir=cache_dir,
            )
        if hit:
            cache_hits += 1
        dur, _ = ffprobe_media(mp3_path)
        cue_mp3s.append(mp3_path)
        audio_durations.append(dur)

    print(
        f"Synthesized {len(cues)} cues ({cache_hits} cached, {len(cues) - cache_hits} API calls); "
        f"speech sum={sum(audio_durations):.2f}s"
    )

    n = len(cues)
    seg_starts: list[float] = []
    seg_ends: list[float] = []
    for i in range(n):
        s = 0.0 if i == 0 else seg_ends[i - 1]
        if i < n - 1:
            e = max(s + 0.12, cues[i].end_s - 0.20)
            e = min(e, video_duration - 0.05 * (n - 1 - i))
        else:
            e = min(video_duration, max(cues[i].end_s + 0.60, s + 0.50))
            if video_duration - s > 0.20:
                e = video_duration
        seg_starts.append(s)
        seg_ends.append(e)

    pads: list[float] = []
    new_seg_starts: list[float] = []
    new_seg_ends: list[float] = []
    audio_starts: list[float] = []
    cursor = 0.0
    for i in range(n):
        orig_dur = max(0.08, seg_ends[i] - seg_starts[i])
        lead_in = 0.25 if i == 0 else 0.22
        tail_gap = 0.85 if i == n - 1 else 0.30
        needed = lead_in + audio_durations[i] + tail_gap
        pad = max(0.0, needed - orig_dur)
        final_dur = orig_dur + pad
        pads.append(pad)
        new_seg_starts.append(cursor)
        new_seg_ends.append(cursor + final_dur)
        audio_starts.append(cursor + lead_in)
        cursor += final_dur

    total_duration = cursor
    total_bytes = int(round(total_duration * SAMPLE_RATE)) * CHANNELS * SAMPLE_WIDTH
    pcm_buffer = bytearray(total_bytes)

    last_end_sample = 0
    bytes_per_frame = CHANNELS * SAMPLE_WIDTH
    for i in range(n):
        pcm = decode_to_pcm(cue_mp3s[i])
        start_sample = max(last_end_sample, int(round(audio_starts[i] * SAMPLE_RATE)))
        audio_starts[i] = start_sample / SAMPLE_RATE
        start_byte = start_sample * bytes_per_frame
        end_byte = start_byte + len(pcm)
        if end_byte > len(pcm_buffer):
            pcm_buffer.extend(b"\x00" * (end_byte - len(pcm_buffer)))
        pcm_buffer[start_byte:end_byte] = pcm
        last_end_sample = start_sample + (len(pcm) // bytes_per_frame)

    with tempfile.TemporaryDirectory(prefix="timber-vo-") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        wav_path = tmp_dir / "voiceover.wav"
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(SAMPLE_WIDTH)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm_buffer)

        filter_lines: list[str] = []
        concat_inputs: list[str] = []
        for i in range(n):
            seg_filter = f"[0:v]trim=start={seg_starts[i]:.3f}:end={seg_ends[i]:.3f},setpts=PTS-STARTPTS"
            if pads[i] > 0.02:
                seg_filter += f",tpad=stop_mode=clone:stop_duration={pads[i]:.3f}"
            seg_filter += f"[v{i}];"
            filter_lines.append(seg_filter)
            concat_inputs.append(f"[v{i}]")

        filter_lines.append(
            f"{''.join(concat_inputs)}concat=n={n}:v=1:a=0,fps=25,format=yuv420p[vout];"
        )
        filter_lines.append("[1:a]loudnorm=I=-16:TP=-1.5:LRA=11[aout]")

        filter_script = tmp_dir / "filter.txt"
        filter_script.write_text("\n".join(filter_lines) + "\n", encoding="utf-8")

        tmp_out = tmp_dir / "voiced-demo.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(input_mp4),
            "-i",
            str(wav_path),
            "-filter_complex_script",
            str(filter_script),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            str(CHANNELS),
            "-movflags",
            "+faststart",
            "-shortest",
            str(tmp_out),
        ]
        print(
            f"Muxing synchronized video+audio ({video_duration:.2f}s -> {total_duration:.2f}s across {n} cues)..."
        )
        subprocess.run(cmd, check=True)

        output_mp4.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_out), str(output_mp4))

    srt_blocks: list[str] = []
    for i, cue in enumerate(cues):
        srt_start = new_seg_starts[i]
        srt_end = new_seg_ends[i]
        srt_blocks.append(
            f"{cue.index}\n{format_srt_time(srt_start)} --> {format_srt_time(srt_end)}\n{cue.raw_text}\n"
        )
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    out_srt.write_text("\n".join(srt_blocks), encoding="utf-8")
    print(f"Saved voiced video: {output_mp4}")
    print(f"Saved synced SRT:   {out_srt}")


def parse_args() -> argparse.Namespace:
    demo_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Add a synchronized ElevenLabs timber-cutter voiceover to the demo MP4."
    )
    parser.add_argument(
        "--list-voices",
        action="store_true",
        help="Inspect ElevenLabs quota and voices without generating speech.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show selected voice and normalized spoken cues without calling TTS.",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Use docs/demo/timber-platform-demo.mp4 and .srt as both input and output.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=demo_dir / "timber-platform-demo.mp4",
        help="Path to the silent source demo MP4.",
    )
    parser.add_argument(
        "--srt",
        type=Path,
        default=demo_dir / "timber-platform-demo.srt",
        help="Path to the source SRT file.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=demo_dir / "timber-platform-demo.mp4",
        help="Output path for the voiced MP4.",
    )
    parser.add_argument(
        "--out-srt",
        type=Path,
        default=demo_dir / "timber-platform-demo.srt",
        help="Output path for the re-timed SRT.",
    )
    parser.add_argument(
        "--voice",
        default="auto",
        help="ElevenLabs voice name or voice_id, or 'auto' to pick a rugged timber-cutter voice.",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"ElevenLabs TTS model_id (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(DEFAULT_CACHE_DIR),
        help=f"Directory for cached per-cue MP3 files (default: {DEFAULT_CACHE_DIR}).",
    )
    parser.add_argument(
        "--allow-revoice",
        action="store_true",
        help="Allow processing an input MP4 that already contains an audio stream.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root_dir = Path(__file__).resolve().parents[2]
    api_key = load_api_key(root_dir)

    if args.list_voices:
        print_voices(api_key)
        return 0

    input_mp4 = args.input
    srt_path = args.srt
    output_mp4 = args.output
    out_srt = args.out_srt
    if args.in_place:
        demo_dir = Path(__file__).resolve().parent
        input_mp4 = demo_dir / "timber-platform-demo.mp4"
        srt_path = demo_dir / "timber-platform-demo.srt"
        output_mp4 = input_mp4
        out_srt = srt_path

    build_synced_voiceover(
        input_mp4=input_mp4,
        srt_path=srt_path,
        output_mp4=output_mp4,
        out_srt=out_srt,
        api_key=api_key,
        requested_voice=args.voice,
        model_id=args.model,
        cache_dir=args.cache_dir,
        dry_run=args.dry_run,
        allow_revoice=args.allow_revoice,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
