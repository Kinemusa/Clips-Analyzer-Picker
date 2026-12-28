# Clips-Hamcuu Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Membangun aplikasi CLI headless `Clips-Hamcuu` di `D:\Projects\Clips-Hamcuu` (berbasis metode backend Cheat Clip PRO, tanpa UI dulu) yang menerima URL YouTube atau video lokal, mendukung 2 mode analisis (default Gemini + `mock`, dan local agent), berjalan di foreground maupun background, menghasilkan MP4 + JSON siap **HyperFrames**, menyimpan memori **`review` (skala 1–10)**, dan menyediakan `SKILL.md` untuk **`hamcuu_ceo`** dan **`kilat_clip`**.

**Architecture:** Pisahkan logika inti dari FastAPI ke paket Python `clips_hamcuu/` di `D:\Projects\Clips-Hamcuu` dengan satu sumber kebenaran direktori job `jobs/<job_id>/`. `decompose` mengekstrak metadata + transkrip (7-tier YouTube / SRT-VTT-TXT / `faster-whisper` lokal) menjadi `source_context.json` + `agent_brief.md`; `analyze` memanggil registry `ClipAnalyzer` (`gemini` / `mock`) untuk menghasilkan `analysis.json`; `render` memvalidasi `clips.json`/`analysis.json` (format penuh maupun minimal, mewarisi `job_id`), merender MP4 1080×1920 via `renderer.py` (refaktor `backend/video_engine.py`), dan membangun blok JSON `hyperframes` + `.words.json` + `hyperframes_rows.json`. Subcommand `review` mencatat skor viral 1–10 ke `reviews/reviews.jsonl` dan meregenerasi `reviews/memory_summary.md` yang otomatis disuntikkan ke prompt analisis.

**Tech Stack:** Python 3.14.7 (venv di `D:\Projects\Clips-Hamcuu\.venv`), `argparse` (stdlib), `pydantic`, `python-dotenv`, `requests`, `yt-dlp`, `youtube-transcript-api`, `google-genai`, `opencv-python`, `Pillow`, `faster-whisper` (`base`, `compute_type="int8"`, `device="cpu"`), `pytest`, `ffmpeg`/`ffprobe` (sistem).

**Spec:** `D:\Projects\Clips-Hamcuu\docs\superpowers\specs\2026-12-28-clips-hamcuu-design.md`

## Global Constraints

