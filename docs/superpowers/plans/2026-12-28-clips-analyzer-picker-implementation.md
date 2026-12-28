# Clips Analyzer Picker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor existing Clips-Hamcuu MVP into `Clips Analyzer Picker`, a CLI that analyzes a source video and outputs one complete JSON containing the selected range, full transcript, and selected moments, without rendering or producing MP4s.

**Architecture:** Keep Python package and project directory to preserve existing paths, but rename CLI/package metadata and user-facing docs. Reuse existing ingest, transcript, Gemini/local-agent, jobs, and review logic where compatible. Replace render output path with a JSON assembly/validation path: source context carries complete transcript with source-relative seconds and timecodes; final `analysis.json` combines it with selected moments, their timecodes, and transcript indexes. Do not delete or mutate existing job artifacts.

**Tech Stack:** Python 3.14.7, argparse, Pydantic 2, faster-whisper + PyAV 18.1.1, pytest, FFmpeg/ffprobe only for source probe/audio extraction (no MP4 rendering).

**Spec:** `D:\Projects\Clips-Hamcuu\docs\superpowers\specs\2026-12-28-clips-analyzer-picker-design.md`

## Global Constraints

- Preserve project path `D:\Projects\Clips-Hamcuu` and all existing job artifacts.
- New product/CLI name: `Clips Analyzer Picker` / `clips-analyzer-picker`.
- No product command may render or emit MP4s; retain old files untouched.
- Default analyzed range: 900 seconds from selected start (or source start), clipped to source duration; max selected range length: 1800 seconds, independent of source timestamp position.
- Range limits apply to Whisper extraction/transcription and the transcript supplied for analysis.
- Final JSON contains full transcript and clip candidates; each transcript line and candidate uses source-relative seconds and `HH:MM:SS.mmm` timecodes.
- Do not include render/crop/output video fields or secrets in JSON.
- Preserve local-agent workflow; `mock` remains test-only, not a local LLM.
- No Hermes profile changes or skill installation in this change.

## Review Focus

1. **Offset range on long video:** selecting 00:30:00–00:45:00 must pass only that 15-minute range to audio extraction and keep timestamps source-relative; test in Task 1.
2. **Boundary at duration:** source shorter than 15 minutes must clamp default end to source duration; explicit end past EOF must clamp safely or reject clearly (choose reject for explicit range); test in Task 1.
3. **Accidental legacy render path:** `run`, `analyze`, and agent handoff must not invoke renderer or create MP4; test in Task 3.
4. **Old job compatibility:** reading old `source_context.json` without timecodes must regenerate/derive them without rewriting or deleting old files; test in Task 2.
5. **Large complete transcript:** output serialization must preserve every transcript line and valid indexes without truncation; test in Task 2.

---

### Task 1: Range Parsing and Source-Relative Timecodes

**Files:**
- Modify: `clips_hamcuu/utils.py`
- Modify: `clips_hamcuu/schemas.py`
- Modify: `clips_hamcuu/transcript.py`
- Test: `tests/test_time_range.py`
- Modify: `tests/test_ingest_transcript.py`

**Interfaces:**
- Add `parse_time_seconds(value: str | float | int) -> float` and `format_timecode(seconds: float) -> str` in `utils.py`.
- Add `resolve_analysis_range(source_duration: float, range_start: str | float | None, range_end: str | float | None, default_seconds: int = 900, max_seconds: int = 1800) -> tuple[float, float]` in `transcript.py`.
- `DecomposeOptions.range_start/range_end` accept numeric or timecode inputs after CLI parsing, but resolved values saved to context remain numeric seconds.
- Explicit range length >1800 seconds errors; explicit end beyond source duration errors; omitted end means start+900 clipped to source duration.

- [ ] Add tests for seconds and `HH:MM:SS[.mmm]` parsing; `00:30:00–00:45:00` valid; a 35-minute span rejected; start-offset default is 15 minutes; short sources clamp default end; explicit end beyond EOF rejected; timecode formatting carries milliseconds correctly.
- [ ] Run focused tests and observe expected failure.
- [ ] Implement parser/range helper and store resolved absolute source times.
- [ ] Run focused tests; verify only selected audio range is passed to extraction and transcript times add source offset.

