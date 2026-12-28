import json
from pathlib import Path

import pytest

from clips_hamcuu.analyzers.agent_prompt import (
    build_agent_brief,
    load_and_validate_clips,
    lowercase_hashtags,
    sanitize_first_person_title,
)
from clips_hamcuu.schemas import SourceContext, SourceInfo, TranscriptLine


def _sample_context() -> SourceContext:
    return SourceContext(
        job_id="20261228_120000_ab12",
        source=SourceInfo(
            type="local",
            input=r"D:\Videos\podcast.mp4",
            canonical_path_or_url=r"D:\Videos\podcast.mp4",
            video_id="local_abc123",
            title="Podcast Contoh",
            channel="BudiTalks",
            duration_seconds=120.0,
            width=1920,
            height=1080,
            fps=30.0,
            has_audio=True,
        ),
        transcript_source="manual_srt",
        transcript=[
            TranscriptLine(start=0.0, end=10.0, text="Kalimat pembuka menarik."),
            TranscriptLine(start=10.0, end=25.0, text="Inti pembahasan utama di sini."),
        ],
    )


def test_load_and_validate_full_minimal_and_list(tmp_path: Path):
    ctx = _sample_context()

    # Minimal {"clips": [...]}
    p_min = tmp_path / "min.json"
    p_min.write_text(
        json.dumps(
            {
                "clips": [
                    {
                        "title": "Why I Think Fokus Itu Penting",
                        "start_time": 0.0,
                        "end_time": 20.0,
                        "hook_time": 20.3,  # within 0.5s tolerance -> clamped
                        "virality_score": 90,
                        "hashtag_suggestion": "#Produktif #FOKUS",
                    },
                    {
                        "title": "Klip Overlap",
                        "start_time": 15.0,
                        "end_time": 40.0,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    res, warns = load_and_validate_clips(p_min, fallback_context=ctx)
    assert res.job_id == ctx.job_id
    assert res.clips[0].title == "BudiTalks Explains Why Fokus Itu Penting"
    assert res.clips[0].hook_time == 20.0
    assert res.clips[0].hashtag_suggestion == "#produktif #fokus"
    assert res.clips[0].transcript != ""
    assert any("Overlap" in w for w in warns)

    # Bare list [...]
    p_list = tmp_path / "list.json"
    p_list.write_text(
        json.dumps([{"title": "Klip Tunggal", "start_time": 5.0, "end_time": 25.0}]),
        encoding="utf-8",
    )
    res2, warns2 = load_and_validate_clips(p_list, fallback_context=ctx)
    assert len(res2.clips) == 1
    assert res2.clips[0].clip_index == 1
    assert warns2 == []


def test_load_and_validate_rejects_bad_timestamps(tmp_path: Path):
    ctx = _sample_context()

    bad_order = tmp_path / "bad_order.json"
    bad_order.write_text(json.dumps([{"title": "Bad", "start_time": 20, "end_time": 10}]), encoding="utf-8")
    with pytest.raises(ValueError, match="end_time"):
        load_and_validate_clips(bad_order, fallback_context=ctx)

    bad_dur = tmp_path / "bad_dur.json"
    bad_dur.write_text(json.dumps([{"title": "TooLong", "start_time": 10, "end_time": 150}]), encoding="utf-8")
    with pytest.raises(ValueError, match="duration"):
        load_and_validate_clips(bad_dur, fallback_context=ctx)

    bad_hook = tmp_path / "bad_hook.json"
    bad_hook.write_text(
        json.dumps([{"title": "BadHook", "start_time": 10, "end_time": 30, "hook_time": 50}]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="hook_time"):
        load_and_validate_clips(bad_hook, fallback_context=ctx)


def test_sanitize_and_lowercase_hashtags():
    assert sanitize_first_person_title("My Regret", "Andi") == "Andi's Regret"
    assert sanitize_first_person_title("I Built This", "Andi") == "Andi Built This"
    assert sanitize_first_person_title("Kenapa Saya Berhenti", "Andi") == "Kenapa Andi Berhenti"
    assert sanitize_first_person_title("Cara Aku Belajar", "Andi") == "Cara Andi Belajar"
    assert sanitize_first_person_title("Opini Gue Soal AI", "Andi") == "Opini Andi Soal AI"
    assert lowercase_hashtags("Cek #ViralVideo dan #PodcastID") == "Cek #viralvideo dan #podcastid"


def test_build_agent_brief_includes_rules_and_memory():
    ctx = _sample_context()
    brief = build_agent_brief(ctx, memory_summary="- Skor tinggi: hook < 3 detik")
    assert "orang pertama" in brief
    assert "clips.json" in brief
    assert "Skor tinggi: hook < 3 detik" in brief
    assert ctx.job_id in brief