- Target folder proyek: `D:\Projects\Clips-Hamcuu`; **jangan** ubah atau hapus file di `D:\Clips\Tools\cheat-clip-pro-master`.
- Disk `C:` tersisa ~6.7 GB (95% penuh), `D:` tersisa ~31 GB: semua `.venv`, cache pip/HF/Whisper, temp, dan export **wajib** di drive `D:` (`D:\Projects\Clips-Hamcuu\.cache\...`).
- Host hanya punya Python **3.14.7** (64-bit) dan Python 2.7 lama — tidak ada Python 3.11/3.12; semua perintah pip/venv pakai `C:/Users/Hamcuu/AppData/Local/Python/pythoncore-3.14-64/python.exe` dan `D:/Projects/Clips-Hamcuu/.venv/Scripts/python.exe`.
- Engine transkripsi lokal: **`faster-whisper` (`base`, `compute_type="int8"`, `device="cpu"`)** — tanpa `torch`/`openai-whisper`/`fastapi`/`uvicorn`.
- Sumber kebenaran folder job: `D:\Projects\Clips-Hamcuu\jobs\<job_id>\` (kecuali `--output-dir` / `--job-id`).
- Semua output JSON ditulis atomik (`.tmp` → `os.replace`) dan memuat `schema_version: "1.0"`.
- Tidak ada `shell=True` saat memanggil `ffmpeg`/`ffprobe`/`yt-dlp`, dan **tidak pernah** menulis `GEMINI_API_KEY`, `SUPADATA_API_KEYS`, `cookies`, atau `proxy` berkredensial ke JSON output atau log.
- Hardware host: Intel i5-8265U, RAM 8 GB, NVIDIA MX230 — wajib fallback CPU `libx264` tanpa error fatal bila NVENC tidak tersedia.
- Skill `clips-hamcuu` (`SKILL.md`) hanya disiapkan untuk **`hamcuu_ceo`** dan **`kilat_clip`** (tidak menyentuh profil lain); jangan ubah `config.yaml` profil lain.
- `hyperframes_rows.json` hanya boleh memuat nilai primitif (`str`, `int`, `float`, `bool`) — tanpa `null`, `dict`, atau `list` — agar kompatibel dengan `npx hyperframes render --batch`.

## Review Focus

1. **Wheel `faster-whisper`/`ctranslate2` pada Python 3.14.7 Windows** — jika wheel biner belum tersedia saat `pip install`, jangan gagal diam-diam: verifikasi import `faster_whisper`, `ctranslate2`, `cv2`, `google.genai` di Task 1 dan laporkan jika ada paket yang gagal build agar user bisa memutuskan langkah fallback.
2. **Input `clips.json` minimal dari agent lokal (tanpa `source` / `clip_index` / field opsional)** — `render` harus bisa memvalidasi `{ "clips": [...] }` atau array `[...]` selama `--source` atau `job_id` menuju `source_context.json` ada, dan menolak timestamp di luar `0..duration` atau `end <= start` dengan pesan jelas.
3. **Video lokal tanpa audio & tanpa `--subtitles`** — `decompose` harus gagal cepat dengan kode error `no_audio_and_no_subtitles` tanpa menjalankan `faster-whisper`.
4. **Path Windows dengan spasi / titik dua saat FFmpeg render subtitle ASS & overlay PNG** — `ass=` filter harus dijalankan dengan `cwd=tmp_dir` dan nama file relatif (atau drive escaping) supaya FFmpeg tidak gagal parsing path Windows.
5. **Background worker & `cancel` di Windows + `reviews.jsonl` corruption safety** — `run --background` harus mengembalikan `{job_id, pid, state_path, log_path}` tanpa memblokir stdout; `cancel` menghentikan process tree (`taskkill /T /F /PID`) dan menandai `cancelled`; `review add` wajib menolak skor di luar `[1, 10]` dan tidak merusak `reviews.jsonl` jika dipanggil berulang.

---

### Task 1: Scaffolding Proyek, Aset, Venv Drive `D:`, dan `config.py` / `utils.py`

**Files:**
- Create: `D:\Projects\Clips-Hamcuu\pyproject.toml`
- Create: `D:\Projects\Clips-Hamcuu\requirements.txt`
- Create: `D:\Projects\Clips-Hamcuu\.env.example`
- Create: `D:\Projects\Clips-Hamcuu\.gitignore`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\__init__.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\config.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\utils.py`
- Copy: `D:\Clips\Tools\cheat-clip-pro-master\backend\fonts\*` → `D:\Projects\Clips-Hamcuu\assets\fonts\`
- Copy: `D:\Clips\Tools\cheat-clip-pro-master\backend\haarcascade_frontalface_default.xml` → `D:\Projects\Clips-Hamcuu\assets\haarcascade_frontalface_default.xml`
- Test: `D:\Projects\Clips-Hamcuu\tests\test_config_utils.py`

**Interfaces:**
- Produces:
  - `config.py`: `PROJECT_ROOT: Path`, `ASSETS_DIR: Path`, `FONTS_DIR: Path`, `CASCADE_PATH: Path`, `JOBS_DIR: Path`, `REVIEWS_DIR: Path`, `CACHE_DIR: Path`, `DEFAULT_COOKIES_PATH: Path`, `ensure_runtime_dirs() -> None`, `load_env() -> None`, `get_api_key(override: str | None = None) -> str`, `get_supadata_keys() -> list[str]`, `get_proxy_url(override: str | None = None) -> str | None`, `get_effective_cookies_path(override: str | None = None) -> Path | None`, `redact_secret_text(text: str) -> str`, `get_disk_free_gb(path: Path) -> float`
  - `utils.py`: `SCHEMA_VERSION = "1.0"`, `now_iso() -> str`, `generate_job_id() -> str`, `slugify(text: str, max_len: int = 40) -> str`, `atomic_write_json(path: Path, data: Any) -> Path`, `atomic_write_text(path: Path, text: str) -> Path`, `read_json(path: Path) -> Any`, `is_url(source: str) -> bool`, `extract_youtube_id(url: str) -> str | None`, `format_section_time(seconds: float) -> str`, `probe_media(path: Path) -> dict[str, Any]`

- [ ] **Step 1: Buat struktur folder, salin aset, buat `pyproject.toml`, `requirements.txt`, `.env.example`, `.gitignore`**
  - `requirements.txt` berisi: `pydantic>=2.0`, `python-dotenv`, `requests`, `yt-dlp`, `youtube-transcript-api`, `google-genai`, `opencv-python<5.0.0`, `Pillow`, `faster-whisper`, `pytest`.
  - `pyproject.toml` mendefinisikan package `clips_hamcuu` dengan `[project.scripts] clips-hamcuu = "clips_hamcuu.cli:main"`.
  - `.env.example` berisi placeholder `GEMINI_API_KEY`, `SUPADATA_API_KEYS`, `PROXY_URL`, `WEBSHARE_USERNAME`, `WEBSHARE_PASSWORD`, `WEBSHARE_LOCATIONS`.
  - Aset font & haarcascade disalin dari repo asal (repo asal tidak diubah).
- [ ] **Step 2: Buat `.venv` di `D:\Projects\Clips-Hamcuu\.venv` dengan seluruh cache pip/HF diarahkan ke `D:\Projects\Clips-Hamcuu\.cache\`, install dependencies + `pip install -e . --no-deps`, lalu verifikasi import**
  - Run: `PIP_CACHE_DIR="D:/Projects/Clips-Hamcuu/.cache/pip" TMPDIR="D:/Projects/Clips-Hamcuu/.cache/tmp" "D:/Projects/Clips-Hamcuu/.venv/Scripts/python.exe" -m pip install -r "D:/Projects/Clips-Hamcuu/requirements.txt"`
  - Verifikasi import: `pydantic`, `dotenv`, `requests`, `yt_dlp`, `youtube_transcript_api`, `google.genai`, `cv2`, `PIL`, `faster_whisper`, `ctranslate2`. *(Jika ada paket gagal install wheel di Python 3.14.7, laporkan langsung sebelum memaksakan workaround.)*
- [ ] **Step 3: Tulis test gagal di `tests/test_config_utils.py`**
  - Uji `slugify("Pembicara Bongkar Rahasia! #1")` → `"pembicara-bongkar-rahasia-1"` (max 40 chars).
  - Uji `atomic_write_json` + `read_json` (termasuk tidak meninggalkan `.tmp`).
  - Uji `redact_secret_text` menyembunyikan `AIza...`, `http://user:pass@host:80`, dan nilai env secret.
  - Uji `extract_youtube_id` untuk `watch?v=`, `youtu.be/`, `/shorts/`, `/live/`, `/embed/`, dan path lokal (`None`).
  - Uji `is_url` membedakan URL vs path Windows lokal.
  - Uji `probe_media` terhadap video lokal sintetis 3 detik (`ffmpeg testsrc` + `sine`).
