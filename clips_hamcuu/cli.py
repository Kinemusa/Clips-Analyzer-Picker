"""Command-line entry point for Clips-Hamcuu."""
from __future__ import annotations
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from clips_hamcuu import __version__
from clips_hamcuu.analyzers import get_analyzer, list_analyzers
from clips_hamcuu.analysis_output import write_analysis_document
from clips_hamcuu.analyzers.agent_prompt import build_agent_brief, load_and_validate_clips
from clips_hamcuu.analyzers.base import AnalyzeOptions
from clips_hamcuu.config import JOBS_DIR, get_api_key, get_disk_free_gb, load_env, redact_secret_text
from clips_hamcuu.jobs import create_job_dir, init_state, list_jobs, read_state, spawn_background_worker, update_state
from clips_hamcuu.reviews import add_review, list_reviews, summarize_reviews
from clips_hamcuu.schemas import AnalysisResult, DecomposeOptions, SourceContext
from clips_hamcuu.transcript import decompose_source
from clips_hamcuu.utils import atomic_write_json, read_json


def _emit(data: Any, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    elif isinstance(data, (dict, list)):
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        print(data)


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--job-id")
    parser.add_argument("--output-dir")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--subtitles")
    parser.add_argument("--range-start")
    parser.add_argument("--range-end")
    parser.add_argument("--target-duration", default="30s")
    parser.add_argument("--target-clip-count", type=int)
    parser.add_argument("--focus")
    parser.add_argument("--whisper-model", default="base")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--max-whisper-seconds", type=int, default=1800)
    parser.add_argument("--cookies")
    parser.add_argument("--proxy")
    parser.add_argument("--use-memory", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--clean-for-hyperframes", action="store_true")
    parser.add_argument("--keep-temp", action="store_true")
    parser.add_argument("--hwaccel", default="auto")
    parser.add_argument("--caption-style", default="clean")
    parser.add_argument("--font-family", default="Montserrat")
    parser.add_argument("--resolution", default="1080x1920")
    parser.add_argument("--provider", default="gemini")
    parser.add_argument("--model", default="gemini-2.5-flash")
    parser.add_argument("--api-key")


def _state_progress(job_dir: Path):
    def callback(stage: str, detail: str, pct: int) -> None:
        try:
            update_state(job_dir, status="running", stage=stage, detail=detail, progress_percent=pct)
        except Exception:
            pass
    return callback


def _do_decompose(args: argparse.Namespace, job_id: str, job_dir: Path):
    options = DecomposeOptions(target_duration=args.target_duration, target_clip_count=args.target_clip_count, range_start=args.range_start, range_end=args.range_end, focus_prompt=args.focus, whisper_model=args.whisper_model, language=args.language, subtitles_path=args.subtitles, max_whisper_seconds=args.max_whisper_seconds, cookies_path=args.cookies, proxy=args.proxy, use_memory=args.use_memory)
    context, words, word_cache_path = decompose_source(args.source, job_id, job_dir, options, _state_progress(job_dir))
    if args.use_memory:
        from clips_hamcuu.reviews import load_memory_summary
        memory = load_memory_summary()
    else:
        memory = ""
    brief = build_agent_brief(context, memory)
    (job_dir / "agent_brief.md").write_text(brief, encoding="utf-8")
    return context, word_cache_path


def _do_analyze(context: SourceContext, args: argparse.Namespace, job_dir: Path) -> AnalysisResult:
    memory = ""
    if args.use_memory:
        from clips_hamcuu.reviews import load_memory_summary
        memory = load_memory_summary()
    provider = getattr(args, "analyzer", None) if getattr(args, "analyzer", None) in {"mock", "gemini", "provider"} else args.provider
    analyzer = get_analyzer(provider)
    opts = AnalyzeOptions(provider=provider, model=args.model, api_key=args.api_key, target_duration=args.target_duration, target_clip_count=args.target_clip_count, focus_prompt=args.focus, memory_summary=memory)
    result = analyzer.analyze(context, opts)
    write_analysis_document(job_dir / "analysis.json", context, result)
    return result


def _do_render(analysis: AnalysisResult, args: argparse.Namespace, job_id: str, job_dir: Path, word_cache_path: Path | None = None):
    options = RenderOptions(resolution=args.resolution, caption_style=args.caption_style, font_family=args.font_family, hwaccel=args.hwaccel, clean_for_hyperframes=args.clean_for_hyperframes, keep_temp=args.keep_temp, whisper_model=args.whisper_model, language=args.language, source_path=analysis.source.canonical_path_or_url, cookies_path=args.cookies)
    manifest = render_job_clips(analysis, job_dir, options, word_cache_path, _state_progress(job_dir))
    update_state(job_dir, status=manifest.status, stage="completed", progress_percent=100, detail=f"Rendered {manifest.summary_stats.get('completed',0)} clip(s).", artifacts={"job_dir": str(job_dir.resolve()), "manifest": str((job_dir / 'manifest.json').resolve()), "hyperframes_rows": str((job_dir / 'hyperframes_rows.json').resolve())})
    return manifest


def _background_args(args: argparse.Namespace) -> list[str]:
    # Build from parsed values, not sys.argv: callers/tests may invoke main(argv) directly.
    argv = [args.command]
    if getattr(args, "source", None):
        argv.append(args.source)
    if args.command == "run":
        argv.extend(["--analyzer", getattr(args, "analyzer", "provider")])
    for name, flag in (
        ("subtitles", "--subtitles"), ("range_start", "--range-start"), ("range_end", "--range-end"),
        ("target_duration", "--target-duration"), ("target_clip_count", "--target-clip-count"),
        ("focus", "--focus"), ("whisper_model", "--whisper-model"), ("language", "--language"),
        ("max_whisper_seconds", "--max-whisper-seconds"), ("cookies", "--cookies"), ("proxy", "--proxy"),
        ("hwaccel", "--hwaccel"), ("caption_style", "--caption-style"), ("font_family", "--font-family"),
        ("resolution", "--resolution"), ("provider", "--provider"), ("model", "--model"), ("api_key", "--api-key"),
    ):
        value = getattr(args, name, None)
        if value is not None:
            argv.extend([flag, str(value)])
    for name, flag in (("output_dir", "--output-dir"), ("job_id", "--job-id")):
        value = getattr(args, name, None)
        if value:
            argv.extend([flag, str(value)])
    if getattr(args, "use_memory", True) is False:
        argv.append("--no-use-memory")
    if getattr(args, "clean_for_hyperframes", False):
        argv.append("--clean-for-hyperframes")
    if getattr(args, "keep_temp", False):
        argv.append("--keep-temp")
    argv.append("--json")
    return argv


def _handle_source_command(args: argparse.Namespace, command: str) -> int:
    job_id, job_dir = create_job_dir(args.job_id, Path(args.output_dir) if args.output_dir else None)
    state = init_state(job_id, command, job_dir, "queued")
    if args.background and os.environ.get("CLIPS_HAMCUU_WORKER") != "1":
        os.environ["CLIPS_HAMCUU_WORKER"] = "1"
        worker_argv = _background_args(args)
        if "--job-id" not in worker_argv:
            worker_argv.extend(["--job-id", job_id])
        if "--output-dir" not in worker_argv:
            worker_argv.extend(["--output-dir", str(job_dir.resolve())])
        result = spawn_background_worker(worker_argv, job_dir)
        update_state(job_dir, pid=result["pid"], status="queued", stage="queued", detail="Background worker spawned.")
        _emit(result, args.json)
        return 0
    update_state(job_dir, status="running", stage="starting")
    try:
        context = None
        word_cache_path = None
        if command in {"decompose", "run", "analyze"} and not Path(args.source).name == "source_context.json":
            context, word_cache_path = _do_decompose(args, job_id, job_dir)
        if command == "decompose":
            update_state(job_dir, status="awaiting_agent_clips", stage="decomposed", progress_percent=100, detail="Agent brief ready; write selected moments into analysis.json.")
            _emit({"job_id": job_id, "status": "awaiting_agent_clips", "source_context": str(job_dir / "source_context.json"), "agent_brief": str(job_dir / "agent_brief.md")}, args.json)
            return 0
        if command == "run" and args.analyzer == "agent":
            update_state(job_dir, status="awaiting_agent_clips", stage="decomposed", progress_percent=100, detail="Agent brief ready; write selected moments into analysis.json.")
            _emit({"job_id": job_id, "status": "awaiting_agent_clips", "source_context": str(job_dir / "source_context.json"), "agent_brief": str(job_dir / "agent_brief.md")}, args.json)
            return 0
        if command == "run":
            result = _do_analyze(context, args, job_dir)
            update_state(job_dir, status="completed", stage="analyzed", progress_percent=100, artifacts={"analysis": str((job_dir / 'analysis.json').resolve())})
            _emit({"job_id": job_id, "analysis": str(job_dir / "analysis.json"), "clip_count": len(result.clips)}, args.json)
            return 0
        # decompose and analyze are the only source-processing commands; both write JSON/analysis context only.
        if command == "analyze":
            if context is None:
                context = SourceContext.model_validate(read_json(Path(args.source)))
            result = _do_analyze(context, args, job_dir)
            update_state(job_dir, status="completed", stage="analyzed", progress_percent=100, artifacts={"analysis": str((job_dir / 'analysis.json').resolve())})
            _emit({"job_id": job_id, "analysis": str(job_dir / "analysis.json"), "clip_count": len(result.clips)}, args.json)
            return 0
        analysis = _do_analyze(context, args, job_dir)
        manifest = _do_render(analysis, args, job_id, job_dir, word_cache_path)
        _emit({"job_id": job_id, "status": manifest.status, "manifest": str(job_dir / "manifest.json"), "hyperframes_rows": str(job_dir / "hyperframes_rows.json"), "clip_count": len(manifest.clips)}, args.json)
        return 0 if manifest.status != "failed" else 1
    except Exception as exc:
        message = redact_secret_text(str(exc))
        update_state(job_dir, status="failed", stage="failed", error=message, detail=message)
        print(message, file=sys.stderr)
        if args.json:
            _emit({"job_id": job_id, "status": "failed", "error": message}, True)
        return 1


def _handle_render(args: argparse.Namespace) -> int:
    artifact = Path(args.clips_json)
    job_id = args.job_id
    job_dir = Path(args.output_dir) if args.output_dir else None
    if job_dir is None and job_id:
        job_dir = JOBS_DIR / job_id
    if job_dir is None:
        from clips_hamcuu.jobs import infer_existing_job_dir
        found_id, found_dir = infer_existing_job_dir(artifact)
        job_id, job_dir = found_id, found_dir
    if job_dir is None:
        job_id, job_dir = create_job_dir(job_id)
    if not job_id:
        job_id = job_dir.name
    state_path = job_dir / "state.json"
    if not state_path.exists():
        init_state(job_id, "render", job_dir, "running")
    fallback = None
    ctx_path = job_dir / "source_context.json"
    if ctx_path.exists():
        fallback = SourceContext.model_validate(read_json(ctx_path))
    try:
        analysis, warnings = load_and_validate_clips(artifact, fallback_context=fallback, source_override=args.source)
        analysis.job_id = job_id
        if warnings:
            print("Warnings: " + "; ".join(warnings), file=sys.stderr)
        atomic_write_json(job_dir / "analysis.json", analysis.model_dump())
        manifest = _do_render(analysis, args, job_id, job_dir, Path(fallback.word_cache_path) if fallback and fallback.word_cache_path else None)
        _emit({"job_id": job_id, "status": manifest.status, "manifest": str(job_dir / "manifest.json"), "clip_count": len(manifest.clips)}, args.json)
        return 0
    except Exception as exc:
        message = redact_secret_text(str(exc))
        update_state(job_dir, status="failed", stage="failed", error=message, detail=message)
        print(message, file=sys.stderr)
        if args.json:
            _emit({"job_id": job_id, "status": "failed", "error": message}, True)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clips-analyzer-picker")
    parser.add_argument("--version", action="version", version=f"clips-analyzer-picker {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor"); doctor.add_argument("--json", action="store_true")
    for name in ("decompose", "analyze", "run"):
        p = sub.add_parser(name); p.add_argument("source"); _common(p)
        if name == "run": p.add_argument("--analyzer", choices=["provider", "agent", "mock", "gemini"], default="provider")
    status = sub.add_parser("status"); status.add_argument("job_id"); status.add_argument("--json", action="store_true")
    listing = sub.add_parser("list-jobs"); listing.add_argument("--limit", type=int, default=20); listing.add_argument("--json", action="store_true")
    cancel = sub.add_parser("cancel"); cancel.add_argument("job_id"); cancel.add_argument("--json", action="store_true")
    review = sub.add_parser("review"); rsub = review.add_subparsers(dest="review_command", required=True)
    add = rsub.add_parser("add"); add.add_argument("job_id"); add.add_argument("--clip", required=True); add.add_argument("--score", type=float, required=True); add.add_argument("--platform", default="other"); add.add_argument("--url", default=""); add.add_argument("--views", type=int); add.add_argument("--likes", type=int); add.add_argument("--notes", default=""); add.add_argument("--tags", default=""); add.add_argument("--json", action="store_true")
    ls = rsub.add_parser("list"); ls.add_argument("--job-id"); ls.add_argument("--min-score", type=float); ls.add_argument("--max-score", type=float); ls.add_argument("--limit", type=int, default=50); ls.add_argument("--json", action="store_true")
    sm = rsub.add_parser("summary"); sm.add_argument("--json", action="store_true")
    return parser


# Legacy renderer entry point intentionally removed from product CLI.


def doctor() -> dict[str, Any]:
    import importlib.util
    import platform
    from clips_hamcuu.renderer import detect_hardware_support
    return {"version": __version__, "python": platform.python_version(), "ffmpeg": shutil.which("ffmpeg") or "missing", "ffprobe": shutil.which("ffprobe") or "missing", "yt_dlp": importlib.util.find_spec("yt_dlp") is not None, "faster_whisper": importlib.util.find_spec("faster_whisper") is not None, "gemini_api_key_configured": bool(get_api_key()), "disk_d_free_gb": get_disk_free_gb(), "encoders": detect_hardware_support()}


def main(argv: list[str] | None = None) -> int:
    load_env()
    args = build_parser().parse_args(argv)
    if args.command == "doctor":
        _emit(doctor(), args.json); return 0
    if args.command in {"decompose", "analyze", "run"}:
        return _handle_source_command(args, args.command)
    if args.command == "render":
        # argparse positional name differs from handler
        args.clips_json = args.clips_json
        return _handle_render(args)
    if args.command == "status":
        _emit(read_state(args.job_id).model_dump(), args.json); return 0
    if args.command == "list-jobs":
        _emit([x.model_dump() for x in list_jobs(args.limit)], args.json); return 0
    if args.command == "cancel":
        from clips_hamcuu.jobs import cancel_job
        _emit(cancel_job(args.job_id).model_dump(), args.json); return 0
    if args.command == "review":
        if args.review_command == "add":
            rec = add_review(args.job_id, args.clip, args.score, args.platform, args.url, args.views, args.likes, args.notes, [x for x in args.tags.split(",") if x.strip()])
            _emit(rec.model_dump(), args.json); return 0
        if args.review_command == "list":
            _emit([x.model_dump() for x in list_reviews(args.job_id, args.min_score, args.max_score, args.limit)], args.json); return 0
        _emit(summarize_reviews(), args.json); return 0
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
