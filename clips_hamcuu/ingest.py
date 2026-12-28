"""Source ingest: URL metadata/heatmap/download (yt-dlp) and local video slicing (ffmpeg)."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

from clips_hamcuu.config import apply_windows_compat_patches, get_effective_cookies_path
from clips_hamcuu.schemas import HeatmapPoint, SourceInfo
from clips_hamcuu.utils import (
    extract_youtube_id,
    format_section_time,
    is_url,
    make_local_video_id,
    probe_media,
)

apply_windows_compat_patches()

logger = logging.getLogger("clips-hamcuu.ingest")


def _require_tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name}_missing: '{name}' is not installed or not on PATH.")
    return found


def get_yt_dlp_base_cmd(include_cookies: bool = True, cookies_override: str | None = None) -> list[str]:
    if shutil.which("yt-dlp"):
        cmd = ["yt-dlp"]
    else:
        cmd = [sys.executable, "-m", "yt_dlp"]

    if shutil.which("deno"):
        cmd.extend(["--js-runtimes", "deno"])
    elif shutil.which("node"):
        cmd.extend(["--js-runtimes", "node"])

    cmd.extend(["--extractor-args", "youtube:player_client=default,web_embedded,ios", "--force-ipv4"])

    if include_cookies:
        eff = get_effective_cookies_path(cookies_override)
        if eff:
            logger.info("Using YouTube cookies from: %s", eff)
            cmd.extend(["--cookies", str(eff)])
    return cmd


def fetch_url_metadata(
    url: str,
    proxy: str | None = None,
    cookies: str | None = None,
) -> tuple[SourceInfo, list[HeatmapPoint]]:
    import yt_dlp

    video_id = extract_youtube_id(url) or "url_source"
    canonical_url = f"https://www.youtube.com/watch?v={video_id}" if "youtu" in url.lower() else url.strip()

    ydl_opts: dict = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "nocheckcertificate": True,
        "socket_timeout": 20,
        "extractor_args": {"youtube": {"player_client": ["default", "web_embedded", "ios"]}},
    }
    if proxy:
        ydl_opts["proxy"] = proxy
    eff_cookies = get_effective_cookies_path(cookies)
    if eff_cookies:
        ydl_opts["cookiefile"] = str(eff_cookies)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(canonical_url, download=False)

    if not info:
        raise RuntimeError(f"Could not fetch metadata for URL: {canonical_url}")

    heatmap: list[HeatmapPoint] = []
    for pt in info.get("heatmap") or []:
        try:
            heatmap.append(
                HeatmapPoint(
                    start_time=float(pt.get("start_time", 0.0)),
                    end_time=float(pt.get("end_time", 0.0)),
                    value=float(pt.get("value", 0.0)),
                )
            )
        except (TypeError, ValueError):
            continue

    source = SourceInfo(
        type="url",
        input=url,
        canonical_path_or_url=canonical_url,
        video_id=str(info.get("id") or video_id),
        title=str(info.get("title") or video_id),
        channel=str(info.get("uploader") or info.get("channel") or ""),
        duration_seconds=float(info.get("duration") or 0.0),
        width=int(info.get("width") or 0),
        height=int(info.get("height") or 0),
        fps=float(info.get("fps") or 30.0),
        has_audio=True,
    )
    return source, heatmap


def resolve_source_info(
    source: str,
    proxy: str | None = None,
    cookies: str | None = None,
) -> tuple[SourceInfo, list[HeatmapPoint]]:
    raw = source.strip()
    if is_url(raw):
        return fetch_url_metadata(raw, proxy=proxy, cookies=cookies)

    # Bare 11-char YouTube ID when not an existing local file
    local_path = Path(raw)
    if not local_path.exists() and extract_youtube_id(raw) == raw:
        return fetch_url_metadata(f"https://www.youtube.com/watch?v={raw}", proxy=proxy, cookies=cookies)

    if not local_path.is_file():
        raise FileNotFoundError(f"Local video file not found: {local_path}")

    meta = probe_media(local_path)
    info = SourceInfo(
        type="local",
        input=raw,
        canonical_path_or_url=str(local_path.resolve()),
        video_id=make_local_video_id(local_path),
        title=local_path.stem,
        channel="",
        duration_seconds=meta["duration_seconds"],
        width=meta["width"],
        height=meta["height"],
        fps=meta["fps"],
        has_audio=meta["has_audio"],
    )
    return info, []


def download_url_segment(
    url: str,
    start_time: float,
    end_time: float,
    out_path: Path,
    cookies: str | None = None,
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink(missing_ok=True)

    clean_url = url.strip()
    clip_duration = max(1.0, end_time - start_time)
    timeout_sec = max(300, int(clip_duration * 5) + 120)
    t_start_fmt = format_section_time(start_time)
    t_end_fmt = format_section_time(end_time)

    has_cookies = get_effective_cookies_path(cookies) is not None
    attempts = [True, False] if has_cookies else [False]
    last_err = "unknown"

    for use_cookies in attempts:
        base_cmd = get_yt_dlp_base_cmd(include_cookies=use_cookies, cookies_override=cookies)
        cmd = [
            *base_cmd,
            "--download-sections",
            f"*{t_start_fmt}-{t_end_fmt}",
            "--force-keyframes-at-cuts",
            "-f",
            "bestvideo[height<=1080]+bestaudio/best[height<=1080]/bestvideo+bestaudio/best",
            "-N",
            "4",
            "--fragment-retries",
            "10",
            "--retries",
            "10",
            "--file-access-retries",
            "5",
            "-o",
            str(out_path),
            "--merge-output-format",
            "mp4",
            "--no-warnings",
            clean_url,
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
            if out_path.exists() and out_path.stat().st_size > 10000:
                return out_path
            last_err = (res.stderr or res.stdout or "empty output")[:400]
        except Exception as exc:
            last_err = str(exc)

        # Fallback: extract direct stream URLs and trim with ffmpeg
        try:
            ffmpeg = _require_tool("ffmpeg")
            url_cmd = [
                *base_cmd,
                "-g",
                "-f",
                "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
                "--no-warnings",
                clean_url,
            ]
            url_res = subprocess.run(url_cmd, capture_output=True, text=True, timeout=90)
            stream_urls = [ln.strip() for ln in (url_res.stdout or "").splitlines() if ln.strip().startswith("http")]
            if stream_urls:
                ff_cmd = [ffmpeg, "-y", "-ss", f"{start_time:.3f}", "-i", stream_urls[0]]
                if len(stream_urls) > 1:
                    ff_cmd.extend(["-ss", f"{start_time:.3f}", "-i", stream_urls[1]])
                ff_cmd.extend(
                    [
                        "-t",
                        f"{clip_duration:.3f}",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "20",
                        "-c:a",
                        "aac",
                        "-movflags",
                        "+faststart",
                        str(out_path),
                    ]
                )
                subprocess.run(ff_cmd, capture_output=True, text=True, timeout=timeout_sec)
                if out_path.exists() and out_path.stat().st_size > 10000:
                    return out_path
        except Exception as exc:
            last_err = f"{last_err} | fallback: {exc}"

    raise RuntimeError(f"Failed to download segment {t_start_fmt}-{t_end_fmt} from {clean_url}: {last_err}")


def download_url_full(url: str, out_path: Path, cookies: str | None = None) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists() and out_path.stat().st_size > 10000:
        return out_path

    has_cookies = get_effective_cookies_path(cookies) is not None
    attempts = [True, False] if has_cookies else [False]
    last_err = "unknown"
    for use_cookies in attempts:
        base_cmd = get_yt_dlp_base_cmd(include_cookies=use_cookies, cookies_override=cookies)
        cmd = [
            *base_cmd,
            "-f",
            "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "-N",
            "4",
            "--retries",
            "10",
            "--fragment-retries",
            "10",
            "--merge-output-format",
            "mp4",
            "-o",
            str(out_path),
            "--no-warnings",
            url.strip(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if out_path.exists() and out_path.stat().st_size > 10000:
            return out_path
        last_err = (res.stderr or res.stdout or "empty output")[:400]
    raise RuntimeError(f"Failed to download full video from {url}: {last_err}")


def download_url_audio(url: str, out_path: Path, cookies: str | None = None) -> Path:
    """Download audio-only track for faster-whisper fallback when YouTube has no subtitles."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base_cmd = get_yt_dlp_base_cmd(include_cookies=True, cookies_override=cookies)
    cmd = [
        *base_cmd,
        "-f",
        "bestaudio/best",
        "--no-playlist",
        "--no-warnings",
        "-o",
        str(out_path),
        url.strip(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 1000:
        raise RuntimeError(f"Failed to download audio from {url}: {(res.stderr or res.stdout)[:400]}")
    return out_path


def slice_local_video(input_path: Path, start_time: float, end_time: float, out_path: Path) -> Path:
    """Frame-accurate local video cut with fast libx264 re-encode to avoid black/stalled head frames."""
    ffmpeg = _require_tool("ffmpeg")
    src = Path(input_path)
    if not src.is_file():
        raise FileNotFoundError(f"Local video file not found: {src}")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    duration = max(0.5, end_time - start_time)

    cmd = [
        ffmpeg,
        "-y",
        "-ss",
        f"{max(0.0, start_time):.3f}",
        "-i",
        str(src),
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 1000:
        raise RuntimeError(f"ffmpeg local slice failed: {res.stderr.strip()[:400]}")
    return out_path


def extract_audio_wav(
    input_path: Path,
    out_wav: Path,
    range_start: float | None = None,
    range_end: float | None = None,
) -> Path:
    """Extract lightweight mono 16kHz WAV for RAM-efficient CPU faster-whisper transcription."""
    ffmpeg = _require_tool("ffmpeg")
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-y"]
    if range_start is not None and range_start > 0:
        cmd.extend(["-ss", f"{range_start:.3f}"])
    cmd.extend(["-i", str(input_path)])
    if range_end is not None and range_end > 0:
        start_val = max(0.0, range_start or 0.0)
        if range_end > start_val:
            cmd.extend(["-t", f"{range_end - start_val:.3f}"])
    cmd.extend(["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav)])
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if res.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size < 100:
        raise RuntimeError(f"Audio extraction failed: {res.stderr.strip()[:400]}")
    return out_wav
