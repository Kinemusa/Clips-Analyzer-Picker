"""Append-only viral review log and compact memory summary for future clip analysis."""

from __future__ import annotations

import json
import re
import secrets
from collections import Counter
from pathlib import Path
from typing import Any

from clips_hamcuu.config import MEMORY_SUMMARY_PATH, REVIEWS_JSONL_PATH, REVIEWS_DIR
from clips_hamcuu.schemas import ReviewRecord
from clips_hamcuu.utils import atomic_write_json, atomic_write_text, now_iso, read_json


def _iter_records(path: Path | None = None) -> list[ReviewRecord]:
    target = path or REVIEWS_JSONL_PATH
    if not target.exists():
        return []
    records: list[ReviewRecord] = []
    for line_no, raw in enumerate(target.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            records.append(ReviewRecord.model_validate_json(raw))
        except Exception as exc:
            raise ValueError(f"Invalid review JSONL at line {line_no}: {exc}") from exc
    return records


def _read_job_artifacts(job_id: str) -> tuple[Path | None, Path | None, dict[str, Any]]:
    job_dir = Path(job_id)
    if not job_dir.is_dir():
        job_dir = REVIEWS_DIR.parent / "jobs" / job_id
    manifest_path = job_dir / "manifest.json"
    analysis_path = job_dir / "analysis.json"
    manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            manifest = read_json(manifest_path)
        except Exception:
            manifest = {}
    return (manifest_path if manifest_path.exists() else None, analysis_path if analysis_path.exists() else None, manifest)


def _find_clip(job_id: str, clip_ref: str) -> tuple[str, int, str, int | None, str, float]:
    manifest_path, analysis_path, manifest = _read_job_artifacts(job_id)
    clip_idx = 0
    clip_id = clip_ref
    clip_title = ""
    predicted: int | None = None
    source_id = ""
    duration = 0.0
    match = re.search(r"(?:clip[_-]?)?(\d+)", clip_ref, re.IGNORECASE)
    if match:
        clip_idx = int(match.group(1))
    clips = manifest.get("clips") or []
    if not clips and analysis_path and analysis_path.is_file():
        try:
            clips = read_json(analysis_path).get("clips") or []
        except Exception:
            clips = []
    for clip in clips:
        if not isinstance(clip, dict):
            continue
        idx = int(clip.get("clip_index") or 0)
        cid = str(clip.get("id") or f"clip_{idx:02d}")
        if clip_ref in {str(idx), cid, f"clip_{idx:02d}"} or (clip_idx and idx == clip_idx):
            clip_idx = idx
            clip_id = cid
            clip_title = str(clip.get("title") or "")
            predicted = clip.get("virality_score")
            duration = float(clip.get("duration_seconds") or 0.0)
            break
    source = manifest.get("source") or {}
    source_id = str(source.get("video_id") or "")
    return clip_id, clip_idx, clip_title, int(predicted) if predicted is not None else None, source_id, duration


def add_review(
    job_id: str,
    clip_ref: str,
    score: float,
    platform: str = "other",
    post_url: str = "",
    views: int | None = None,
    likes: int | None = None,
    notes: str = "",
    tags: list[str] | None = None,
    clip_title: str = "",
) -> ReviewRecord:
    viral_score = float(score)
    if not 1 <= viral_score <= 10:
        raise ValueError("viral score must be within 1..10")
    if views is not None and views < 0:
        raise ValueError("views must be >= 0")
    if likes is not None and likes < 0:
        raise ValueError("likes must be >= 0")

    clip_id, clip_index, inferred_title, predicted, source_id, duration = _find_clip(job_id, clip_ref)
    record = ReviewRecord(
        review_id=secrets.token_hex(6),
        reviewed_at=now_iso(),
        job_id=job_id,
        clip_id=clip_id,
        clip_index=clip_index,
        clip_title=clip_title or inferred_title,
        source_video_id=source_id,
        duration_seconds=duration,
        predicted_virality_score=predicted,
        viral_score_actual=viral_score,
        platform=platform,
        post_url=post_url,
        metrics={k: v for k, v in {"views": views, "likes": likes}.items() if v is not None},
        tags=[t.strip().lower() for t in (tags or []) if t.strip()],
        notes=notes.strip(),
    )

    REVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    # Validate the existing JSONL before replacing it; malformed content is preserved and rejected.
    previous = _iter_records()
    new_text = "".join(json.dumps(item.model_dump(), ensure_ascii=False) + "\n" for item in [*previous, record])
    atomic_write_text(REVIEWS_JSONL_PATH, new_text)

    # Update clip and manifest if they still exist.
    job_dir = Path(job_id)
    if not job_dir.is_dir():
        job_dir = REVIEWS_DIR.parent / "jobs" / job_id
    latest = {
        "review_id": record.review_id,
        "reviewed_at": record.reviewed_at,
        "viral_score_actual": record.viral_score_actual,
        "platform": record.platform,
        "post_url": record.post_url,
    }
    if job_dir.is_dir():
        for clip_json in (job_dir / "clips").glob("clip_*.json"):
            try:
                payload = read_json(clip_json)
                if str(payload.get("id", "")) == clip_id or int(payload.get("clip_index", -1)) == clip_index:
                    payload["latest_review"] = latest
                    atomic_write_json(clip_json, payload)
            except (ValueError, TypeError, json.JSONDecodeError):
                continue
        manifest_path = job_dir / "manifest.json"
        if manifest_path.is_file():
            try:
                payload = read_json(manifest_path)
                for clip in payload.get("clips", []):
                    if str(clip.get("id", "")) == clip_id or int(clip.get("clip_index", -1)) == clip_index:
                        clip["latest_review"] = latest
                atomic_write_json(manifest_path, payload)
            except (ValueError, TypeError, json.JSONDecodeError):
                pass

    render_memory_summary(_iter_records())
    return record


def list_reviews(
    job_id: str | None = None,
    min_score: float | None = None,
    max_score: float | None = None,
    limit: int = 50,
) -> list[ReviewRecord]:
    rows = _iter_records()
    if job_id:
        rows = [r for r in rows if r.job_id == job_id]
    if min_score is not None:
        rows = [r for r in rows if r.viral_score_actual >= min_score]
    if max_score is not None:
        rows = [r for r in rows if r.viral_score_actual <= max_score]
    return rows[-max(0, limit):] if limit > 0 else []


def summarize_reviews() -> dict[str, Any]:
    records = _iter_records()
    scores = [r.viral_score_actual for r in records]
    high = [r for r in records if r.viral_score_actual >= 8]
    low = [r for r in records if r.viral_score_actual <= 4]
    predicted_pairs = [r for r in records if r.predicted_virality_score is not None]
    tag_counts = Counter(tag for r in records for tag in r.tags)
    return {
        "review_count": len(records),
        "average_actual_score": round(sum(scores) / len(scores), 2) if scores else None,
        "high_score_count": len(high),
        "low_score_count": len(low),
        "top_tags": [{"tag": tag, "count": count} for tag, count in tag_counts.most_common(10)],
        "predicted_vs_actual": {
            "count": len(predicted_pairs),
            "average_predicted": round(sum(r.predicted_virality_score or 0 for r in predicted_pairs) / len(predicted_pairs), 2) if predicted_pairs else None,
            "average_actual": round(sum(r.viral_score_actual for r in predicted_pairs) / len(predicted_pairs), 2) if predicted_pairs else None,
        },
    }


def render_memory_summary(reviews: list[ReviewRecord]) -> str:
    if not reviews:
        text = "# Memori Review Viral Clips-Hamcuu\n\nBelum ada review. Tambahkan skor setelah klip dipublikasikan.\n"
        atomic_write_text(MEMORY_SUMMARY_PATH, text)
        return text
    high = [r for r in reviews if r.viral_score_actual >= 8]
    low = [r for r in reviews if r.viral_score_actual <= 4]
    avg = sum(r.viral_score_actual for r in reviews) / len(reviews)
    high_tags = Counter(tag for r in high for tag in r.tags)
    low_tags = Counter(tag for r in low for tag in r.tags)
    high_notes = [r.notes for r in high if r.notes][:5]
    low_notes = [r.notes for r in low if r.notes][:5]
    lines = [
        "# Memori Review Viral Clips-Hamcuu",
        "",
        f"Review terkumpul: **{len(reviews)}** | Rata-rata intensitas viral aktual: **{avg:.2f}/10**.",
        "",
        "## Pola klip dengan skor tinggi (8–10)",
        f"- Jumlah: {len(high)}",
        f"- Tag dominan: {', '.join(f'#{t} ({n})' for t, n in high_tags.most_common(8)) or 'belum cukup data'}",
    ]
    lines.extend(f"- Catatan: {note[:240]}" for note in high_notes)
    lines.extend(["", "## Pola klip dengan skor rendah (1–4)", f"- Jumlah: {len(low)}"])
    lines.append(f"- Tag dominan: {', '.join(f'#{t} ({n})' for t, n in low_tags.most_common(8)) or 'belum cukup data'}")
    lines.extend(f"- Catatan: {note[:240]}" for note in low_notes)
    lines.extend(["", "## Instruksi bagi analyzer/agent", "- Gunakan pola ini sebagai petunjuk editorial, bukan jaminan viral.", "- Bandingkan hook, pacing, tema, kejelasan payoff, dan platform sebelum memilih klip.", ""])
    text = "\n".join(lines)
    # Keep injected prompt memory compact while preserving recent notes.
    if len(text.encode("utf-8")) > 2500:
        text = text.encode("utf-8")[:2400].decode("utf-8", errors="ignore") + "\n\n_(diringkas agar tetap ringkas)_\n"
    atomic_write_text(MEMORY_SUMMARY_PATH, text)
    return text


def load_memory_summary() -> str:
    if not MEMORY_SUMMARY_PATH.is_file():
        return ""
    return MEMORY_SUMMARY_PATH.read_text(encoding="utf-8").strip()
