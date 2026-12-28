"""Gemini and deterministic mock clip analyzers."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from clips_hamcuu.analyzers.agent_prompt import lowercase_hashtags, sanitize_first_person_title
from clips_hamcuu.analyzers.base import AnalyzeOptions
from clips_hamcuu.config import get_api_key, redact_secret_text
from clips_hamcuu.schemas import AnalysisResult, AnalyzerInfo, ClipCandidate, SourceContext


class MockAnalyzer:
    name = "mock"

    def analyze(self, context: SourceContext, options: AnalyzeOptions) -> AnalysisResult:
        dur = context.source.duration_seconds
        if dur <= 0:
            raise ValueError("mock_analyzer_requires_duration: source duration must be positive")
        target_count = options.target_clip_count or min(5, max(1, int(dur // 30) or 1))
        usable = max(0.1, dur - min(1.0, dur * 0.02))
        seg = usable / target_count
        candidates: list[ClipCandidate] = []
        transcript = context.transcript
        for idx in range(target_count):
            start = idx * seg
            end = min(usable, start + min(seg, _duration_to_seconds(options.target_duration, seg)))
            if end <= start:
                continue
            lines = [ln.text for ln in transcript if ln.end > start and ln.start < end and ln.text.strip()]
            title_base = lines[0][:68].strip(" .!?—-") if lines else f"Momen Menarik {idx + 1}"
            title = sanitize_first_person_title(title_base, context.source.channel)
            quote = " ".join(lines)[:360]
            candidates.append(
                ClipCandidate(
                    clip_index=idx + 1,
                    title=title,
                    start_time=round(start, 3),
                    end_time=round(end, 3),
                    hook_time=round(start + min(1.0, (end - start) / 4), 3),
                    virality_score=max(55, 82 - idx * 3),
                    reason="Mock analyzer: klip dibagi deterministik untuk uji pipeline; bukan prediksi viral nyata.",
                    key_quotes=lines[:2],
                    transcript=quote,
                    title_suggestion=title,
                    caption_suggestion=quote,
                    hashtag_suggestion=lowercase_hashtags("#shorts #podcast"),
                )
            )
        return AnalysisResult(
            job_id=context.job_id,
            analyzer=AnalyzerInfo(mode="mock", provider="mock", model="deterministic-v1"),
            source=context.source,
            summary="Hasil mock deterministik untuk validasi pipeline. Skor tidak mewakili prediksi nyata.",
            clips=candidates,
            transcript=context.transcript,
        )


def _duration_to_seconds(raw: str, fallback: float) -> float:
    s = (raw or "").strip().lower()
    try:
        if s.endswith("m"):
            return float(s[:-1]) * 60
        if s.endswith("s"):
            return float(s[:-1])
        if ":" in s:
            parts = [float(p) for p in s.split(":")]
            total = 0.0
            for p in parts:
                total = total * 60 + p
            return total
        return float(s)
    except (ValueError, TypeError):
        return fallback


class GeminiAnalyzer:
    name = "gemini"

    def __init__(self) -> None:
        self._client: Any = None
        self._key: str = ""

    def _get_client(self, override: str | None = None) -> Any:
        api_key = get_api_key(override)
        if not api_key:
            raise RuntimeError("missing_api_key: set GEMINI_API_KEY or pass an API key override.")
        if self._client is None or self._key != api_key:
            from google import genai

            self._client = genai.Client(api_key=api_key)
            self._key = api_key
        return self._client

    @staticmethod
    def _prompt(context: SourceContext, options: AnalyzeOptions) -> str:
        transcript_lines = context.transcript
        chunks = []
        chunk_size = 700
        for i in range(0, len(transcript_lines), chunk_size):
            lines = transcript_lines[i : i + chunk_size]
            chunks.append("\n".join(f"[{ln.start:.2f}-{ln.end:.2f}] (engagement={ln.engagement:.3f}) {ln.text}" for ln in lines))
        transcript_text = "\n".join(chunks) or "(transkrip kosong; pilih momen visual berdasarkan sumber jika memungkinkan)"
        target_count = options.target_clip_count or "3-8"
        focus = f"\nFokus user: {options.focus_prompt}" if options.focus_prompt else ""
        memory = f"\n\nMEMORI REVIEW VIDEO SEBELUMNYA (gunakan sebagai pembelajaran, jangan menyalin):\n{options.memory_summary}" if options.memory_summary else ""
        return f"""Analisis video untuk membuat klip vertikal pendek. Kembalikan HANYA JSON valid, tanpa markdown.

