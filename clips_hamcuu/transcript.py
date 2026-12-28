"""Transcript pipeline: SRT/VTT/TXT parser, 7-tier YouTube fallback, faster-whisper local STT."""

from __future__ import annotations

import html
import json
import logging
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

import requests

from clips_hamcuu.config import (
    HF_CACHE_DIR,
    apply_windows_compat_patches,
    configure_cache_env,
    get_effective_cookies_path,
    get_proxy_url,
    get_supadata_keys,
    redact_secret_text,
)
from clips_hamcuu.ingest import download_url_audio, extract_audio_wav, resolve_source_info
from clips_hamcuu.schemas import (
    DecomposeOptions,
    HeatmapPoint,
    SourceContext,
    TranscriptLine,
    WordTimestamp,
)
from clips_hamcuu.utils import atomic_write_json, parse_time_seconds


def resolve_analysis_range(
    source_duration: float,
    range_start: str | float | None,
    range_end: str | float | None,
    default_seconds: int = 900,
    max_seconds: int = 1800,
) -> tuple[float, float]:
    start = parse_time_seconds(range_start) if range_start is not None else 0.0
    end = parse_time_seconds(range_end) if range_end is not None else min(float(source_duration), start + default_seconds)
    if end <= start:
        raise ValueError("Analysis range end must be after start")
    if end - start > max_seconds:
        raise ValueError(f"Analysis range exceeds maximum of {max_seconds} seconds")
    if range_end is not None and end > source_duration:
        raise ValueError(f"Analysis range end exceeds source duration ({source_duration:g} seconds)")
    return round(start, 3), round(min(end, float(source_duration)), 3)




apply_windows_compat_patches()

logger = logging.getLogger("clips-hamcuu.transcript")

PRIORITY_LANGS = ["id", "en", "es", "pt", "fr", "de", "ja", "ko", "zh-Hans", "zh-Hant", "ar", "hi", "ru"]


def _parse_time_str(time_str: str) -> float:
    cleaned = time_str.strip().replace(",", ".")
    ms = 0.0
    if "." in cleaned:
        whole, frac = cleaned.split(".", 1)
        cleaned = whole
        try:
            ms = float("0." + re.sub(r"[^0-9]", "", frac))
        except ValueError:
            ms = 0.0
    parts = cleaned.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]) + ms
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1]) + ms
        if len(parts) == 1:
            return float(parts[0]) + ms
    except ValueError:
        return 0.0
    return 0.0


def _clean_cue_text(text: str) -> str:
    no_tags = re.sub(r"<[^>]+>", "", text)
    return html.unescape(no_tags.replace("\n", " ")).strip()


