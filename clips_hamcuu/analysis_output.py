"""Build JSON-only analysis output for downstream agents."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from clips_hamcuu.schemas import AnalysisResult, SourceContext
from clips_hamcuu.utils import atomic_write_json, format_timecode


def build_analysis_document(context: SourceContext, result: AnalysisResult) -> dict[str, Any]:
    transcript = [
        {
            "index": index,
            "start_seconds": line.start,
            "end_seconds": line.end,
            "start_timecode": format_timecode(line.start),
            "end_timecode": format_timecode(line.end),
            "text": line.text,
        }
        for index, line in enumerate(context.transcript)
    ]
    clips = []
    for clip in result.clips:
        indexes = [
            index for index, line in enumerate(context.transcript)
            if line.end > clip.start_time and line.start < clip.end_time
        ]
        clips.append({
            "clip_index": clip.clip_index,
            "title": clip.title,
            "start_seconds": clip.start_time,
            "end_seconds": clip.end_time,
            "start_timecode": format_timecode(clip.start_time),
            "end_timecode": format_timecode(clip.end_time),
            "hook_seconds": clip.hook_time,
            "hook_timecode": format_timecode(clip.hook_time) if clip.hook_time is not None else None,
            "transcript_indexes": indexes,
            "transcript_excerpt": clip.transcript or " ".join(context.transcript[i].text for i in indexes),
            "reason": clip.reason,
            "virality_score": clip.virality_score,
            "key_quotes": clip.key_quotes,
            "title_suggestion": clip.title_suggestion,
        })
    return {
        "schema_version": result.schema_version,
        "job_id": context.job_id,
        "source": {
            "type": context.source.type,
            "path_or_url": context.source.canonical_path_or_url,
            "title": context.source.title,
            "video_id": context.source.video_id,
            "channel": context.source.channel,
            "duration_seconds": context.source.duration_seconds,
        },
        "analyzed_range": {
            "start_seconds": context.options.range_start or 0.0,
            "end_seconds": context.options.range_end if context.options.range_end is not None else context.source.duration_seconds,
            "start_timecode": format_timecode(context.options.range_start or 0.0),
            "end_timecode": format_timecode(context.options.range_end if context.options.range_end is not None else context.source.duration_seconds),
        },
        "analyzer": result.analyzer.model_dump(),
        "summary": result.summary,
        "transcript_source": context.transcript_source,
        "transcript": transcript,
        "clips": clips,
    }


def write_analysis_document(path: Path, context: SourceContext, result: AnalysisResult) -> Path:
    return atomic_write_json(path, build_analysis_document(context, result))
