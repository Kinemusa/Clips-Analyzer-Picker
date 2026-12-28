import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from clips_hamcuu.cli import main
from clips_hamcuu.jobs import create_job_dir, init_state, read_state, update_state


def _video(path: Path, seconds: int = 5, audio: bool = True) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    cmd = [ffmpeg, "-y", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=320x240:rate=20"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac", "-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    return path


def test_job_state_roundtrip(tmp_path: Path, monkeypatch):
    import clips_hamcuu.jobs as jobs
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path / "jobs")
    jid, directory = create_job_dir("state_test")
    init_state(jid, "run", directory, "queued")
    state = update_state(directory, status="running", stage="test", progress_percent=10)
    assert state.status == "running"
    assert read_state(directory).progress_percent == 10


def test_run_agent_handoff_and_render_reuses_job(tmp_path: Path, monkeypatch, capsys):
    import clips_hamcuu.jobs as jobs
    import clips_hamcuu.cli as cli
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(cli, "JOBS_DIR", tmp_path / "jobs")
    video = _video(tmp_path / "sample.mp4", 5, audio=True)
    subs = tmp_path / "sample.srt"
    subs.write_text("1\n00:00:00,000 --> 00:00:05,000\nIni hook pembuka, lalu payoff jelas.\n", encoding="utf-8")

    code = main(["run", str(video), "--analyzer", "agent", "--subtitles", str(subs), "--json"])
    first = json.loads(capsys.readouterr().out)
    assert code == 0 and first["status"] == "awaiting_agent_clips"
    job_dir = Path(first["source_context"]).parent
    assert (job_dir / "source_context.json").is_file() and (job_dir / "agent_brief.md").is_file()
    (job_dir / "clips.json").write_text(json.dumps({"clips": [{"title": "Klip Utama", "start_time": 0, "end_time": 4, "hook_time": 0.5, "virality_score": 90}]}), encoding="utf-8")
    code2 = main(["render", str(job_dir / "clips.json"), "--json", "--hwaccel", "cpu"])
    second = json.loads(capsys.readouterr().out)
    assert code2 == 0 and second["job_id"] == first["job_id"]
    assert second["status"] == "completed"
    assert (job_dir / "manifest.json").is_file() and (job_dir / "hyperframes_rows.json").is_file()
    assert list((job_dir / "clips").glob("clip_*.mp4"))


def test_doctor_json_contract(capsys):
    code = main(["doctor", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    for key in ("python", "ffmpeg", "ffprobe", "yt_dlp", "faster_whisper", "gemini_api_key_configured", "disk_d_free_gb", "encoders"):
        assert key in result
    assert isinstance(result["gemini_api_key_configured"], bool)


def test_background_keeps_same_job_and_returns_metadata(tmp_path: Path, monkeypatch, capsys):
    import clips_hamcuu.jobs as jobs
    import clips_hamcuu.cli as cli
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(cli, "JOBS_DIR", tmp_path / "jobs")
    video = _video(tmp_path / "bg.mp4", 3, audio=True)
    subs = tmp_path / "bg.srt"
    subs.write_text("1\n00:00:00,000 --> 00:00:03,000\nHook dan jawaban akhir.\n", encoding="utf-8")
    code = main(["run", str(video), "--analyzer", "mock", "--subtitles", str(subs), "--background", "--json", "--hwaccel", "cpu"])
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert {"job_id", "pid", "state_path", "log_path"}.issubset(result)
    state_path = Path(result["state_path"])
    deadline = time.time() + 60
    while time.time() < deadline:
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state["status"] in {"completed", "completed_with_errors", "failed"}:
                break
        time.sleep(0.5)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["job_id"] == result["job_id"]
    assert state["status"] == "completed"
    assert (state_path.parent / "manifest.json").is_file()


def test_cli_review_add_and_summary(tmp_path: Path, monkeypatch, capsys):
    import clips_hamcuu.reviews as reviews
    monkeypatch.setattr(reviews, "REVIEWS_DIR", tmp_path / "reviews")
    monkeypatch.setattr(reviews, "REVIEWS_JSONL_PATH", tmp_path / "reviews" / "reviews.jsonl")
    monkeypatch.setattr(reviews, "MEMORY_SUMMARY_PATH", tmp_path / "reviews" / "memory_summary.md")
    code = main(["review", "add", "missing_job", "--clip", "1", "--score", "9", "--notes", "Hook kuat", "--tags", "hook-kuat", "--json"])
    rec = json.loads(capsys.readouterr().out)
    assert code == 0 and rec["viral_score_actual"] == 9
    code = main(["review", "summary", "--json"])
    summary = json.loads(capsys.readouterr().out)
    assert code == 0 and summary["review_count"] == 1
