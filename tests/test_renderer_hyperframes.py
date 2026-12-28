import json
import shutil
import subprocess
from pathlib import Path

from clips_hamcuu.hyperframes import build_hyperframes_batch_rows, build_hyperframes_block
from clips_hamcuu.renderer import RenderOptions, build_word_timings_for_clip, render_job_clips
from clips_hamcuu.schemas import AnalysisResult, AnalyzerInfo, ClipCandidate, SourceInfo, TranscriptLine, WordTimestamp


def _video(path: Path, seconds: int = 10) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    cmd = [ffmpeg, "-y", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=1920x1080:rate=25", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
    return path


def _candidate() -> ClipCandidate:
    return ClipCandidate(clip_index=1, title="Hook Kuat", start_time=1.0, end_time=5.0, hook_time=1.5, virality_score=88, transcript="Hook kuat membuka cerita. Ini payoff.")


def test_hyperframes_block_and_primitive_rows():
    from clips_hamcuu.schemas import ClipRenderItem
    clip = ClipRenderItem(clip_index=1, id="clip_01", title="Hook", start_time=0, end_time=4, duration_seconds=4, hook_time=1, hook_offset_seconds=1, virality_score=88, video_path="D:/jobs/a/clips/clip_01.mp4")
    block = build_hyperframes_block(clip, "Anton", "clean", "clips/clip_01.words.json", 3)
    assert block["width"] == 1080 and block["height"] == 1920
    assert block["safe_zones"]["action_safe_percent"] == 90
    assert block["safe_zones"]["title_safe_percent"] == 80
    assert block["video_src"].startswith("assets/")
    assert block["tracks"]["graphics"]["track_kind"] == "graphics"
    assert block["tracks"]["captions"]["track_kind"] == "captions"
    assert block["needs_font_face"] is True
    clip.hyperframes = block
    rows = build_hyperframes_batch_rows([clip])
    assert "rows" in rows and len(rows["rows"]) == 1
    assert all(isinstance(v, (str, int, float, bool)) for row in rows["rows"] for v in row.values())


def test_word_timings_cached_and_estimated():
    cached = [WordTimestamp(word="Hello", start=2.0, end=2.5), WordTimestamp(word="world", start=2.5, end=3.0)]
    words, source = build_word_timings_for_clip([], 2.0, 5.0, cached_words=cached)
    assert source == "faster_whisper_cache"
    assert words[0].start == 0 and words[-1].end == 1.0
    lines, source2 = build_word_timings_for_clip([TranscriptLine(start=1, end=3, text="Hello wide world")], 1, 3)
    assert source2 == "estimated_transcript" and len(lines) == 3


def test_render_end_to_end_clean_and_normal_with_spaces(tmp_path: Path, monkeypatch):
    source = _video(tmp_path / "source.mp4", seconds=10)
    job = tmp_path / "dir with space" / "job1"
    analysis = AnalysisResult(
        job_id="job1",
        analyzer=AnalyzerInfo(mode="mock", provider="mock", model="test"),
        source=SourceInfo(type="local", input=str(source), canonical_path_or_url=str(source), video_id="local_1", title="Test", duration_seconds=10, width=1920, height=1080),
        clips=[_candidate()],
        transcript=[TranscriptLine(start=1, end=5, text="Hook kuat membuka cerita. Ini payoff.")],
    )
    # Avoid expensive face model work; render itself remains real FFmpeg.
    normal = render_job_clips(analysis, job, RenderOptions(source_path=str(source), hwaccel="cpu"))
    assert normal.status == "completed"
    clip = normal.clips[0]
    assert clip.width == 1080 and clip.height == 1920
    assert Path(clip.video_path).stat().st_size > 1000
    assert Path(clip.metadata_path).is_file()
    assert (job / "hyperframes_rows.json").is_file()
    assert list((job / "clips").glob("clip_01_*.words.json"))

    job_clean = tmp_path / "dir with space" / "job2"
    # Clean mode must skip ASS and PNG generation.
    import clips_hamcuu.renderer as renderer
    monkeypatch.setattr(renderer, "generate_ass_file", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ASS called")))
    monkeypatch.setattr(renderer, "render_title_overlay_png", lambda *a, **k: (_ for _ in ()).throw(AssertionError("PNG called")))
    analysis2 = analysis.model_copy(update={"job_id": "job2"})
    clean = render_job_clips(analysis2, job_clean, RenderOptions(source_path=str(source), hwaccel="cpu", clean_for_hyperframes=True))
    assert clean.status == "completed"
    assert clean.clips[0].width == 1080 and clean.clips[0].height == 1920