- [ ] **Step 4: Jalankan pytest (harus FAIL), implementasikan `clips_hamcuu/config.py` dan `clips_hamcuu/utils.py`, lalu jalankan pytest hingga PASS**
  - Run: `"D:/Projects/Clips-Hamcuu/.venv/Scripts/python.exe" -m pytest tests/test_config_utils.py -v`

---

### Task 2: Skema Data (`schemas.py`) + Validator `clips.json` + Generator `agent_brief.md`

**Files:**
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\schemas.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\analyzers\__init__.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\analyzers\base.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\analyzers\agent_prompt.py`
- Test: `D:\Projects\Clips-Hamcuu\tests\test_schemas_agent.py`

**Interfaces:**
- Consumes: `utils.SCHEMA_VERSION`
- Produces:
  - `schemas.py` (Pydantic v2 models): `SourceInfo`, `DecomposeOptions`, `HeatmapPoint`, `TranscriptLine`, `WordTimestamp`, `SourceContext`, `AnalyzerInfo`, `ClipCandidate`, `AnalysisResult`, `ClipRenderItem`, `ReviewRecord`, `JobClipProgress`, `JobState`, `Manifest`
  - `analyzers/base.py`: `AnalyzeOptions`, `ClipAnalyzer` (`Protocol`: `name: str`, `analyze(context: SourceContext, options: AnalyzeOptions) -> AnalysisResult`)
  - `analyzers/agent_prompt.py`: `build_agent_brief(context: SourceContext, memory_summary: str = "") -> str`, `load_and_validate_clips(path: Path, fallback_context: SourceContext | None = None, source_override: str | None = None) -> tuple[AnalysisResult, list[str]]`, `sanitize_first_person_title(title: str, speaker_or_channel: str = "") -> str`, `lowercase_hashtags(text: str) -> str`

- [ ] **Step 1: Tulis test gagal di `tests/test_schemas_agent.py`**
  - Uji `load_and_validate_clips` menerima: (a) format penuh `analysis.json`, (b) format minimal `{ "clips": [...] }` dengan `fallback_context`, dan (c) bare JSON list `[...]` dengan `fallback_context`.
  - Uji penolakan: `end_time <= start_time`, `end_time > duration_seconds + 0.5`, `hook_time` di luar `[start_time, end_time]` (clamp atau error jelas — test memastikan `hook_time` di-clamp ke `[start_time, end_time]` bila melenceng kecil <=0.5s dan ditolak bila negatif/jauh di luar).
  - Uji deteksi overlap menghasilkan string warning (bukan crash).
  - Uji `sanitize_first_person_title` (EN: `Why I Think ...`, `My Regret`, `I Built ...`; ID: `Kenapa Saya ...`, `Cara Aku ...`, `Opini Gue`).
  - Uji `build_agent_brief` menyertakan aturan tanpa kata ganti orang pertama, skema `clips.json`, dan blok memori review jika `memory_summary` tidak kosong.
- [ ] **Step 2: Jalankan pytest (FAIL), implementasikan `schemas.py`, `analyzers/base.py`, `analyzers/agent_prompt.py`, lalu jalankan pytest (PASS)**

---

### Task 3: Ingest (`ingest.py`) & Transcript Pipeline (`transcript.py`) dengan `faster-whisper`

**Files:**
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\ingest.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\transcript.py`
- Test: `D:\Projects\Clips-Hamcuu\tests\test_ingest_transcript.py`