Sumber: {context.source.title}
Channel/pembicara: {context.source.channel}
Durasi: {context.source.duration_seconds:.2f} detik
Jumlah target: {target_count}
Durasi klip target: {options.target_duration}{focus}{memory}

Pilih momen yang punya hook cepat, payoff jelas, emosi/konflik/nilai praktis, dan berdiri sendiri. Hindari overlap dan potongan di tengah kalimat. Jangan menulis judul/caption dalam orang pertama (I/me/my/saya/aku/gue); atribusikan ke pembicara. Skor virality_score integer 1-100 adalah estimasi editorial, bukan jaminan performa.

Schema output:
{{"summary":"...","clips":[{{"clip_index":1,"title":"...","start_time":0.0,"end_time":30.0,"hook_time":1.0,"virality_score":80,"reason":"...","key_quotes":["..."],"transcript":"...","title_suggestion":"...","caption_suggestion":"...","hashtag_suggestion":"#topic"}}]}}

TRANSKRIP:
{transcript_text}
"""

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        cleaned = text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
        try:
            payload = json.loads(cleaned)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
            if not match:
                raise ValueError("gemini_invalid_json: response had no JSON object")
            payload = json.loads(match.group(0))
        if not isinstance(payload, dict) or not isinstance(payload.get("clips"), list):
            raise ValueError("gemini_invalid_json: response must contain a clips array")
        return payload

    def analyze(self, context: SourceContext, options: AnalyzeOptions) -> AnalysisResult:
        client = self._get_client(options.api_key)
        prompt = self._prompt(context, options)
        model = options.model or "gemini-2.5-flash"
        last_error: Exception | None = None
        response = None
        for attempt in range(3):
            try:
                response = client.models.generate_content(model=model, contents=prompt)
                break
            except Exception as exc:
                last_error = exc
                msg = str(exc).lower()
                if attempt < 2 and any(code in msg for code in ("429", "503", "404", "resource_exhausted", "unavailable")):
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"gemini_request_failed: {redact_secret_text(str(exc))[:500]}") from exc
        if response is None:
            raise RuntimeError(f"gemini_request_failed: {redact_secret_text(str(last_error))[:500]}")
        raw_text = getattr(response, "text", "") or ""
        payload = self._parse_json(raw_text)
        clips: list[ClipCandidate] = []
        for idx, item in enumerate(payload["clips"], 1):
            if not isinstance(item, dict):
                continue
            title = sanitize_first_person_title(str(item.get("title") or f"Clip {idx}"), context.source.channel)
            title_suggestion = sanitize_first_person_title(str(item.get("title_suggestion") or ""), context.source.channel)
            clips.append(
                ClipCandidate(
                    clip_index=int(item.get("clip_index") or idx),
                    title=title,
                    start_time=float(item.get("start_time", 0)),
                    end_time=float(item.get("end_time", 0)),
                    hook_time=float(item.get("hook_time", item.get("start_time", 0))),
                    virality_score=max(1, min(100, int(item.get("virality_score", 70)))),
                    reason=str(item.get("reason") or ""),
                    key_quotes=[str(x) for x in item.get("key_quotes", [])],
                    transcript=str(item.get("transcript") or ""),
                    title_suggestion=title_suggestion,
                    caption_suggestion=str(item.get("caption_suggestion") or ""),
                    hashtag_suggestion=lowercase_hashtags(str(item.get("hashtag_suggestion") or "")),
                )
            )
        return AnalysisResult(
            job_id=context.job_id,
            analyzer=AnalyzerInfo(mode="provider", provider="gemini", model=model),
            source=context.source,
            summary=str(payload.get("summary") or ""),
            clips=clips,
            transcript=context.transcript,
        )