def parse_subtitle_text(content: str, default_duration: float = 0.0) -> list[TranscriptLine]:
    """Parse SRT, WebVTT, timestamped lines ([MM:SS] text), or plain text into TranscriptLine list."""
    text = (content or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    # Strip WebVTT header & NOTE/STYLE blocks if present
    if text.startswith("WEBVTT"):
        text = re.sub(r"^WEBVTT[^\n]*\n+", "", text, count=1)
        text = re.sub(r"(?:^|\n)(?:NOTE|STYLE|REGION)[^\n]*(?:\n[^\n]+)*\n*", "\n", text).strip()

    # 1. SRT / VTT cue blocks
    cue_pattern = re.compile(
        r"(?:^\d+\s*\n)?(\d{1,2}:\d{2}:\d{2}[,.]\d{3}|\d{1,2}:\d{2}[,.]\d{3})\s*-->\s*"
        r"(\d{1,2}:\d{2}:\d{2}[,.]\d{3}|\d{1,2}:\d{2}[,.]\d{3})[^\n]*\n(.*?)(?=\n\s*\n|\n\d+\s*\n|\Z)",
        re.DOTALL | re.MULTILINE,
    )
    matches = cue_pattern.findall(text)
    if matches:
        lines: list[TranscriptLine] = []
        for s_str, e_str, body in matches:
            start = _parse_time_str(s_str)
            end = max(start + 0.1, _parse_time_str(e_str))
            cleaned = _clean_cue_text(body)
            if cleaned:
                lines.append(TranscriptLine(start=round(start, 3), end=round(end, 3), text=cleaned))
        if lines:
            return lines

    # 2. Timestamped lines
    range_re = re.compile(
        r"^[\[\(]?(\d{1,2}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?)\s*(?:-|-->|\s)\s*"
        r"(\d{1,2}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?)[\]\)]?\s*(.+)$"
    )
    single_re = re.compile(r"^[\[\(]?(\d{1,2}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?)[\]\)]?\s*(.+)$")
    ts_lines: list[dict[str, Any]] = []
    for raw in text.split("\n"):
        ln = raw.strip()
        if not ln:
            continue
        m_r = range_re.match(ln)
        if m_r:
            s_str, e_str, body = m_r.groups()
            s = _parse_time_str(s_str)
            e = max(s + 0.1, _parse_time_str(e_str))
            ts_lines.append({"start": s, "end": e, "text": _clean_cue_text(body)})
            continue
        m_s = single_re.match(ln)
        if m_s:
            s_str, body = m_s.groups()
            s = _parse_time_str(s_str)
            ts_lines.append({"start": s, "end": None, "text": _clean_cue_text(body)})

    if ts_lines:
        out: list[TranscriptLine] = []
        for idx, item in enumerate(ts_lines):
            start = item["start"]
            end = item["end"]
            if end is None:
                if idx < len(ts_lines) - 1:
                    end = max(start + 0.5, ts_lines[idx + 1]["start"])
                else:
                    end = start + 3.0
            if item["text"]:
                out.append(TranscriptLine(start=round(start, 3), end=round(end, 3), text=item["text"]))
        if out:
            return out

    # 3. Plain text fallback distributed evenly across duration
    total_dur = default_duration if default_duration > 0 else 60.0
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    if not sentences:
        return []
    step = total_dur / len(sentences)
    return [
        TranscriptLine(
            start=round(i * step, 3),
            end=round((i + 1) * step, 3),
            text=_clean_cue_text(sent),
        )
        for i, sent in enumerate(sentences)
    ]


def get_average_heatmap_value(start: float, end: float, heatmap: list[HeatmapPoint]) -> float:
    if not heatmap:
        return 0.0
    overlaps = [pt.value for pt in heatmap if max(start, pt.start_time) < min(end, pt.end_time)]
    if overlaps:
        return round(sum(overlaps) / len(overlaps), 4)
    mid = (start + end) / 2.0
    closest = min(heatmap, key=lambda pt: abs(((pt.start_time + pt.end_time) / 2.0) - mid))
    return round(closest.value, 4)


def attach_engagement_scores(lines: list[TranscriptLine], heatmap: list[HeatmapPoint]) -> list[TranscriptLine]:
    if not heatmap:
        return lines
    return [
        ln.model_copy(update={"engagement": get_average_heatmap_value(ln.start, ln.end, heatmap)})
        for ln in lines
    ]


def _normalize_raw_transcript(raw_items: Any) -> list[TranscriptLine]:
    out: list[TranscriptLine] = []
    if not raw_items:
        return out
    for item in raw_items:
        if hasattr(item, "text") and hasattr(item, "start"):
            text = html.unescape(str(item.text)).replace("\n", " ").strip()
            start = float(item.start)
            dur = float(getattr(item, "duration", 0.0) or 0.0)
        elif isinstance(item, dict):
            text = html.unescape(str(item.get("text") or "")).replace("\n", " ").strip()
            start = float(item.get("start") if "start" in item else item.get("offset", 0.0) / 1000.0)
            if "duration" in item:
                dur = float(item.get("duration") or 0.0)
            elif "end" in item:
                dur = max(0.1, float(item.get("end") or 0.0) - start)
            else:
                dur = 2.0
        else:
            continue
        if text:
            out.append(TranscriptLine(start=round(start, 3), end=round(start + max(0.1, dur), 3), text=text))
    return out


def _fetch_supadata(video_id: str, history: list[str]) -> list[TranscriptLine]:
    keys = get_supadata_keys()
    if not keys:
        history.append("Tier 1 (Supadata): not configured")
        return []
    url = f"https://api.supadata.ai/v1/youtube/transcript?videoId={video_id}"
    for idx, key in enumerate(keys, start=1):
        try:
            r = requests.get(url, headers={"x-api-key": key}, timeout=20)
            if r.status_code == 200:
                payload = r.json()
                content = payload.get("content") or []
                lines = _normalize_raw_transcript(content)
                if lines:
                    return lines
            history.append(f"Tier 1 (Supadata key #{idx}): HTTP {r.status_code}")
        except Exception as exc:
            history.append(f"Tier 1 (Supadata key #{idx}): {redact_secret_text(str(exc)[:120])}")
    return []


def _fetch_cli_subprocess(video_id: str, proxy_url: str | None = None, timeout: int = 20) -> list[TranscriptLine]:
    cmd = [sys.executable, "-m", "youtube_transcript_api", video_id, "--languages", *PRIORITY_LANGS, "--format", "json"]
    if proxy_url:
        cmd.extend(["--http-proxy", proxy_url, "--https-proxy", proxy_url])
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0 or not res.stdout.strip():
        return []
    data = json.loads(res.stdout)
    # CLI may return [[{...}]] or [{...}]
    if isinstance(data, list) and data and isinstance(data[0], list):
        data = data[0]
    return _normalize_raw_transcript(data)


def _fetch_ytdlp_captions(video_id: str, proxy: str | None = None, cookies: str | None = None) -> list[TranscriptLine]:
    import yt_dlp

    ydl_opts: dict[str, Any] = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "nocheckcertificate": True,
        "socket_timeout": 12,
        "extractor_args": {"youtube": {"player_client": ["default", "web_embedded", "ios"]}},
    }
    if proxy:
        ydl_opts["proxy"] = proxy
    eff_cookies = get_effective_cookies_path(cookies)
    if eff_cookies:
        ydl_opts["cookiefile"] = str(eff_cookies)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    if not info:
        return []
    subtitles = info.get("subtitles") or {}
    auto_subtitles = info.get("automatic_captions") or {}
    for lang_dict in (subtitles, auto_subtitles):
        langs = [l for l in PRIORITY_LANGS if l in lang_dict] + [l for l in lang_dict if l not in PRIORITY_LANGS]
        for lang in langs:
            formats = lang_dict.get(lang) or []
            json3_url = next((f.get("url") for f in formats if f.get("ext") == "json3" and f.get("url")), None)
            if not json3_url:
                continue
            proxies = {"http": proxy, "https": proxy} if proxy else None
            try:
                r = requests.get(json3_url, proxies=proxies, timeout=10)
                if r.status_code != 200:
                    continue
                result: list[TranscriptLine] = []
                for ev in r.json().get("events") or []:
                    text = "".join(s.get("utf8", "") for s in (ev.get("segs") or [])).strip()
                    if text:
                        start = float(ev.get("tStartMs", 0)) / 1000.0
                        dur = float(ev.get("dDurationMs", 0)) / 1000.0
                        result.append(TranscriptLine(start=round(start, 3), end=round(start + max(0.1, dur), 3), text=text))
                if result:
                    return result
            except Exception:
                continue
    return []


