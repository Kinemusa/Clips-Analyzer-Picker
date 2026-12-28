---
name: clips-hamcuu
description: Use when selecting, rendering, and reviewing short video clips with Clips-Hamcuu. Generate job artifacts and HyperFrames handoff JSON.
---

# Clips-Hamcuu

Use this skill only when `clips-hamcuu` CLI is installed and available. This skill directory is prepared for `hamcuu_ceo` and `kilat_clip`; do not install or modify Hermes profiles without explicit approval.

## Defaults

- Input supports local video file or YouTube URL.
- Default analyzer is Gemini API (`GEMINI_API_KEY` in project `.env`). `mock` exists for deterministic pipeline tests, not real viral analysis.
- Local-agent flow uses `decompose` / `run --analyzer agent`, then agent writes `jobs/<job_id>/clips.json` and calls `render`.
- Render exports MP4 and JSON; HyperFrames is handoff target, not rendered by this CLI.
- `review` score ranges 1–10 and informs future analysis through `reviews/memory_summary.md`.
- Local transcription uses `faster-whisper` base, CPU int8. Narrow the range or provide subtitles for long videos.

## Commands

```bash
clips-hamcuu doctor --json
clips-hamcuu run "D:\\Videos\\podcast.mp4" --provider gemini --json
clips-hamcuu run "https://www.youtube.com/watch?v=VIDEO_ID" --provider gemini --background --json
clips-hamcuu decompose "D:\\Videos\\podcast.mp4" --subtitles "D:\\Videos\\podcast.srt" --json
clips-hamcuu status JOB_ID --json
clips-hamcuu render "jobs/JOB_ID/clips.json" --clean-for-hyperframes --json
clips-hamcuu review add JOB_ID --clip 1 --score 9 --platform instagram --views 12000 --likes 900 --notes "Hook kuat, payoff jelas" --tags "hook-kuat,pacing"
clips-hamcuu review summary --json
```

## Workflow

1. Run `doctor --json` to check Python, FFmpeg, disk space, and provider configuration.
2. For normal Gemini flow, set `GEMINI_API_KEY` in `D:\Projects\Clips-Hamcuu\.env`, then run `clips-hamcuu run <source> --provider gemini`.
3. For local-agent flow, run `clips-hamcuu decompose <source>` or `run <source> --analyzer agent`. Read `agent_brief.md` and `source_context.json`; write valid timestamps in `jobs/<job_id>/clips.json`; run `clips-hamcuu render jobs/<job_id>/clips.json`.
4. Job artifacts live in `jobs/<job_id>/`: `state.json`, `run.log`, `source_context.json`, `analysis.json`, `agent_brief.md`, `clips/*.mp4`, `clips/*.json`, `clips/*.words.json`, `manifest.json`, and `hyperframes_rows.json` as applicable.
5. Bring MP4 and JSON into HyperFrames. Check each clip's `hyperframes` object for 1080×1920, safe zones, caption/graphics tracks, font needs, and clip-relative word timings. Batch rows are in `hyperframes_rows.json`.
6. After publishing, add a 1–10 actual viral-intensity score with platform, views/likes, notes, and tags. Treat model `virality_score` as editorial estimate, not a guarantee.

## Background jobs

Use `--background`; CLI returns `job_id`, `pid`, `state_path`, and `log_path`. Poll with `status <job_id> --json`; inspect `run.log` for details. `cancel <job_id>` requests Windows process-tree termination.

## Safety

- Never paste API keys, cookies, or proxy credentials into chat or generated artifacts.
- Never use `mock` output as actual model prediction.
- Do not delete a job or source file without owner approval.
- Do not upload, publish, or message from an account without explicit approval.

## Troubleshooting

- `missing_api_key`: set `GEMINI_API_KEY` in project `.env` or use `--provider mock` only for pipeline tests.
- `no_audio_and_no_subtitles`: provide `--subtitles file.srt` for silent local video.
- `whisper_duration_limit`: provide subtitles, reduce range, or consciously set `--max-whisper-seconds 0`.
- NVENC probe failure: renderer falls back to CPU `libx264`.
- `awaiting_agent_clips`: write `clips.json` in the reported job directory, then run `render`.
