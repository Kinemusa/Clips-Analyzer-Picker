"""Shared utilities: atomic IO, URL/ID parsing, slugify, formatting, and ffprobe."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"


def parse_time_seconds(value: str | float | int) -> float:
    """Parse seconds or HH:MM:SS[.mmm]/MM:SS[.mmm] into seconds."""
    if isinstance(value, (int, float)):
        result = float(value)
    else:
        parts = str(value).strip().split(":")
        try:
            if len(parts) == 3:
                result = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
            elif len(parts) == 2:
                result = int(parts[0]) * 60 + float(parts[1])
            elif len(parts) == 1:
                result = float(parts[0])
            else:
                raise ValueError
        except ValueError as exc:
            raise ValueError(f"Invalid time value: {value!r}") from exc
    if result < 0:
        raise ValueError("Time value cannot be negative")
    return result


def format_timecode(seconds: float) -> str:
    total_ms = round(max(0.0, float(seconds)) * 1000)
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{milliseconds:03d}"


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def generate_job_id() -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = secrets.token_hex(2)
    return f"{stamp}_{suffix}"


def slugify(text: str, max_len: int = 40) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").strip().lower()).strip("-")
    if not cleaned:
        return "clip"
    return cleaned[:max_len].strip("-") or "clip"


def atomic_write_text(path: Path, text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, path)
    return path


def atomic_write_json(path: Path, data: Any) -> Path:
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    return atomic_write_text(path, payload)


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def is_url(source: str) -> bool:
    s = (source or "").strip().lower()
    return s.startswith("http://") or s.startswith("https://")


def extract_youtube_id(url: str) -> str | None:
    """Extract 11-character YouTube video ID from URL or bare ID; return None for local paths."""
    if not url:
        return None
    trimmed = url.strip()
    if re.match(r"^[a-zA-Z0-9_-]{11}$", trimmed):
        return trimmed
    # Local Windows/POSIX paths are never YouTube URLs
    if re.match(r"^[a-zA-Z]:[\\/]", trimmed) or trimmed.startswith("\\\\") or Path(trimmed).exists():
        return None

    patterns = [
        r"(?:[?&]v=)([a-zA-Z0-9_-]{11})",
        r"(?:youtu\.be/|(?:www\.|m\.)?youtube(?:-nocookie)?\.com/(?:embed|v|shorts|live)/)([a-zA-Z0-9_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, trimmed)
        if match:
            return match.group(1)
    return None


def make_local_video_id(path: Path) -> str:
    digest = hashlib.sha1(str(path.resolve()).lower().encode("utf-8")).hexdigest()[:10]
    return f"local_{digest}"


def format_section_time(seconds: float) -> str:
    total_seconds = max(0.0, float(seconds))
    h = int(total_seconds // 3600)
    m = int((total_seconds % 3600) // 60)
    s = int(total_seconds % 60)
    cs = int(round((total_seconds - int(total_seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h:02d}:{m:02d}:{s:02d}.{cs:02d}"


def format_mmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in ("0/0", "0"):
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            den_f = float(den)
            return round(float(num) / den_f, 3) if den_f > 0 else 30.0
        except ValueError:
            return 30.0
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return 30.0


def probe_media(path: Path) -> dict[str, Any]:
    """Run ffprobe on a local media file and return normalized metadata."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe_missing: ffprobe is not installed or not on PATH.")
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Media file not found: {target}")

    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {target}: {res.stderr.strip()[:400]}")

    data = json.loads(res.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = 0.0
    for candidate in (
        fmt.get("duration"),
        video_stream.get("duration") if video_stream else None,
        audio_stream.get("duration") if audio_stream else None,
    ):
        if candidate is not None:
            try:
                duration = float(candidate)
                if duration > 0:
                    break
            except (TypeError, ValueError):
                pass

    return {
        "duration_seconds": round(duration, 3),
        "width": int(video_stream.get("width", 0)) if video_stream else 0,
        "height": int(video_stream.get("height", 0)) if video_stream else 0,
        "fps": _parse_fps(video_stream.get("r_frame_rate") or video_stream.get("avg_frame_rate")) if video_stream else 30.0,
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
        "file_size_bytes": int(fmt.get("size") or target.stat().st_size),
    }