### Task 2: Complete JSON Contract

**Files:**
- Modify: `clips_hamcuu/schemas.py`
- Modify: `clips_hamcuu/transcript.py`
- Modify: `clips_hamcuu/analyzers/agent_prompt.py`
- Modify: `clips_hamcuu/analyzers/gemini.py`
- Create: `clips_hamcuu/analysis_output.py`
- Test: `tests/test_analysis_output.py`

**Interfaces:**
- `analysis_output.py`: `build_analysis_document(context: SourceContext, result: AnalysisResult) -> dict[str, Any]`; `write_analysis_document(path: Path, context: SourceContext, result: AnalysisResult) -> Path`.
- Transcript line output: stable `index`, `start_seconds`, `end_seconds`, `start_timecode`, `end_timecode`, `text`.
- Clip output: candidate title, start/end/hook in seconds + timecodes, `transcript_indexes`, `transcript_excerpt`, reason, editorial score; no render fields.
- The final document includes complete transcript, provider/analyzer identification, source and analyzed range.

- [ ] Test full transcript retention, indexed overlap mapping, source-relative timecodes, candidate hook, and absence of `video_path`, `width`, `height`, `fps`, `encoder_used`, `render_settings`, `hyperframes`, and MP4 outputs.
- [ ] Test loading legacy contexts with no timecode fields derives times without changing input file bytes.
- [ ] Test output with at least 10,000 transcript rows serializes without dropping rows or dangling indexes.
- [ ] Run focused tests and observe expected failure; implement builder/writer and adapt analyzers to return candidate data only; rerun focused tests.

### Task 3: JSON-Only CLI, Product Rename, and Background State

**Files:**
- Modify: `pyproject.toml`
- Modify: `clips_hamcuu/cli.py`
- Modify: `clips_hamcuu/jobs.py`
- Modify: `clips_hamcuu/__init__.py`
- Modify: `tests/test_cli_jobs.py`
- Modify: `.env.example`

**Interfaces:**
- CLI entry point: `clips-analyzer-picker = "clips_hamcuu.cli:main"`; retain old `clips-hamcuu` command as a compatibility alias for existing scripts only.
- Main commands: `doctor`, `analyze`, `decompose`, `status`, `list-jobs`, `cancel`, `review`. Remove `render` and rendering switches from parser; `run` produces JSON only (Gemini or `--analyzer agent`).
- Output completion includes path to `analysis.json`, job ID, range, and count; no renderer calls.

- [ ] Add CLI tests asserting new executable name, old alias compatibility, parser rejects `render`, `run --analyzer mock` and local-agent handoff produce JSON only, background job reaches completed/awaiting-agent state without MP4.
- [ ] Run focused tests and observe expected failures.
- [ ] Refactor command dispatch to analyze only; remove renderer imports/use and render-only flags; preserve job/status/background/review behavior.
- [ ] Reinstall editable package and run focused integration tests plus installed command `clips-analyzer-picker doctor --json`.

### Task 4: README and Agent Skill

**Files:**
- Modify: `README.md`
- Modify: `skill/clips-hamcuu/SKILL.md`
- Create: `skill/clips-analyzer-picker/SKILL.md`
- Modify: `clips-hamcuu.cmd` or replace with `clips-analyzer-picker.cmd`
- Test: `tests/test_smoke.py`

- [ ] Document JSON-only flow, full transcript, dual time formats, range default/max semantics, local Whisper vs agent selection, and no-render boundary.
- [ ] Add smoke test invoking new CLI on synthetic local source with subtitles and validating one full `analysis.json` without MP4.
- [ ] Run full suite, installed CLI smoke, `doctor --json`, and verify old `jobs/` files remain unchanged.

## Execution Handoff

Use the previously selected Native execution style: implement task-by-task in this session with TDD and a final review. Do not install skill into Hermes profiles or edit profile configuration.
