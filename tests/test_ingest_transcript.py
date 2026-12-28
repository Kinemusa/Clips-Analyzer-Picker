import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from clips_hamcuu.ingest import slice_local_video
from clips_hamcuu.schemas import DecomposeOptions, HeatmapPoint, TranscriptLine
from clips_hamcuu.transcript import (
    attach_engagement_scores,
    decompose_source,
    parse_subtitle_text,
    transcribe_audio_faster_whisper,
)
from clips_hamcuu.utils import probe_media


def _make_video(path: Path, seconds: int = 10, with_audio: bool = True) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={seconds}:size=320x240:rate=25",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac", "-shortest"])
    else:
        cmd.extend(["-an"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
    return path


def test_parse_subtitle_srt_vtt_timestamped_and_plain():
    srt = "1\n00:00:01,000 --> 00:00:04,500\nHalo dunia\n\n2\n00:00:05,000 --> 00:00:08,000\nBaris kedua\n"
    res_srt = parse_subtitle_text(srt)
    assert len(res_srt) == 2
    assert res_srt[0].start == 1.0 and res_srt[0].end == 4.5 and res_srt[0].text == "Halo dunia"

    vtt = "WEBVTT\n\n00:00.500 --> 00:03.200\n<b>Salam</b> pembuka\n"
    res_vtt = parse_subtitle_text(vtt)
    assert len(res_vtt) == 1
    assert res_vtt[0].text == "Salam pembuka"
    assert res_vtt[0].start == 0.5

    ts = "[00:10] Mulai\n[00:15] Lanjut\n"
    res_ts = parse_subtitle_text(ts)
    assert len(res_ts) == 2
    assert res_ts[0].end == 15.0

    plain = "Kalimat satu. Kalimat dua."
    res_plain = parse_subtitle_text(plain, default_duration=10.0)
    assert len(res_plain) == 2
    assert res_plain[0].start == 0.0 and res_plain[1].end == 10.0


def test_attach_engagement_scores():
    lines = [TranscriptLine(start=0.0, end=10.0, text="A"), TranscriptLine(start=10.0, end=20.0, text="B")]
    hm = [HeatmapPoint(start_time=0.0, end_time=10.0, value=0.9), HeatmapPoint(start_time=10.0, end_time=20.0, value=0.2)]
    scored = attach_engagement_scores(lines, hm)
    assert scored[0].engagement == 0.9
    assert scored[1].engagement == 0.2


def test_decompose_local_with_srt_and_no_audio_error(tmp_path: Path):
    vid_audio = _make_video(tmp_path / "with_audio.mp4", seconds=6, with_audio=True)
    srt_file = tmp_path / "sample.srt"
    srt_file.write_text("1\n00:00:00,000 --> 00:00:03,000\nTes satu\n\n2\n00:00:03,000 --> 00:00:06,000\nTes dua\n", encoding="utf-8")
    job_dir = tmp_path / "job1"
    ctx, words, wc = decompose_source(str(vid_audio), "job1", job_dir, DecomposeOptions(subtitles_path=str(srt_file)))
    assert ctx.source.type == "local"
    assert ctx.transcript_source == "manual_srt"
    assert len(ctx.transcript) == 2
    assert (job_dir / "source_context.json").is_file()
    assert words == [] and wc is None

    vid_silent = _make_video(tmp_path / "silent.mp4", seconds=3, with_audio=False)
    with pytest.raises(ValueError, match="no_audio_and_no_subtitles"):
        decompose_source(str(vid_silent), "job2", tmp_path / "job2", DecomposeOptions())


def test_slice_local_video_duration(tmp_path: Path):
    vid = _make_video(tmp_path / "src.mp4", seconds=10, with_audio=True)
    out = slice_local_video(vid, 2.0, 6.0, tmp_path / "cut.mp4")
    meta = probe_media(out)
    assert 3.5 <= meta["duration_seconds"] <= 4.5
    assert meta["has_audio"] is True


def test_transcribe_faster_whisper_uses_int8_cpu_and_offset(monkeypatch, tmp_path: Path):
    captured = {}

    class FakeModel:
        def __init__(self, model_name, device, compute_type, download_root):
            captured["init"] = (model_name, device, compute_type)

        def transcribe(self, path, language, word_timestamps, vad_filter):
            captured["args"] = (language, word_timestamps, vad_filter)
            seg = SimpleNamespace(
                start=1.0,
                end=3.0,
                text=" Halo dunia",
                words=[SimpleNamespace(word="Halo", start=1.0, end=1.8), SimpleNamespace(word="dunia", start=2.0, end=3.0)],
            )
            return iter([seg]), SimpleNamespace(language="id")

    import faster_whisper

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    fake_wav = tmp_path / "a.wav"
    fake_wav.write_bytes(b"RIFF")
    lines, words = transcribe_audio_faster_whisper(fake_wav, model_name="base", language="id", time_offset=10.0)
    assert captured["init"] == ("base", "cpu", "int8")
    assert captured["args"] == ("id", True, True)
    assert lines[0].start == 11.0 and lines[0].end == 13.0 and lines[0].text == "Halo dunia"
    assert words[0].start == 11.0 and words[1].word == "dunia"


def test_whisper_duration_limit_blocks_long_local_video(monkeypatch, tmp_path: Path):
    vid = _make_video(tmp_path / "clip.mp4", seconds=4, with_audio=True)
    with pytest.raises(ValueError, match="whisper_duration_limit"):
        decompose_source(str(vid), "job_cap", tmp_path / "job_cap", DecomposeOptions(max_whisper_seconds=2))
