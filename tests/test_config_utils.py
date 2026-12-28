import shutil
import subprocess
from pathlib import Path

from clips_hamcuu.config import get_disk_free_gb, redact_secret_text
from clips_hamcuu.utils import (
    atomic_write_json,
    extract_youtube_id,
    format_section_time,
    is_url,
    probe_media,
    read_json,
    slugify,
)


def _make_synthetic_video(path: Path, seconds: int = 3) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg required"
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={seconds}:size=320x240:rate=25",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={seconds}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
    return path


def test_slugify_basic_and_max_len():
    assert slugify("Pembicara Bongkar Rahasia! #1") == "pembicara-bongkar-rahasia-1"
    assert len(slugify("a" * 80, max_len=40)) == 40
    assert slugify("!!!") == "clip"


def test_atomic_write_and_read_json(tmp_path: Path):
    target = tmp_path / "nested" / "data.json"
    atomic_write_json(target, {"halo": "dunia", "n": 42})
    assert read_json(target) == {"halo": "dunia", "n": 42}
    assert not target.with_suffix(".json.tmp").exists()


def test_redact_secret_text(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "super_secret_token_99999")
    raw = (
        "key=super_secret_token_99999 "
        "g=AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz1234 "
        "p=http://alice:hunter2@proxy.example.com:8080"
    )
    cleaned = redact_secret_text(raw)
    assert "super_secret_token_99999" not in cleaned
    assert "AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz1234" not in cleaned
    assert "hunter2" not in cleaned
    assert "[REDACTED]" in cleaned


def test_is_url_and_extract_youtube_id():
    assert is_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert is_url("http://youtu.be/dQw4w9WgXcQ")
    assert not is_url(r"D:\Videos\podcast.mp4")

    assert extract_youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://youtu.be/dQw4w9WgXcQ?t=10") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://www.youtube.com/live/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://www.youtube.com/embed/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_id(r"D:\Videos\podcast.mp4") is None


def test_format_section_time_and_disk_free():
    assert format_section_time(65.25) == "00:01:05.25"
    assert format_section_time(-5) == "00:00:00.00"
    assert get_disk_free_gb() > 0


def test_probe_media_synthetic(tmp_path: Path):
    vid = _make_synthetic_video(tmp_path / "sample with space.mp4", seconds=3)
    meta = probe_media(vid)
    assert 2.5 <= meta["duration_seconds"] <= 3.5
    assert meta["width"] == 320
    assert meta["height"] == 240
    assert meta["has_video"] is True
    assert meta["has_audio"] is True
    assert meta["file_size_bytes"] > 1000
