"""Build HyperFrames handoff metadata and batch rows for rendered clip MP4s."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from clips_hamcuu.schemas import ClipRenderItem, WordTimestamp
from clips_hamcuu.utils import atomic_write_json

HYPERFRAMES_BUNDLED_FONTS = {"Inter", "Montserrat", "Poppins", "Roboto", "Arial", "system-ui"}


def build_hyperframes_block(
    clip: ClipRenderItem,
    font_family: str,
    caption_style: str,
    words_rel_path: str | None,
    word_count: int,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "width": 1080,
        "height": 1920,
        "fps": clip.fps or 30.0,
        "duration_seconds": round(clip.duration_seconds, 3),
        "video_src": f"assets/{Path(clip.video_path or '').name}",
        "video_src_is_relative_to_hyperframes_project": True,
        "caption_style": caption_style,
        "font_family": font_family,
        "needs_font_face": font_family not in HYPERFRAMES_BUNDLED_FONTS,
        "safe_zones": {"action_safe_percent": 90, "title_safe_percent": 80},
        "tracks": {
            "graphics": {"track_kind": "graphics", "elements": []},
            "captions": {
                "track_kind": "captions",
                "words_file": words_rel_path or "",
                "word_count": int(word_count),
                "timing_basis": "clip-relative-seconds",
            },
        },
        "source_window": {
            "start_time_seconds": round(clip.start_time, 3),
            "end_time_seconds": round(clip.end_time, 3),
            "hook_time_seconds": round(clip.hook_time, 3),
        },
    }


def build_hyperframes_batch_rows(clips: list[ClipRenderItem]) -> dict[str, list[dict[str, str | int | float | bool]]]:
    rows: list[dict[str, str | int | float | bool]] = []
    for clip in clips:
        if clip.status != "completed" or not clip.video_path:
            continue
        # HyperFrames batch variables must stay primitive; no nulls/arrays/objects.
        rows.append(
            {
                "name": clip.id,
                "video_src": clip.video_path,
                "title": clip.title,
                "start_time": round(clip.start_time, 3),
                "end_time": round(clip.end_time, 3),
                "duration": round(clip.duration_seconds, 3),
                "hook_time": round(clip.hook_time, 3),
                "virality_score": int(clip.virality_score),
                "caption_style": str(clip.hyperframes.get("caption_style", "clean")),
                "font_family": str(clip.hyperframes.get("font_family", "Montserrat")),
            }
        )
    return {"rows": rows}


def write_clip_words_json(path: Path, words: list[WordTimestamp]) -> Path:
    rows = [
        {"word": w.word, "start": round(w.start, 3), "end": round(w.end, 3)}
        for w in words
    ]
    return atomic_write_json(path, {"schema_version": "1.0", "timebase": "clip-relative-seconds", "words": rows})
