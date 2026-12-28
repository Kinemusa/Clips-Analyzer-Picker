import json
from pathlib import Path

import pytest

from clips_hamcuu.analyzers.base import AnalyzeOptions
from clips_hamcuu.analyzers.gemini import GeminiAnalyzer, MockAnalyzer
from clips_hamcuu.reviews import add_review, list_reviews, load_memory_summary, summarize_reviews
from clips_hamcuu.schemas import DecomposeOptions, SourceContext, SourceInfo, TranscriptLine


def _context() -> SourceContext:
    return SourceContext(
        job_id="job_test",
        source=SourceInfo(
            type="local",
            input="sample.mp4",
            canonical_path_or_url="sample.mp4",
            video_id="local_123",
            title="Contoh Podcast",
            channel="Host Contoh",
            duration_seconds=90,
            width=1920,
            height=1080,
        ),
        options=DecomposeOptions(),
        transcript=[
            TranscriptLine(start=0, end=20, text="Hook kuat membuka pembicaraan."),
            TranscriptLine(start=20, end=50, text="Isi penting dan payoff."),
            TranscriptLine(start=50, end=90, text="Kesimpulan yang jelas."),
        ],
    )


def test_mock_analyzer_outputs_valid_deterministic_clips():
    result = MockAnalyzer().analyze(_context(), AnalyzeOptions(provider="mock", target_clip_count=3, target_duration="25s"))
    assert result.analyzer.provider == "mock"
    assert len(result.clips) == 3
    for clip in result.clips:
        assert 0 <= clip.start_time < clip.end_time <= result.source.duration_seconds
        assert clip.start_time <= (clip.hook_time or clip.start_time) <= clip.end_time


def test_gemini_requires_key_and_prompt_includes_memory(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="missing_api_key"):
        GeminiAnalyzer().analyze(_context(), AnalyzeOptions())

    prompt = GeminiAnalyzer._prompt(_context(), AnalyzeOptions(memory_summary="- Hook kurang cepat pada skor rendah"))
    assert "Hook kurang cepat pada skor rendah" in prompt


def test_review_add_validation_filter_summary_memory_and_artifacts(monkeypatch, tmp_path: Path):
    reviews_dir = tmp_path / "reviews"
    monkeypatch.setattr("clips_hamcuu.reviews.REVIEWS_DIR", reviews_dir)
    monkeypatch.setattr("clips_hamcuu.reviews.REVIEWS_JSONL_PATH", reviews_dir / "reviews.jsonl")
    monkeypatch.setattr("clips_hamcuu.reviews.MEMORY_SUMMARY_PATH", reviews_dir / "memory_summary.md")

    jobs = tmp_path / "jobs"
    job_dir = jobs / "job_abc"
    (job_dir / "clips").mkdir(parents=True)
    clip_path = job_dir / "clips" / "clip_01_hook.json"
    clip_path.write_text(json.dumps({"id": "clip_01", "clip_index": 1, "title": "Hook Kuat"}), encoding="utf-8")
    manifest_path = job_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "source": {"video_id": "src_123"},
                "clips": [
                    {
                        "id": "clip_01",
                        "clip_index": 1,
                        "title": "Hook Kuat",
                        "duration_seconds": 25.0,
                        "virality_score": 84,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("clips_hamcuu.reviews.REVIEWS_DIR", jobs.parent / "reviews")
    # _read_job_artifacts uses REVIEWS_DIR.parent / "jobs" / job_id
    monkeypatch.setattr("clips_hamcuu.reviews.REVIEWS_DIR", tmp_path / "reviews")
    job_dir.rename(tmp_path / "jobs" / "job_abc")

    for bad in (0, 11, -2):
        with pytest.raises(ValueError, match="1..10"):
            add_review("job_abc", "1", bad)

    r1 = add_review("job_abc", "1", 9, platform="instagram", views=12000, likes=900, notes="Hook kuat dan payoff jelas", tags=["Hook-Kuat", "podcast"])
    r2 = add_review("job_abc", "clip_01", 3, platform="tiktok", notes="Intro terlalu lambat", tags=["intro-lambat"])
    r3 = add_review("job_abc", "clip_01", 8.5, platform="youtube", notes="Caption jelas", tags=["caption"])

    assert r1.viral_score_actual == 9
    assert r1.predicted_virality_score == 84
    assert len(list_reviews(min_score=8)) == 2
    assert len(list_reviews(max_score=4)) == 1
    assert len(list_reviews(job_id="job_abc")) == 3

    summary = summarize_reviews()
    assert summary["review_count"] == 3
    assert summary["average_actual_score"] == pytest.approx((9 + 3 + 8.5) / 3, abs=0.01)
    assert summary["high_score_count"] == 2
    assert summary["low_score_count"] == 1
    assert summary["predicted_vs_actual"]["count"] == 3

    memory = load_memory_summary()
    assert "Hook kuat dan payoff jelas" in memory
    assert len(memory.encode("utf-8")) <= 2500
    assert json.loads(clip_path.read_text(encoding="utf-8"))["latest_review"]["viral_score_actual"] == 8.5
    updated_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert updated_manifest["clips"][0]["latest_review"]["viral_score_actual"] == 8.5


def test_review_rejects_corrupt_existing_jsonl(monkeypatch, tmp_path: Path):
    reviews_dir = tmp_path / "reviews"
    reviews_dir.mkdir()
    path = reviews_dir / "reviews.jsonl"
    path.write_text("{broken json}\n", encoding="utf-8")
    monkeypatch.setattr("clips_hamcuu.reviews.REVIEWS_DIR", reviews_dir)
    monkeypatch.setattr("clips_hamcuu.reviews.REVIEWS_JSONL_PATH", path)
    monkeypatch.setattr("clips_hamcuu.reviews.MEMORY_SUMMARY_PATH", reviews_dir / "memory_summary.md")
    with pytest.raises(ValueError, match="Invalid review JSONL"):
        add_review("unknown", "1", 5)
    assert path.read_text(encoding="utf-8") == "{broken json}\n"
