"""Pydantic data contracts for Clips-Hamcuu (schema_version 1.0)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from clips_hamcuu.utils import SCHEMA_VERSION, parse_time_seconds


class SourceInfo(BaseModel):
    type: Literal["url", "local"]
    input: str
    canonical_path_or_url: str
    video_id: str
    title: str = ""
    channel: str = ""
    duration_seconds: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 30.0
    has_audio: bool = True


class DecomposeOptions(BaseModel):
    target_duration: str = "30s"
    target_clip_count: int | None = None
    range_start: float | None = None
    range_end: float | None = None

    @field_validator("range_start", "range_end", mode="before")
    @classmethod
    def _parse_range_time(cls, value: Any) -> float | None:
        return None if value is None or value == "" else parse_time_seconds(value)
    focus_prompt: str | None = None
    whisper_model: str = "base"
    language: str = "auto"
    subtitles_path: str | None = None
    force_whisper: bool = False
    whisper_fallback: bool = True
    max_whisper_seconds: int = 1800
    cookies_path: str | None = None
    proxy: str | None = None
    use_memory: bool = True


class HeatmapPoint(BaseModel):
    start_time: float
    end_time: float
    value: float


class TranscriptLine(BaseModel):
    start: float
    end: float
    text: str
    engagement: float = 0.0


class WordTimestamp(BaseModel):
    word: str
    start: float
    end: float


class SourceContext(BaseModel):
    schema_version: str = SCHEMA_VERSION
    job_id: str
    source: SourceInfo
    options: DecomposeOptions = Field(default_factory=DecomposeOptions)
    heatmap: list[HeatmapPoint] = Field(default_factory=list)
    transcript_source: str = "unknown"
    transcript: list[TranscriptLine] = Field(default_factory=list)
    word_cache_path: str | None = None
    memory_summary_used: bool = False


class AnalyzerInfo(BaseModel):
    mode: Literal["provider", "agent", "mock"]
    provider: str
    model: str = ""


class ClipCandidate(BaseModel):
    clip_index: int = 0
    title: str
    start_time: float
    end_time: float
    hook_time: float | None = None
    virality_score: int = 75
    reason: str = ""
    key_quotes: list[str] = Field(default_factory=list)
    transcript: str = ""
    title_suggestion: str = ""
    caption_suggestion: str = ""
    hashtag_suggestion: str = ""


class AnalysisResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    job_id: str = ""
    analyzer: AnalyzerInfo
    source: SourceInfo
    summary: str = ""
    clips: list[ClipCandidate] = Field(default_factory=list)
    transcript: list[TranscriptLine] = Field(default_factory=list)


class ReviewRecord(BaseModel):
    schema_version: str = SCHEMA_VERSION
    review_id: str
    reviewed_at: str
    job_id: str
    clip_id: str
    clip_index: int = 0
    clip_title: str = ""
    source_video_id: str = ""
    duration_seconds: float = 0.0
    predicted_virality_score: int | None = None
    viral_score_actual: float
    platform: str = "other"
    post_url: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    notes: str = ""


class ClipRenderItem(BaseModel):
    clip_index: int
    id: str
    status: Literal["completed", "failed"] = "completed"
    title: str
    start_time: float
    end_time: float
    duration_seconds: float
    hook_time: float
    hook_offset_seconds: float
    virality_score: int
    reason: str = ""
    key_quotes: list[str] = Field(default_factory=list)
    transcript: str = ""
    title_suggestion: str = ""
    caption_suggestion: str = ""
    hashtag_suggestion: str = ""
    face_box: dict[str, Any] = Field(default_factory=dict)
    word_timestamps_source: str = "none"
    video_path: str | None = None
    metadata_path: str | None = None
    width: int = 0
    height: int = 0
    fps: float = 30.0
    file_size_bytes: int = 0
    encoder_used: str = ""
    hyperframes: dict[str, Any] = Field(default_factory=dict)
    latest_review: dict[str, Any] | None = None
    error: str | None = None


class Manifest(BaseModel):
    schema_version: str = SCHEMA_VERSION
    job_id: str
    status: Literal["completed", "completed_with_errors", "failed"]
    created_at: str
    completed_at: str
    source: SourceInfo
    analyzer: AnalyzerInfo
    render_settings: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    clips: list[ClipRenderItem] = Field(default_factory=list)
    summary_stats: dict[str, int] = Field(default_factory=dict)


class JobClipProgress(BaseModel):
    clip_index: int
    status: str = "pending"
    progress_percent: int = 0
    error: str | None = None


JobStatus = Literal[
    "queued",
    "running",
    "awaiting_agent_clips",
    "completed",
    "completed_with_errors",
    "failed",
    "cancelled",
]


class JobState(BaseModel):
    schema_version: str = SCHEMA_VERSION
    job_id: str
    command: str
    status: JobStatus = "queued"
    stage: str = "init"
    progress_percent: int = 0
    detail: str = ""
    pid: int | None = None
    started_at: str
    updated_at: str
    finished_at: str | None = None
    artifacts: dict[str, str | None] = Field(default_factory=dict)
    clips: list[JobClipProgress] = Field(default_factory=list)
    error: str | None = None