def fetch_youtube_transcript_7tier(
    video_id: str,
    proxy: str | None = None,
    cookies: str | None = None,
    on_progress: Callable[[str, str, int], None] | None = None,
) -> tuple[list[TranscriptLine], str]:
    """7-tier YouTube transcript fallback ported from Cheat Clip PRO (without FastAPI dependency)."""
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api.proxies import GenericProxyConfig

    def notify(stage: str, detail: str, pct: int) -> None:
        if on_progress:
            try:
                on_progress(stage, detail, pct)
            except Exception:
                pass

    history: list[str] = []
    proxy_url = get_proxy_url(proxy)

    # Tier 1: Supadata
    notify("transcript_tier_1", "Trying Supadata API...", 20)
    lines = _fetch_supadata(video_id, history)
    if lines:
        return lines, "supadata"

    # Tier 2-4: Proxy
    if proxy_url:
        proxy_cfg = GenericProxyConfig(http_url=proxy_url, https_url=proxy_url)
        notify("transcript_tier_2", "Trying YouTubeTranscriptApi via proxy...", 30)
        try:
            api = YouTubeTranscriptApi(proxy_config=proxy_cfg)
            data = api.fetch(video_id, languages=PRIORITY_LANGS)
            lines = _normalize_raw_transcript(data)
            if lines:
                return lines, "youtube_transcript_api_proxy"
        except Exception as exc:
            history.append(f"Tier 2 (Proxy API): {type(exc).__name__}")

        notify("transcript_tier_3", "Trying CLI subprocess via proxy...", 35)
        try:
            lines = _fetch_cli_subprocess(video_id, proxy_url=proxy_url)
            if lines:
                return lines, "youtube_transcript_cli_proxy"
        except Exception as exc:
            history.append(f"Tier 3 (Proxy CLI): {type(exc).__name__}")

        notify("transcript_tier_4", "Trying yt-dlp captions via proxy...", 40)
        try:
            lines = _fetch_ytdlp_captions(video_id, proxy=proxy_url, cookies=cookies)
            if lines:
                return lines, "yt_dlp_proxy"
        except Exception as exc:
            history.append(f"Tier 4 (Proxy yt-dlp): {type(exc).__name__}")

    # Tier 5-7: Direct
    notify("transcript_tier_5", "Trying direct YouTubeTranscriptApi...", 45)
    try:
        direct_api = YouTubeTranscriptApi()
        try:
            lines = _normalize_raw_transcript(direct_api.fetch(video_id, languages=PRIORITY_LANGS))
            if lines:
                return lines, "youtube_transcript_api"
        except Exception:
            pass
        all_t = list(direct_api.list(video_id))
        manual = [t for t in all_t if not getattr(t, "is_generated", False)]
        generated = [t for t in all_t if getattr(t, "is_generated", False)]
        for t in manual + generated:
            try:
                lines = _normalize_raw_transcript(t.fetch())
                if lines:
                    return lines, "youtube_transcript_api"
            except Exception:
                continue
        for t in all_t:
            if getattr(t, "is_translatable", False):
                for target_lang in ("id", "en"):
                    try:
                        lines = _normalize_raw_transcript(t.translate(target_lang).fetch())
                        if lines:
                            return lines, "youtube_transcript_api"
                    except Exception:
                        continue
        history.append("Tier 5 (Direct API): no accessible track")
    except Exception as exc:
        history.append(f"Tier 5 (Direct API): {type(exc).__name__}")

    notify("transcript_tier_6", "Trying direct CLI subprocess...", 50)
    try:
        lines = _fetch_cli_subprocess(video_id, proxy_url=None, timeout=15)
        if lines:
            return lines, "youtube_transcript_cli"
    except Exception as exc:
        history.append(f"Tier 6 (Direct CLI): {type(exc).__name__}")

    notify("transcript_tier_7", "Trying direct yt-dlp captions...", 55)
    try:
        lines = _fetch_ytdlp_captions(video_id, proxy=None, cookies=cookies)
        if lines:
            return lines, "yt_dlp"
        history.append("Tier 7 (Direct yt-dlp): no subtitle streams")
    except Exception as exc:
        history.append(f"Tier 7 (Direct yt-dlp): {type(exc).__name__}")

    raise RuntimeError(f"Failed to retrieve YouTube transcript for '{video_id}': " + "; ".join(history))


