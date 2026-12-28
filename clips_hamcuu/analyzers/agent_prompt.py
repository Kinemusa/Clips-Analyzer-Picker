"""Local-agent brief generator, clips.json validator, and title/hashtag sanitizers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from clips_hamcuu.schemas import (
    AnalysisResult,
    AnalyzerInfo,
    ClipCandidate,
    SourceContext,
    SourceInfo,
)
from clips_hamcuu.utils import SCHEMA_VERSION, extract_youtube_id, is_url, make_local_video_id, probe_media


def lowercase_hashtags(text: str) -> str:
    if not text:
        return text
    return re.sub(r"#\w+", lambda m: m.group(0).lower(), text)


def sanitize_first_person_title(title: str, speaker_or_channel: str = "") -> str:
    """Replace accidental first-person framing (EN/ID) with third-person speaker attribution."""
    if not title:
        return title
    t = title.strip()
    speaker = speaker_or_channel.strip() if speaker_or_channel else ""
    subject = speaker if speaker else "The Speaker"

    t = re.sub(r"^why\s+i\s+think\b", f"{subject} Explains Why", t, flags=re.IGNORECASE)
    t = re.sub(r"^why\s+i\s+believe\b", f"{subject} Explains Why", t, flags=re.IGNORECASE)
    t = re.sub(r"^why\s+i\s+", f"Why {subject} ", t, flags=re.IGNORECASE)
    t = re.sub(r"^how\s+i\s+", f"How {subject} ", t, flags=re.IGNORECASE)
    t = re.sub(r"^what\s+i\s+think\b", f"{subject}'s Thoughts On", t, flags=re.IGNORECASE)
    t = re.sub(r"^what\s+i\s+learned\b", f"What {subject} Learned", t, flags=re.IGNORECASE)
    t = re.sub(r"^what\s+i\s+", f"What {subject} ", t, flags=re.IGNORECASE)
    t = re.sub(r"^when\s+i\s+", f"When {subject} ", t, flags=re.IGNORECASE)
    t = re.sub(r"^where\s+i\s+", f"Where {subject} ", t, flags=re.IGNORECASE)
    t = re.sub(
        r"^my\s+([a-zA-Z]+)",
        lambda m: f"{subject}'s {m.group(1)}" if speaker else f"The {m.group(1)}",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(
        r"^i\s+(tried|found|made|discovered|bought|quit|lost|learned|realized|spent|built|saw|went|started|joined|left|hate|love)\b",
        rf"{subject} \1",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"^i\s+was\b", f"{subject} Was", t, flags=re.IGNORECASE)
    t = re.sub(r"^i\s+am\b", f"{subject} Is", t, flags=re.IGNORECASE)
    t = re.sub(r"^i\s+have\b", f"{subject} Has", t, flags=re.IGNORECASE)
    t = re.sub(r"^i\s+had\b", f"{subject} Had", t, flags=re.IGNORECASE)
    t = re.sub(r"^i\s+got\b", f"{subject} Got", t, flags=re.IGNORECASE)
    t = re.sub(r"^i\s+think\b", f"{subject} Thinks", t, flags=re.IGNORECASE)
    t = re.sub(r"^i\s+believe\b", f"{subject} Believes", t, flags=re.IGNORECASE)

    indo_subject = speaker if speaker else "Host"
    t = re.sub(r"^(kenapa|mengapa)\s+(saya|aku|gue|gw)\s+", rf"\1 {indo_subject} ", t, flags=re.IGNORECASE)
    t = re.sub(r"^(cara|bagaimana)\s+(saya|aku|gue|gw)\s+", rf"Cara {indo_subject} ", t, flags=re.IGNORECASE)
    t = re.sub(r"^(alasan)\s+(saya|aku|gue|gw)\s+", rf"Alasan {indo_subject} ", t, flags=re.IGNORECASE)
    t = re.sub(
        r"^(saya|aku|gue|gw)\s+(mencoba|menemukan|membuat|yakin|berpikir|menyesal|kehilangan|belajar|mulai|berhenti)\b",
        rf"{indo_subject} \2",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"^(pendapat|opini)\s+(saya|aku|gue|gw)\b", rf"Opini {indo_subject}", t, flags=re.IGNORECASE)
    return t.strip()


def build_agent_brief(context: SourceContext, memory_summary: str = "") -> str:
    """Generate concise Markdown instructions for a local agent writing clips.json."""
    src = context.source
    opts = context.options
    line_count = len(context.transcript)
    clip_count_note = f"Target jumlah klip: {opts.target_clip_count}." if opts.target_clip_count else "Pilih 3-8 klip terkuat (atau proporsional dengan durasi video)."
    focus_note = f"\n- **Fokus khusus user:** {opts.focus_prompt}" if opts.focus_prompt else ""
    chunk_note = (
        f"\n- Transkrip berisi **{line_count} baris**. Untuk video panjang (>800 baris), baca bertahap per potongan agar konteks tidak penuh."
        if line_count > 800
        else f"\n- Transkrip berisi **{line_count} baris**."
    )
    memory_block = ""
    if memory_summary and memory_summary.strip():
        memory_block = f"\n## Memori Review Viral Sebelumnya (Skala 1-10)\n\n{memory_summary.strip()}\n"

    schema_example = {
        "schema_version": SCHEMA_VERSION,
        "job_id": context.job_id,
        "analyzer": {"mode": "agent", "provider": "local-agent", "model": "agent-current"},
        "summary": "Ringkasan 1-2 kalimat isi video #topik #clips",
        "clips": [
            {
                "clip_index": 1,
                "title": "Pembicara Bongkar Fakta Mengejutkan",
                "start_time": 12.0,
                "end_time": 42.0,
                "hook_time": 14.5,
                "virality_score": 88,
                "reason": "Opening kuat dengan angka konkret.",
                "key_quotes": ["Kutipan kunci dari klip."],
                "transcript": "Ringkasan atau teks penuh yang diucapkan dalam klip.",
                "title_suggestion": "Judul alternatif tanpa kata ganti orang pertama",
                "caption_suggestion": "Caption sosial media yang mengatribusikan ke pembicara.",
                "hashtag_suggestion": "#topik #shorts",
            }
        ],
    }

    return (
        f"# Agent Brief — Clips Analyzer Picker (`{context.job_id}`)\n\n"
        f"## Sumber Video\n"
        f"- **Judul:** {src.title or src.video_id}\n"
        f"- **Channel/Speaker:** {src.channel or '-'}\n"
        f"- **Tipe:** `{src.type}` | **Durasi:** `{src.duration_seconds:.1f}s`\n"
        f"- **Sumber transkrip:** `{context.transcript_source}`{chunk_note}\n"
        f"- **Target durasi klip:** `{opts.target_duration}` | {clip_count_note}{focus_note}\n"
        f"{memory_block}\n"
        f"## Aturan Pemilihan Klip\n"
        f"1. Setiap klip harus berada dalam `0 <= start_time < end_time <= {src.duration_seconds:.2f}`.\n"
        f"2. Mulai dan akhiri klip pada **batas kalimat**, jangan memotong di tengah kalimat.\n"
        f"3. Usahakan tidak overlap antar klip; prioritaskan momen ber-`engagement` tinggi bila heatmap tersedia.\n"
        f"4. **DILARANG** memakai kata ganti orang pertama (`I`, `me`, `my`, `saya`, `aku`, `gue`) pada `title` dan `title_suggestion`. Atribusikan ke pembicara/channel.\n"
        f"5. Isi `hook_time` di antara `start_time` dan `end_time`, dan tulis `reason` singkat mengapa klip dipilih.\n"
        f"6. Simpan hasil ke `jobs/{context.job_id}/clips.json`, lalu jalankan:\n"
        f"   `clips-hamcuu render jobs/{context.job_id}/clips.json --json`\n\n"
        f"## Format `clips.json`\n\n"
        f"Format penuh di bawah direkomendasikan; format minimal `{{ \"clips\": [...] }}` atau array `[...]` juga diterima selama `source_context.json` ada di folder job yang sama.\n\n"
        f"```json\n{json.dumps(schema_example, ensure_ascii=False, indent=2)}\n```\n"
    )


def _extract_transcript_slice(context: SourceContext | None, start: float, end: float) -> str:
    if not context or not context.transcript:
        return ""
    parts = [
        line.text.strip()
        for line in context.transcript
        if line.end > start and line.start < end and line.text.strip()
    ]
    return " ".join(parts).strip()


def _resolve_override_source(source_override: str) -> SourceInfo:
    raw = source_override.strip()
    if is_url(raw):
        vid = extract_youtube_id(raw) or "url_source"
        return SourceInfo(type="url", input=raw, canonical_path_or_url=raw, video_id=vid, title=vid)
    p = Path(raw)
    if not p.is_file():
        raise FileNotFoundError(f"Source override file not found: {p}")
    meta = probe_media(p)
    return SourceInfo(
        type="local",
        input=str(p),
        canonical_path_or_url=str(p.resolve()),
        video_id=make_local_video_id(p),
        title=p.stem,
        duration_seconds=meta["duration_seconds"],
        width=meta["width"],
        height=meta["height"],
        fps=meta["fps"],
        has_audio=meta["has_audio"],
    )


def load_and_validate_clips(
    path: Path,
    fallback_context: SourceContext | None = None,
    source_override: str | None = None,
) -> tuple[AnalysisResult, list[str]]:
    """
    Validate clips.json / analysis.json in full object, minimal {"clips": [...]}, or bare [...] form.
    Returns (AnalysisResult, warnings).
    """
    data: Any = json.loads(Path(path).read_text(encoding="utf-8"))
    warnings: list[str] = []

    if isinstance(data, list):
        raw_clips = data
        meta_obj: dict[str, Any] = {}
    elif isinstance(data, dict):
        raw_clips = data.get("clips")
        meta_obj = data
        if not isinstance(raw_clips, list):
            raise ValueError("clips JSON must be a list or an object with a 'clips' array.")
    else:
        raise ValueError("clips JSON must be an object or array.")

    if not raw_clips:
        raise ValueError("clips JSON contains no clips to render.")

    # Resolve source info
    source: SourceInfo | None = None
    if source_override:
        source = _resolve_override_source(source_override)
    elif isinstance(meta_obj.get("source"), dict):
        source = SourceInfo.model_validate(meta_obj["source"])
    elif fallback_context is not None:
        source = fallback_context.source
    else:
        raise ValueError("Missing source metadata: provide 'source' in clips JSON, source_context.json, or --source.")

    # Keep duration from fallback/probe if source duration is unknown
    if source.duration_seconds <= 0 and fallback_context and fallback_context.source.duration_seconds > 0:
        source = source.model_copy(update={"duration_seconds": fallback_context.source.duration_seconds})

    max_dur = source.duration_seconds if source.duration_seconds > 0 else None
    speaker = source.channel or ""

    validated: list[ClipCandidate] = []
    for i, item in enumerate(raw_clips, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Clip entry #{i} must be an object.")
        start_t = float(item["start_time"])
        end_t = float(item["end_time"])
        if start_t < 0:
            raise ValueError(f"Clip #{i} has negative start_time ({start_t}).")
        if end_t <= start_t:
            raise ValueError(f"Clip #{i} has end_time ({end_t}) <= start_time ({start_t}).")
        if max_dur is not None and end_t > max_dur + 0.5:
            raise ValueError(f"Clip #{i} end_time ({end_t}) exceeds source duration ({max_dur}).")
        if max_dur is not None and end_t > max_dur:
            end_t = max_dur

        raw_hook = item.get("hook_time")
        if raw_hook is None:
            hook_t = start_t
        else:
            hook_t = float(raw_hook)
            if hook_t < 0:
                raise ValueError(f"Clip #{i} has negative hook_time ({hook_t}).")
            if hook_t < start_t - 0.5 or hook_t > end_t + 0.5:
                raise ValueError(
                    f"Clip #{i} hook_time ({hook_t}) is outside clip range [{start_t}, {end_t}]."
                )
            hook_t = max(start_t, min(end_t, hook_t))

        title = sanitize_first_person_title(str(item.get("title") or f"Clip {i}"), speaker)
        title_sugg = sanitize_first_person_title(str(item.get("title_suggestion") or ""), speaker)
        hashtags = lowercase_hashtags(str(item.get("hashtag_suggestion") or ""))
        transcript_text = str(item.get("transcript") or "").strip()
        if not transcript_text:
            transcript_text = _extract_transcript_slice(fallback_context, start_t, end_t)

        score = int(item.get("virality_score", 75))
        score = max(1, min(100, score))

        validated.append(
            ClipCandidate(
                clip_index=int(item.get("clip_index") or i),
                title=title,
                start_time=round(start_t, 3),
                end_time=round(end_t, 3),
                hook_time=round(hook_t, 3),
                virality_score=score,
                reason=str(item.get("reason") or ""),
                key_quotes=[str(q) for q in (item.get("key_quotes") or [])],
                transcript=transcript_text,
                title_suggestion=title_sugg,
                caption_suggestion=str(item.get("caption_suggestion") or ""),
                hashtag_suggestion=hashtags,
            )
        )

    # Detect overlap warnings without failing
    ordered = sorted(validated, key=lambda c: (c.start_time, c.end_time))
    for prev, curr in zip(ordered, ordered[1:]):
        if curr.start_time < prev.end_time - 0.2:
            warnings.append(
                f"Overlap detected between clip {prev.clip_index} ({prev.start_time}-{prev.end_time}) "
                f"and clip {curr.clip_index} ({curr.start_time}-{curr.end_time})."
            )

    analyzer_raw = meta_obj.get("analyzer")
    if isinstance(analyzer_raw, dict):
        analyzer = AnalyzerInfo.model_validate(analyzer_raw)
    else:
        analyzer = AnalyzerInfo(mode="agent", provider="local-agent", model="agent-current")

    job_id = str(meta_obj.get("job_id") or (fallback_context.job_id if fallback_context else ""))
    result = AnalysisResult(
        schema_version=str(meta_obj.get("schema_version") or SCHEMA_VERSION),
        job_id=job_id,
        analyzer=analyzer,
        source=source,
        summary=str(meta_obj.get("summary") or ""),
        clips=validated,
        transcript=fallback_context.transcript if fallback_context else [],
    )
    return result, warnings