**Interfaces:**
- Consumes: `config.*`, `utils.*`, `schemas.*`
- Produces:
  - `ingest.py`: `resolve_source_info(source: str, proxy: str | None = None, cookies: str | None = None) -> tuple[SourceInfo, list[HeatmapPoint]]`, `download_url_segment(url: str, start: float, end: float, out_path: Path, cookies: str | None = None) -> Path`, `download_url_full(url: str, out_path: Path, cookies: str | None = None) -> Path`, `download_url_audio(url: str, out_path: Path, cookies: str | None = None) -> Path`, `slice_local_video(input_path: Path, start: float, end: float, out_path: Path) -> Path`, `extract_audio_wav(input_path: Path, out_wav: Path, range_start: float | None = None, range_end: float | None = None) -> Path`
  - `transcript.py`: `parse_subtitle_text(content: str, default_duration: float = 0.0) -> list[TranscriptLine]`, `get_average_heatmap_value(start: float, end: float, heatmap: list[HeatmapPoint]) -> float`, `attach_engagement_scores(lines: list[TranscriptLine], heatmap: list[HeatmapPoint]) -> list[TranscriptLine]`, `transcribe_audio_faster_whisper(audio_path: Path, model_name: str = "base", language: str | None = None, time_offset: float = 0.0) -> tuple[list[TranscriptLine], list[WordTimestamp]]`, `fetch_youtube_transcript_7tier(video_id: str, proxy: str | None = None, cookies: str | None = None, on_progress: Callable | None = None) -> tuple[list[TranscriptLine], str]`, `decompose_source(source: str, job_dir: Path, options: DecomposeOptions, ...) -> tuple[SourceContext, list[WordTimestamp], Path | None]`

