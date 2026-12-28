"""Vertical 1080x1920 FFmpeg renderer and per-clip HyperFrames JSON export."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import cv2

from clips_hamcuu.config import FONTS_DIR, PROJECT_ROOT
from clips_hamcuu.hyperframes import build_hyperframes_batch_rows, build_hyperframes_block, write_clip_words_json
from clips_hamcuu.ingest import download_url_segment, slice_local_video
from clips_hamcuu.schemas import (
    AnalysisResult,
    ClipCandidate,
    ClipRenderItem,
    Manifest,
    SourceContext,
    TranscriptLine,
    WordTimestamp,
)
from clips_hamcuu.transcript import transcribe_audio_faster_whisper
from clips_hamcuu.utils import atomic_write_json, now_iso, probe_media, slugify

logger = logging.getLogger("clips-hamcuu.renderer")


@dataclass
class RenderOptions:
    output_dir: str | None = None
    aspect_ratio: str = "9:16"
    resolution: str = "1080x1920"
    caption_style: str = "clean"
    font_family: str = "Montserrat"
    hwaccel: str = "auto"
    clean_for_hyperframes: bool = False
    keep_temp: bool = False
    whisper_model: str = "base"
    language: str = "auto"
    source_path: str | None = None
    cookies_path: str | None = None
    clip_indices: list[int] | None = None


def _ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if not found:
        raise RuntimeError("ffmpeg_missing: ffmpeg is not installed or not on PATH.")
    return found


def detect_hardware_support() -> dict[str, Any]:
    ffmpeg = _ffmpeg()
    res = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20)
    txt = (res.stdout or "") + (res.stderr or "")
    encoders = [name for name in ("h264_nvenc", "hevc_nvenc", "h264_qsv", "h264_amf", "libx264") if name in txt]
    nvenc_works = False
    if "h264_nvenc" in encoders:
        test_cmd = [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=128x128:d=0.2", "-frames:v", "1", "-c:v", "h264_nvenc", "-f", "null", "-"]
        test = subprocess.run(test_cmd, capture_output=True, text=True, timeout=30)
        nvenc_works = test.returncode == 0
    return {"encoders": encoders, "nvenc_available": nvenc_works}


def resolve_encoder(hwaccel: str = "auto") -> tuple[str, list[str]]:
    support = detect_hardware_support()
    mode = (hwaccel or "auto").lower()
    if mode in {"nvenc", "nvidia"} and support["nvenc_available"]:
        return "h264_nvenc", ["-preset", "p4", "-cq", "21"]
    if mode in {"nvenc", "nvidia"} and not support["nvenc_available"]:
        logger.warning("NVENC requested but runtime probe failed; falling back to libx264.")
    return "libx264", ["-preset", "veryfast", "-crf", "20"]


def detect_speaker_face_box(video_path: str, facecam_pos: str = "auto", streamer_preset: str = "none") -> dict[str, Any]:
    """Detect largest face in sampled frames; fallback to centered safe box."""
    cascade_path = PROJECT_ROOT / "assets" / "haarcascade_frontalface_default.xml"
    fallback = {"x": 0.15, "y": 0.08, "width": 0.70, "height": 0.72, "detected": False, "confidence": 0.0}
    if not cascade_path.is_file():
        return fallback
    cascade = cv2.CascadeClassifier(str(cascade_path))
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return fallback
    frames = []
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    for frac in (0.15, 0.35, 0.55, 0.75):
        if count > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(count * frac))
        ok, frame = cap.read()
        if ok:
            frames.append(frame)
    cap.release()
    detections = []
    for frame in frames:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(40, 40))
        for x, y, w, h in faces:
            detections.append((int(x), int(y), int(w), int(h)))
    if not detections:
        return fallback
    x, y, w, h = max(detections, key=lambda item: item[2] * item[3])
    iw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1920)
    ih = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1080)
    iw = max(iw, x + w, 1)
    ih = max(ih, y + h, 1)
    return {"x": round(x / iw, 4), "y": round(y / ih, 4), "width": round(w / iw, 4), "height": round(h / ih, 4), "detected": True, "confidence": min(1.0, len(detections) / 4)}


def _word_timestamps_from_transcript(lines: list[TranscriptLine], start_time: float, end_time: float) -> list[WordTimestamp]:
    out: list[WordTimestamp] = []
    for line in lines:
        if line.end <= start_time or line.start >= end_time:
            continue
        tokens = line.text.split()
        if not tokens:
            continue
        lo = max(line.start, start_time)
        hi = min(line.end, end_time)
        duration = max(0.08, hi - lo)
        step = duration / len(tokens)
        for idx, token in enumerate(tokens):
            out.append(WordTimestamp(word=token, start=max(0.0, lo + idx * step - start_time), end=max(0.0, lo + (idx + 1) * step - start_time)))
    return out


def build_word_timings_for_clip(
    transcript: list[TranscriptLine],
    start_time: float,
    end_time: float,
    cached_words: list[WordTimestamp] | None = None,
    slice_path: Path | None = None,
    whisper_model: str = "base",
) -> tuple[list[WordTimestamp], str]:
    duration = max(0.0, end_time - start_time)
    cached = [w for w in (cached_words or []) if w.end > start_time and w.start < end_time]
    if cached:
        return [WordTimestamp(word=w.word, start=max(0.0, w.start - start_time), end=min(duration, w.end - start_time)) for w in cached], "faster_whisper_cache"
    lines = _word_timestamps_from_transcript(transcript, start_time, end_time)
    if lines:
        return lines, "estimated_transcript"
    if slice_path and slice_path.is_file():
        transcribed, words = transcribe_audio_faster_whisper(slice_path, model_name=whisper_model)
        if words:
            return [WordTimestamp(word=w.word, start=max(0.0, w.start), end=min(duration, w.end)) for w in words], "faster_whisper_clip"
        return _word_timestamps_from_transcript(transcribed, 0.0, duration), "estimated_transcript"
    return [], "none"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", " ")


def generate_ass_file(path: Path, title: str, transcript: str, duration: float, font_family: str = "Montserrat") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    def ts(sec: float) -> str:
        cs = int(max(0, sec) * 100)
        return f"{cs // 360000}:{(cs // 6000) % 60:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}"
    title_line = _ass_escape(title[:80])
    words = transcript.split()
    chunks = [" ".join(words[i:i + 7]) for i in range(0, len(words), 7)] or [""]
    span = max(0.8, duration / len(chunks))
    events = []
    for i, caption in enumerate(chunks):
        start, end = i * span, min(duration, (i + 1) * span)
        events.append(f"Dialogue: 0,{ts(start)},{ts(max(start + 0.5, end))},Caption,,0,0,0,,{_ass_escape(caption)}")
    content = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Title,{font_family},62,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,1,0,3,3,2,8,80,80,300,1
Style: Caption,{font_family},58,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,1,0,1,4,2,2,80,80,320,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    content += f"Dialogue: 1,{ts(0)},{ts(max(1.0, duration))},Title,,0,0,0,,{title_line}\n" + "\n".join(events) + "\n"
    path.write_text(content, encoding="utf-8-sig")
    return path


def render_title_overlay_png(path: Path, title: str, font_family: str = "Montserrat") -> Path:
    from PIL import Image, ImageDraw, ImageFont

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font_path = next(iter(FONTS_DIR.glob(f"{font_family}*.ttf")), None)
    font = ImageFont.truetype(str(font_path), 64) if font_path else ImageFont.load_default()
    words = title.split()
    lines: list[str] = []
    row = ""
    for word in words:
        test = f"{row} {word}".strip()
        if draw.textbbox((0, 0), test, font=font)[2] > 940 and row:
            lines.append(row)
            row = word
        else:
            row = test
    if row:
        lines.append(row)
    y = 190
    for line in lines[:3]:
        bbox = draw.textbbox((0, 0), line, font=font, stroke_width=2)
        x = max(60, (1080 - bbox[2]) // 2)
        draw.text((x, y), line, font=font, fill="white", stroke_width=3, stroke_fill=(0, 0, 0, 210))
        y += 88
    img.save(path)
    return path


def _build_filter(width: int, height: int, clean: bool, font_file: str | None, overlay_name: str | None) -> str:
    scale_crop = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    if clean:
        return scale_crop
    # Use relative filenames from cwd=tmp_dir so Windows drive letters / spaces never enter filter parser.
    escaped_font = (font_file or "").replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    vf = scale_crop + ",setsar=1"
    if escaped_font:
        vf += f",subtitles=caption.ass:fontsdir='{escaped_font}'"
    else:
        vf += ",subtitles=caption.ass"
    if overlay_name:
        vf += f",movie={overlay_name}[ov];[in][ov]overlay=0:0[out]"
    return vf


def render_clip_to_mp4(
    source_path: Path,
    clip: ClipCandidate,
    out_path: Path,
    options: RenderOptions,
    transcript: list[TranscriptLine] | None = None,
    cached_words: list[WordTimestamp] | None = None,
) -> dict[str, Any]:
    ffmpeg = _ffmpeg()
    source_path = Path(source_path)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    duration = clip.end_time - clip.start_time
    if duration <= 0:
        raise ValueError(f"invalid_clip_range: {clip.start_time}..{clip.end_time}")
    width, height = [int(x) for x in options.resolution.lower().split("x", 1)]
    encoder, enc_args = resolve_encoder(options.hwaccel)
    tmp_dir = out_path.parent / "tmp" / f"clip_{clip.clip_index:02d}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    slice_path = tmp_dir / "slice.mp4"
    if source_path.is_file():
        slice_local_video(source_path, clip.start_time, clip.end_time, slice_path)
    else:
        download_url_segment(str(source_path), clip.start_time, clip.end_time, slice_path, cookies=options.cookies_path)

    words, word_source = build_word_timings_for_clip(transcript or [], clip.start_time, clip.end_time, cached_words, slice_path, options.whisper_model)
    overlay_name = None
    font_file = next(iter(FONTS_DIR.glob(f"{options.font_family}*.ttf")), None)
    if font_file:
        # Copy font beside ASS file; fontsdir='.' avoids Windows drive-colon parsing in FFmpeg filters.
        shutil.copy2(font_file, tmp_dir / font_file.name)
    if not options.clean_for_hyperframes:
        generate_ass_file(tmp_dir / "caption.ass", clip.title, clip.transcript or " ".join(x.text for x in (transcript or [])), duration, options.font_family)
        overlay = render_title_overlay_png(tmp_dir / "title.png", clip.title, options.font_family)
        overlay_name = overlay.name
        # FFmpeg will see this local relative path because cwd=tmp_dir.
    vf = _build_filter(width, height, options.clean_for_hyperframes, str(font_file) if font_file else None, overlay_name)
    cmd = [ffmpeg, "-y", "-ss", "0", "-i", str(slice_path)]
    if overlay_name:
        cmd.extend(["-i", str(tmp_dir / overlay_name)])
        # Separate input avoids movie filter path semantics; use overlay filter directly.
        vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,subtitles=caption.ass"
        if font_file:
            vf += ":fontsdir='.'"
        vf += "[base];[base][1:v]overlay=0:0"
    else:
        vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1"
        if not options.clean_for_hyperframes:
            vf += ",subtitles=caption.ass"
            if font_file:
                vf += f":fontsdir='{str(font_file).replace(chr(92), '/').replace(':', r'\\:')}'"
    cmd.extend(["-t", f"{duration:.3f}"])
    if overlay_name:
        cmd.extend(["-filter_complex", f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,subtitles=filename=caption.ass:fontsdir=.[base];[base][1:v]overlay=0:0[v]", "-map", "[v]", "-map", "0:a?"])
    elif not options.clean_for_hyperframes:
        cmd.extend(["-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,subtitles=filename=caption.ass:fontsdir=."])
    else:
        cmd.extend(["-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1"])
    cmd.extend(["-c:v", encoder, *enc_args, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path)])
    res = subprocess.run(cmd, cwd=str(tmp_dir), capture_output=True, text=True, timeout=max(120, int(duration * 10)))
    if res.returncode != 0 and encoder != "libx264":
        cmd = [x for x in cmd if x != encoder]
        cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"])
        res = subprocess.run(cmd, cwd=str(tmp_dir), capture_output=True, text=True, timeout=max(120, int(duration * 10)))
        encoder = "libx264"
    if res.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1000:
        raise RuntimeError(f"ffmpeg_render_failed: {res.stderr.strip()[-800:]}")
    meta = probe_media(out_path)
    return {"path": str(out_path), "duration_seconds": meta["duration_seconds"], "width": meta["width"], "height": meta["height"], "fps": meta["fps"], "file_size_bytes": meta["file_size_bytes"], "encoder_used": encoder, "word_timestamps": words, "word_timestamps_source": word_source}


def render_job_clips(
    analysis: AnalysisResult,
    job_dir: Path,
    options: RenderOptions,
    word_cache_path: Path | None = None,
    on_progress: Callable[[str, str, int], None] | None = None,
) -> Manifest:
    job_dir = Path(job_dir)
    clips_dir = job_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = job_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    selected = [c for c in analysis.clips if options.clip_indices is None or c.clip_index in options.clip_indices]
    cached_words: list[WordTimestamp] = []
    if word_cache_path and Path(word_cache_path).is_file():
        try:
            raw = json.loads(Path(word_cache_path).read_text(encoding="utf-8"))
            cached_words = [WordTimestamp.model_validate(x) for x in raw]
        except Exception:
            cached_words = []
    results: list[ClipRenderItem] = []
    source_path = options.source_path or analysis.source.canonical_path_or_url
    for idx, candidate in enumerate(selected, 1):
        slug = slugify(candidate.title)
        stem = f"clip_{candidate.clip_index:02d}_{slug}"
        out_mp4 = clips_dir / f"{stem}.mp4"
        clip_id = f"clip_{candidate.clip_index:02d}"
        try:
            if on_progress:
                on_progress("render_clip", f"Rendering {clip_id}: {candidate.title}", int((idx - 1) * 100 / max(1, len(selected))))
            meta = render_clip_to_mp4(source_path, candidate, out_mp4, options, analysis.transcript, cached_words)
            words = meta.pop("word_timestamps")
            words_path = clips_dir / f"{stem}.words.json"
            write_clip_words_json(words_path, words)
            clip = ClipRenderItem(
                clip_index=candidate.clip_index,
                id=clip_id,
                title=candidate.title,
                start_time=candidate.start_time,
                end_time=candidate.end_time,
                duration_seconds=meta["duration_seconds"],
                hook_time=candidate.hook_time or candidate.start_time,
                hook_offset_seconds=max(0.0, (candidate.hook_time or candidate.start_time) - candidate.start_time),
                virality_score=candidate.virality_score,
                reason=candidate.reason,
                key_quotes=candidate.key_quotes,
                transcript=candidate.transcript,
                title_suggestion=candidate.title_suggestion,
                caption_suggestion=candidate.caption_suggestion,
                hashtag_suggestion=candidate.hashtag_suggestion,
                word_timestamps_source=meta["word_timestamps_source"],
                video_path=str(out_mp4.resolve()),
                width=meta["width"],
                height=meta["height"],
                fps=meta["fps"],
                file_size_bytes=meta["file_size_bytes"],
                encoder_used=meta["encoder_used"],
            )
            words_rel = str(words_path.relative_to(job_dir)).replace("\\", "/")
            clip.hyperframes = build_hyperframes_block(clip, options.font_family, options.caption_style, words_rel, len(words))
            clip.metadata_path = str((clips_dir / f"{stem}.json").resolve())
            atomic_write_json(clips_dir / f"{stem}.json", clip.model_dump())
            results.append(clip)
        except Exception as exc:
            results.append(
                ClipRenderItem(
                    clip_index=candidate.clip_index,
                    id=clip_id,
                    status="failed",
                    title=candidate.title,
                    start_time=candidate.start_time,
                    end_time=candidate.end_time,
                    duration_seconds=max(0.0, candidate.end_time - candidate.start_time),
                    hook_time=candidate.hook_time or candidate.start_time,
                    hook_offset_seconds=max(0.0, (candidate.hook_time or candidate.start_time) - candidate.start_time),
                    virality_score=candidate.virality_score,
                    reason=candidate.reason,
                    error=str(exc),
                )
            )
    batch = build_hyperframes_batch_rows(results)
    atomic_write_json(job_dir / "hyperframes_rows.json", batch)
    manifest = Manifest(
        job_id=analysis.job_id,
        status="completed_with_errors" if any(c.status == "failed" for c in results) else "completed",
        created_at=now_iso(),
        completed_at=now_iso(),
        source=analysis.source,
        analyzer=analysis.analyzer,
        render_settings={"resolution": options.resolution, "aspect_ratio": options.aspect_ratio, "clean_for_hyperframes": options.clean_for_hyperframes, "caption_style": options.caption_style, "font_family": options.font_family},
        outputs={"clips_dir": str(clips_dir.resolve()), "hyperframes_rows": str((job_dir / "hyperframes_rows.json").resolve())},
        clips=results,
        summary_stats={"total": len(results), "completed": sum(c.status == "completed" for c in results), "failed": sum(c.status == "failed" for c in results)},
    )
    atomic_write_json(job_dir / "manifest.json", manifest.model_dump())
    if not options.keep_temp:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    if on_progress:
        on_progress("render_done", f"Rendered {manifest.summary_stats['completed']}/{manifest.summary_stats['total']} clips.", 100)
    return manifest