def transcribe_audio_faster_whisper(
    audio_path: Path,
    model_name: str = "base",
    language: str | None = None,
    time_offset: float = 0.0,
) -> tuple[list[TranscriptLine], list[WordTimestamp]]:
    """Transcribe audio with faster-whisper (CPU int8, cache redirected to drive D:)."""
    configure_cache_env()
    from faster_whisper import WhisperModel

    lang_arg = None if (not language or language.lower() == "auto") else language.lower()
    model = WhisperModel(
        model_name,
        device="cpu",
        compute_type="int8",
        download_root=str(HF_CACHE_DIR / "whisper"),
    )
    segments, _info = model.transcribe(
        str(audio_path),
        language=lang_arg,
        word_timestamps=True,
        vad_filter=True,
    )
    lines: list[TranscriptLine] = []
    words: list[WordTimestamp] = []
    for seg in segments:
        seg_text = (seg.text or "").strip()
        if seg_text:
            lines.append(
                TranscriptLine(
                    start=round(float(seg.start) + time_offset, 3),
                    end=round(float(seg.end) + time_offset, 3),
                    text=seg_text,
                )
            )
        for w in getattr(seg, "words", None) or []:
            token = (w.word or "").strip()
            if token:
                words.append(
                    WordTimestamp(
                        word=token,
                        start=round(float(w.start) + time_offset, 3),
                        end=round(float(w.end) + time_offset, 3),
                    )
                )
    return lines, words


def _filter_lines_by_range(
    lines: list[TranscriptLine],
    range_start: float | None,
    range_end: float | None,
) -> list[TranscriptLine]:
    if range_start is None and range_end is None:
        return lines
    lo = range_start if range_start is not None else 0.0
    hi = range_end if range_end is not None else float("inf")
    return [ln for ln in lines if ln.end >= lo and ln.start <= hi]