- [ ] **Step 1: Tulis test gagal di `tests/test_ingest_transcript.py`**
  - Uji `parse_subtitle_text` untuk format `.srt`, `.vtt` (dengan header `WEBVTT` + cue tags), `[MM:SS] teks`, dan plain text fallback.
  - Uji `attach_engagement_scores` memberi nilai rata-rata heatmap overlap yang benar.
  - Uji `decompose_source` pada video lokal sintetis + `--subtitles sample.srt` menghasilkan `SourceContext(type="local", transcript_source="manual_srt")`.
  - Uji `decompose_source` pada video lokal **tanpa audio** dan tanpa `--subtitles` melempar `ValueError` berisi `"no_audio_and_no_subtitles"`.
  - Uji `slice_local_video` memotong video sintetis 10s dari `2.0..6.0` menghasilkan MP4 valid berdurasi ~4.0s.
  - Uji `transcribe_audio_faster_whisper` lewat mock `WhisperModel` memverifikasi `compute_type="int8"`, `device="cpu"`, `time_offset` diterapkan ke segment & word timestamps.
  - Uji batas `--max-whisper-seconds 1800` menolak fallback Whisper otomatis pada sumber yang durasinya melampaui batas (dengan pesan jelas agar user pakai `--subtitles`, `--range-*`, atau `--max-whisper-seconds 0`).
- [ ] **Step 2: Jalankan pytest (FAIL), implementasikan `ingest.py` & `transcript.py` (memindahkan Windows Python 3.14 RTLD/`os.uname` hotfix, 7-tier YouTube transcript fallback, VTT/SRT/TXT parser, `faster-whisper` cache ke `D:\Projects\Clips-Hamcuu\.cache\hf`), lalu jalankan pytest (PASS)**

---

### Task 4: Analyzer Registry (`analyzers/__init__.py`, `gemini.py`) & Feedback Memory (`reviews.py`)

