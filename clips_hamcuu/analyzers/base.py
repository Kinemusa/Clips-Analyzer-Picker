"""Analyzer Protocol and options shared by Gemini, Mock, and future providers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from clips_hamcuu.schemas import AnalysisResult, SourceContext


@dataclass
class AnalyzeOptions:
    provider: str = "gemini"
    model: str = "gemini-2.5-flash"
    api_key: str | None = None
    target_duration: str = "30s"
    target_clip_count: int | None = None
    focus_prompt: str | None = None
    memory_summary: str = ""


class ClipAnalyzer(Protocol):
    name: str

    def analyze(self, context: SourceContext, options: AnalyzeOptions) -> AnalysisResult:
        ...