def decompose_source(
    source: str,
    job_id: str,
    job_dir: Path,
    options: DecomposeOptions,
    on_progress: Callable[[str, str, int], None] | None = None,
) -> tuple[SourceContext, list[WordTimestamp], Path | None]:
    """Build SourceContext (+ optional word_cache.json) for URL or local video."""
    def notify(stage: str, detail: str, pct: int) -> None:
        if on_progress:
            try:
                on_progress(stage, detail, pct)
            except Exception:
                pass

    notify("probe_source", "Inspecting source metadata...", 10)
    src_info, heatmap = resolve_source_info(source, proxy=options.proxy, cookies=options.cookies_path)
    range_start, range_end = resolve_analysis_range(
        src_info.duration_seconds, options.range_start, options.range_end,
        default_seconds=900, max_seconds=1800,
    )
    options = options.model_copy(update={"range_start": range_start, "range_end": range_end, "max_whisper_seconds": 1800})

    tmp_dir = job_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    lines: list[TranscriptLine] = []
    words: list[WordTimestamp] = []
    transcript_source = "unknown"

    # Effective duration window for Whisper safety cap
    eff_start = max(0.0, options.range_start or 0.0)
    eff_end = options.range_end if (options.range_end and options.range_end > eff_start) else src_info.duration_seconds
    whisper_window = max(0.0, eff_end - eff_start) if eff_end > 0 else src_info.duration_seconds

    def _check_whisper_cap() -> None:
        if options.max_whisper_seconds > 0 and whisper_window > options.max_whisper_seconds:
            raise ValueError(
                f"whisper_duration_limit: audio duration ({whisper_window:.0f}s) exceeds "
                f"--max-whisper-seconds ({options.max_whisper_seconds}s). "
                "Supply --subtitles, narrow with --range-start/--range-end, or pass --max-whisper-seconds 0."
            )

    if options.subtitles_path and not options.force_whisper:
        sub_p = Path(options.subtitles_path)
        if not sub_p.is_file():
            raise FileNotFoundError(f"Subtitle file not found: {sub_p}")
        lines = parse_subtitle_text(sub_p.read_text(encoding="utf-8", errors="replace"), src_info.duration_seconds)
        transcript_source = f"manual_{sub_p.suffix.lstrip('.').lower() or 'txt'}"
    elif src_info.type == "local":
        if not src_info.has_audio:
            raise ValueError("no_audio_and_no_subtitles: local video has no audio track and no --subtitles file was given.")
        _check_whisper_cap()
        notify("extract_audio", "Extracting 16kHz mono WAV for faster-whisper...", 25)
        wav_path = extract_audio_wav(
            Path(src_info.canonical_path_or_url),
            tmp_dir / "source_audio_16k.wav",
            range_start=options.range_start,
            range_end=options.range_end,
        )
        notify("transcribe_whisper", f"Transcribing with faster-whisper ({options.whisper_model})...", 45)
        lines, words = transcribe_audio_faster_whisper(
            wav_path,
            model_name=options.whisper_model,
            language=options.language,
            time_offset=eff_start,
        )
        transcript_source = f"faster_whisper_{options.whisper_model}"
    else:
        # YouTube / URL path
        if not options.force_whisper:
            try:
                lines, transcript_source = fetch_youtube_transcript_7tier(
                    src_info.video_id,
                    proxy=options.proxy,
                    cookies=options.cookies_path,
                    on_progress=on_progress,
                )
            except Exception as yt_err:
                if not options.whisper_fallback:
                    raise
                logger.warning("YouTube transcript tiers failed (%s); falling back to faster-whisper.", yt_err)
        if not lines:
            _check_whisper_cap()
            notify("download_audio", "Downloading audio track for faster-whisper...", 55)
            raw_audio = download_url_audio(src_info.canonical_path_or_url, tmp_dir / "source_audio.m4a", cookies=options.cookies_path)
            wav_path = extract_audio_wav(raw_audio, tmp_dir / "source_audio_16k.wav", range_start=options.range_start, range_end=options.range_end)
            notify("transcribe_whisper", f"Transcribing audio with faster-whisper ({options.whisper_model})...", 65)
            lines, words = transcribe_audio_faster_whisper(
                wav_path,
                model_name=options.whisper_model,
                language=options.language,
                time_offset=eff_start,
            )
            transcript_source = f"faster_whisper_{options.whisper_model}"

    lines = _filter_lines_by_range(lines, options.range_start, options.range_end)
    lines = attach_engagement_scores(lines, heatmap)

    word_cache_path: Path | None = None
    if words:
        word_cache_path = job_dir / "word_cache.json"
        atomic_write_json(word_cache_path, [w.model_dump() for w in words])

    context = SourceContext(
        job_id=job_id,
        source=src_info,
        options=options,
        heatmap=heatmap,
        transcript_source=transcript_source,
        transcript=lines,
        word_cache_path=str(word_cache_path) if word_cache_path else None,
    )
    atomic_write_json(job_dir / "source_context.json", context.model_dump())
    notify("decompose_done", f"Prepared {len(lines)} transcript lines ({transcript_source}).", 100)
    return context, words, word_cache_path