**Files:**
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\analyzers\gemini.py`
- Modify: `D:\Projects\Clips-Hamcuu\clips_hamcuu\analyzers\__init__.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\reviews.py`
- Test: `D:\Projects\Clips-Hamcuu\tests\test_analyzers_reviews.py`

**Interfaces:**
- Consumes: `schemas.*`, `config.*`, `utils.*`, `analyzers.base.*`, `analyzers.agent_prompt.*`
- Produces:
  - `analyzers/__init__.py`: `get_analyzer(name: str) -> ClipAnalyzer`, `list_analyzers() -> list[str]`
  - `analyzers/gemini.py`: `GeminiAnalyzer` (default, Flash model discovery & fallback, retry 429/503/404, chunking transkrip panjang, injeksi `memory_summary`, sanitasi judul, heatmap fallback), `MockAnalyzer` (klip deterministik dari transkrip/durasi sumber tanpa API key)
  - `reviews.py`: `add_review(job_id: str, clip_ref: str, score: float, platform: str = "other", post_url: str = "", views: int | None = None, likes: int | None = None, notes: str = "", tags: list[str] | None = None, clip_title: str = "") -> ReviewRecord`, `list_reviews(job_id: str | None = None, min_score: float | None = None, max_score: float | None = None, limit: int = 50) -> list[ReviewRecord]`, `summarize_reviews() -> dict[str, Any]`, `render_memory_summary(reviews: list[ReviewRecord]) -> str`, `load_memory_summary() -> str`

- [ ] **Step 1: Tulis test gagal di `tests/test_analyzers_reviews.py`**
  - Uji `MockAnalyzer.analyze` menghasilkan klip valid dengan timestamp dalam `0..duration`, `hook_time` valid, dan `provider == "mock"`.
  - Uji `GeminiAnalyzer` menolak tanpa API key dengan error mengandung `"missing_api_key"` (kecuali mock).
  - Uji `GeminiAnalyzer` prompt builder menyertakan `memory_summary` jika diberikan.
  - Uji `add_review` menolak skor `0`, `11`, dan `-2` (`ValueError`).
  - Uji `add_review` menerima skor `1`..`10` (termasuk desimal `8.5`), menulis baris JSONL valid ke `reviews/reviews.jsonl`, memperbarui `latest_review` pada `clip_XX.json` & `manifest.json` jika ada, dan meregenerasi `reviews/memory_summary.md` (<= 2500 byte untuk 20 review).
  - Uji `summarize_reviews` menghitung rata-rata skor aktual, memisahkan skor tinggi (`>= 8`) vs rendah (`<= 4`), top tags, dan korelasi/perbandingan rata-rata `predicted_virality_score` vs `viral_score_actual`.
  - Uji `list_reviews` memfilter berdasarkan `min_score`, `max_score`, dan `job_id`.
- [ ] **Step 2: Jalankan pytest (FAIL), implementasikan `gemini.py`, `analyzers/__init__.py`, dan `reviews.py`, lalu jalankan pytest (PASS)**

---

### Task 5: Video Renderer (`renderer.py`) & HyperFrames Handoff (`hyperframes.py`)

**Files:**
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\renderer.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\hyperframes.py`
- Test: `D:\Projects\Clips-Hamcuu\tests\test_renderer_hyperframes.py`

**Interfaces:**
- Consumes: `config.*`, `utils.*`, `schemas.*`, `ingest.slice_local_video`, `ingest.download_url_segment`, `ingest.download_url_full`, `transcript.transcribe_audio_faster_whisper`
- Produces:
  - `renderer.py`: `RenderOptions` (dataclass), `detect_hardware_support() -> dict[str, Any]`, `resolve_encoder(hwaccel: str = "auto") -> tuple[str, list[str]]`, `detect_speaker_face_box(video_path: str, facecam_pos: str = "auto", streamer_preset: str = "none") -> dict[str, Any]`, `build_word_timings_for_clip(transcript: list[TranscriptLine], start_time: float, end_time: float, cached_words: list[WordTimestamp] | None = None, slice_path: Path | None = None, whisper_model: str = "base") -> tuple[list[WordTimestamp], str]`, `render_title_overlay_png(...) -> str`, `generate_ass_file(...) -> str`, `render_clip_to_mp4(...) -> dict[str, Any]`, `render_job_clips(analysis: AnalysisResult, job_dir: Path, options: RenderOptions, word_cache_path: Path | None = None, on_progress: Callable | None = None) -> Manifest`
  - `hyperframes.py`: `HYPERFRAMES_BUNDLED_FONTS: set[str]`, `build_hyperframes_block(clip: ClipRenderItem, font_family: str, caption_style: str, words_rel_path: str | None, word_count: int) -> dict[str, Any]`, `build_hyperframes_batch_rows(clips: list[ClipRenderItem]) -> dict[str, list[dict[str, str | int | float | bool]]]`, `write_clip_words_json(path: Path, words: list[WordTimestamp]) -> Path`

