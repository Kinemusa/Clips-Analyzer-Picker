"""Analyzer factory for built-in providers."""

from clips_hamcuu.analyzers.base import ClipAnalyzer
from clips_hamcuu.analyzers.gemini import GeminiAnalyzer, MockAnalyzer


def get_analyzer(name: str) -> ClipAnalyzer:
    normalized = (name or "gemini").strip().lower()
    if normalized in {"gemini", "provider", "api"}:
        return GeminiAnalyzer()
    if normalized == "mock":
        return MockAnalyzer()
    raise ValueError(f"Unknown analyzer '{name}'. Available: gemini, mock.")


def list_analyzers() -> list[str]:
    return ["gemini", "mock"]

__all__ = ["ClipAnalyzer", "GeminiAnalyzer", "MockAnalyzer", "get_analyzer", "list_analyzers"]