- [ ] **Step 1: Tulis test gagal di `tests/test_renderer_hyperframes.py`**
  - Uji `build_hyperframes_block` memuat `width=1080`, `height=1920`, `safe_zones.action_safe_percent == 90`, `safe_zones.title_safe_percent == 80`, `video_src.startswith("assets/")`, `tracks.graphics.track_kind == "graphics"`, `tracks.captions.track_kind == "captions"`, `needs_font_face == False` untuk `"Montserrat"` dan `True` untuk `"Anton"`.
  - Uji `build_hyperframes_batch_rows` hanya berisi nilai primitif (`str`/`int`/`float`/`bool`, tidak ada `None`/`dict`/`list`) dan punya kunci `"rows"`.
  - Uji `build_word_timings_for_clip` memakai `cached_words` (digeser ke `0.0..duration`) bila tersedia, dan membagi rata per baris transkrip bila `cached_words` kosong.
  - Uji render end-to-end dengan video lokal sintetis 10 detik (1920×1080 + audio) di path yang mengandung **spasi** (`tmp_path / "dir with space"`):
    - Mode normal: menghasilkan MP4 `1080x1920` (>1000 byte), `clip_01_*.json` (dengan blok `hyperframes`), `clip_01_*.words.json`, `manifest.json`, dan `hyperframes_rows.json`.
    - Mode `clean_for_hyperframes=True`: menghasilkan MP4 `1080x1920` tanpa memanggil `generate_ass_file` maupun `render_title_overlay_png`.
- [ ] **Step 2: Jalankan pytest (FAIL), implementasikan `hyperframes.py` dan `renderer.py` (port fungsi inti `video_engine.py`, gunakan `cwd=tmp_dir` + nama file relatif untuk `ass=` di FFmpeg agar aman path spasi Windows, dukung `--clean-for-hyperframes`, lanjutkan klip berikutnya bila 1 klip gagal → `completed_with_errors`, bersihkan `tmp/` jika bukan `keep_temp`), lalu jalankan pytest (PASS)**

---

### Task 6: Job Manager (`jobs.py`) & CLI (`cli.py`) Lengkap

**Files:**
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\jobs.py`
- Create: `D:\Projects\Clips-Hamcuu\clips_hamcuu\cli.py`
- Test: `D:\Projects\Clips-Hamcuu\tests\test_cli_jobs.py`

**Interfaces:**
- Consumes: semua modul Task 1–5
- Produces:
  - `jobs.py`: `create_job_dir(job_id: str | None = None, output_dir: Path | None = None) -> tuple[str, Path]`, `infer_existing_job_dir(artifact_path: Path) -> tuple[str | None, Path | None]`, `init_state(...) -> JobState`, `update_state(job_dir: Path, **updates) -> JobState`, `read_state(job_id_or_dir: str | Path) -> JobState`, `list_jobs(limit: int = 20) -> list[JobState]`, `spawn_background_worker(argv: list[str], job_dir: Path) -> dict[str, Any]`, `cancel_job(job_id: str) -> JobState`
  - `cli.py`: `main(argv: list[str] | None = None) -> int` dengan subcommand:
    - `doctor [--json]`
    - `decompose <source> [opsi...] [--background] [--json]`
    - `analyze <source_or_context> [opsi...] [--background] [--json]`
    - `render <clips_or_analysis_json> [opsi...] [--background] [--json]`
    - `run <source> [--analyzer provider|agent] [opsi...] [--background] [--json]`
    - `status <job_id> [--json]`
    - `list-jobs [--limit N] [--json]`
    - `cancel <job_id> [--json]`
    - `review add|list|summary [...] [--json]`

- [ ] **Step 1: Tulis test gagal di `tests/test_cli_jobs.py`**
  - Uji `doctor --json` exit 0 dan mengembalikan valid JSON dengan key `python`, `ffmpeg`, `ffprobe`, `yt_dlp`, `faster_whisper`, `gemini_api_key_configured` (boolean, bukan nilai secret), `disk_d_free_gb`, `encoders`.
  - Uji `run <local_video> --analyzer mock --subtitles sample.srt --json` exit 0, membuat `jobs/<job_id>/manifest.json`, `hyperframes_rows.json`, `clips/*.mp4`, `clips/*.json`.
  - Uji `run <local_video> --analyzer agent --subtitles sample.srt --json` exit 0 dengan `status == "awaiting_agent_clips"`, menulis `source_context.json` & `agent_brief.md`. Lalu agent menulis `jobs/<job_id>/clips.json` minimal (`{ "clips": [...] }`) dan memanggil `render jobs/<job_id>/clips.json --json` → exit 0, memakai ulang `job_id` yang sama, `state.json` berubah menjadi `completed`.
  - Uji `run <local_video> --analyzer mock --subtitles sample.srt --background --json` mengembalikan langsung `{job_id, pid, state_path, log_path}`; polling `status <job_id> --json` hingga `completed` berhasil (timeout 60s).
  - Uji `review add <job_id> --clip 1 --score 9 --notes "Hook kuat" --tags "hook-kuat" --json` lalu `review summary --json` dan cek `decompose` berikutnya memuat `"Hook kuat"` pada `agent_brief.md`.
- [ ] **Step 2: Jalankan pytest (FAIL), implementasikan `jobs.py` (Windows `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` + `taskkill /T /F /PID` untuk cancel, stdin/stdout/stderr redirected ke `run.log`) dan `cli.py`, lalu jalankan pytest (PASS)**

---

### Task 7: `SKILL.md` (untuk `hamcuu_ceo` & `kilat_clip`), `README.md`, dan Verifikasi Akhir

**Files:**
- Create: `D:\Projects\Clips-Hamcuu\skill\clips-hamcuu\SKILL.md`
- Create: `D:\Projects\Clips-Hamcuu\README.md`
- Create: `D:\Projects\Clips-Hamcuu\clips-hamcuu.cmd` (wrapper pemanggil `.venv\Scripts\clips-hamcuu.exe`)
- Modify (minimal, hanya tambah `skills.external_dirs`):
  - `C:\Users\Hamcuu\AppData\Local\hermes\profiles\hamcuu_ceo\config.yaml`
  - `C:\Users\Hamcuu\AppData\Local\hermes\profiles\kilat_clip\config.yaml`
  *(Baca masing-masing file terlebih dahulu dan cek apakah `skills.external_dirs` sudah ada agar tidak menimpa isi lain.)*

- [ ] **Step 1: Tulis `skill/clips-hamcuu/SKILL.md`** mencakup 4 alur (API default, Agent lokal, Handoff HyperFrames, Review 1–10 & pembacaan `reviews/memory_summary.md`), executable path, opsi umum, dan troubleshooting.
- [ ] **Step 2: Tulis `README.md` ringkas** (setup `.env`, contoh command `doctor`, `decompose`, `analyze`, `render`, `run --background`, `review`, handoff HyperFrames) dan `clips-hamcuu.cmd`.
- [ ] **Step 3: Daftarkan `D:\Projects\Clips-Hamcuu\skill` ke `skills.external_dirs` di `config.yaml` milik `hamcuu_ceo` dan `kilat_clip` saja.**
- [ ] **Step 4: Jalankan seluruh suite test + `clips-hamcuu doctor --json` + verifikasi YAML kedua `config.yaml` valid**
  - Run: `"D:/Projects/Clips-Hamcuu/.venv/Scripts/python.exe" -m pytest -v`
  - Run: `"D:/Projects/Clips-Hamcuu/.venv/Scripts/clips-hamcuu.exe" doctor --json`
  - Verifikasi `D:\Clips\Tools\cheat-clip-pro-master` tidak tersentuh.
