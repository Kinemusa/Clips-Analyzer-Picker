# Clips-Hamcuu — Design Specification

- **Date:** 2026-12-28
- **Status:** Approved — siap lanjut ke rencana implementasi (`writing-plans`); belum ada instalasi/perubahan kode
- **Size:** Project (refactor backend menjadi paket CLI headless + skill agent + background job + dual analysis mode + input lokal/URL + handoff HyperFrames + feedback loop `review`)
- **Target Path:** `D:\Projects\Clips-Hamcuu` (salinan bersih terpisah dari `D:\Clips\Tools\cheat-clip-pro-master`, sumber asli tidak diubah)
- **Language:** Python 3.10+ (host teruji: Python 3.14.9, FFmpeg & FFprobe & `yt-dlp` via winget/pip, NVIDIA MX230 + CPU `libx264` fallback)

---

## 1. Intent & Why

Mengubah backend **Cheat Clip PRO** (`D:\Clips\Tools\cheat-clip-pro-master`) menjadi **Clips-Hamcuu**: mesin pemotong video otomatis berbasis **CLI headless** (tanpa UI dulu) yang bisa berjalan di **latar belakang**, digunakan langsung oleh manusia maupun **dibungkus menjadi skill untuk agent/bot** (termasuk agent yang sedang berjalan sendiri).

Tiga tujuan inti yang membedakan dari versi asal:
1. **Fleksibel input & analisis:** Menerima URL YouTube **maupun** file video lokal, serta mendukung **2 metode analisis momen viral**:
   - **API Provider (default):** Ekstraksi via AI provider eksternal (saat ini **Gemini**, dirancang modular agar mudah ditambah provider lain di masa depan).
   - **Local Agent (mode interaktif agent):** Dekomposisi berhenti setelah metadata + transkrip/heatmap siap jadi JSON; agent yang sedang berjalan membaca JSON tersebut, menentukan klip, lalu mengembalikan `clips.json` untuk dirender.
2. **Output ganda (Video + JSON siap HyperFrames):** Setiap proses render menghasilkan file `.mp4` (9:16 1080×1920) **sekaligus** file `.json` terstruktur (`manifest.json` dan per-klip `clip_XX_<slug>.json`) yang memuat metadata potongan klip **plus blok khusus `hyperframes`** (timing relatif, word timings, zona aman 9:16, rekomendasi font/overlay/hook/track, serta opsi variabel `hyperframes_rows.json` untuk `npx hyperframes render --batch`). JSON ini dibaca dan dibawa ke **HyperFrames** sebelum dieksekusi/diedit lanjut.
3. **Feedback loop `review` (pembelajaran performa viral 1–10):** Setelah video selesai diunggah/dievaluasi, user atau agent mencatat skor intensitas viral **skala 1–10** beserta catatan hasil (`clips-hamcuu review`). Riwayat review disimpan lokal sebagai **memori kinerja klip** (`reviews.jsonl` + ringkasan `memory_summary.md`) dan otomatis disuntikkan ke prompt analisis (`gemini` maupun `agent_brief.md`) serta dirujuk oleh **skill agent** agar pemilihan klip berikutnya makin tajam.

---

## 2. Goals, Non-Goals, & Anti-Goals

### Goals
- Menjalankan seluruh pipeline Cheat Clip PRO di level CLI tanpa web server FastAPI/React.
- Mendukung input:
  - **URL YouTube** (metadata, heatmap audience retention bila tersedia, 7-tier transcript fallback, download via `yt-dlp`).
  - **File video lokal** (metadata via `ffprobe`, opsional file subtitle SRT/TXT/VTT manual atau transkripsi otomatis via `faster-whisper` lokal).
- Mendukung 2 metode analisis:
  - `provider` (default): Gemini via `google-genai` dengan fallback daftar model Flash + `mock` mode untuk uji cepat tanpa key.
  - `agent`: perintah `decompose` menghasilkan `source_context.json` + `agent_brief.md`; agent menulis `clips.json`; perintah `render` memvalidasi dan merender hasilnya.
- Mendukung eksekusi **foreground** maupun **background** (`--background`) dengan pelacakan `job_id`, file status JSON (`jobs/<job_id>/state.json`), dan log (`jobs/<job_id>/run.log`).
- Menghasilkan output ganda terstruktur siap **HyperFrames**:
  - File video MP4 vertikal 1080×1920 (`clips/clip_XX_<slug>.mp4`).
  - File JSON per-job (`manifest.json`), metadata per-klip (`clips/clip_XX_<slug>.json`), dan blok khusus `hyperframes` (plus file opsional `hyperframes_rows.json` kompatibel `npx hyperframes render --batch`).
- Menyediakan subcommand **`review`** (skala intensitas viral **1–10**, catatan, metrik opsional) yang menyimpan riwayat review sebagai memori agent (`reviews/reviews.jsonl` + `reviews/memory_summary.md`), otomatis dimuat ulang saat `decompose`/`analyze` dan terintegrasi di `SKILL.md`.
- Menyediakan `SKILL.md` (skill Hermes) agar bot/agent lain dapat memanggil Clips-Hamcuu secara konsisten, termasuk alur HyperFrames handoff dan alur `review` pasca-publikasi.
- Menjaga arsitektur modul inti bersih agar nanti **UI web (FastAPI atau lainnya)** maupun **AI provider baru** bisa dipasang di atas paket ini tanpa menulis ulang pipeline.

### Non-Goals
- UI web/desktop/frontend React — ditunda ke tahap berikutnya.
- Merender otomatis komposisi HTML HyperFrames di dalam Clips-Hamcuu (Clips-Hamcuu hanya menyiapkan MP4 + JSON/variabel handoff yang siap dibaca dan dieksekusi oleh HyperFrames/skill `hyperframes`).
- Implementasi provider AI selain Gemini pada versi pertama (cukup antarmuka/adapter agar provider berikutnya tinggal ditambahkan).
- Hosting cloud / multi-user server.

### Anti-Goals (Gagal meski jalan secara teknis)
- Memodifikasi atau merusak `D:\Clips\Tools\cheat-clip-pro-master`.
- Wajib menyalakan server daemon permanen yang memakan RAM host (host hanya 8 GB DDR4).
- Mengasumsikan GPU mendukung NVENC (MX230 tidak dijamin mendukung NVENC; fallback `libx264` CPU harus selalu bekerja tanpa error fatal).
- Membocorkan atau menulis API key (`GEMINI_API_KEY`, `SUPADATA_API_KEYS`, proxy) ke dalam `manifest.json` atau log.

---

## 3. Constraints & Lingkungan Host

- **OS:** Windows 10 Home (build 19045), shell Git Bash / PowerShell. Path native Windows dengan spasi harus aman di-quote dan di-handle dengan `pathlib.Path`.
- **Hardware:** Intel i5-8265U (4C/8T), RAM **8 GB**, Intel UHD 620 + NVIDIA MX230, drive `C:` **6.7 GB kosong** (95% penuh) / `D:` **31 GB kosong** (72% terpakai).
  - Wajib letakkan proyek, `.venv`, cache Whisper/pip/HF, temp clips, dan export di **drive `D:`** (`D:\Projects\Clips-Hamcuu` + env `XDG_CACHE_HOME`/`HF_HOME`/`TMPDIR`/`PIP_CACHE_DIR` diarahkan ke `D:`) supaya tidak memenuhi `C:`.
  - Default model transkripsi lokal: **`faster-whisper` (`base`, `compute_type="int8"`)** — **dipilih user (Opsi A)** karena lebih ringan dan cepat di CPU i5-8265U + RAM 8 GB dibanding `torch` + `openai-whisper`. Dapat dioverride via `--whisper-model` (mis. `tiny`/`small`).
- **Status dependensi saat ini (hasil cek):**
  - Hanya **Python 3.14.9** (dan Python 2.7 lama) yang terpasang di mesin — **tidak ada Python 3.11/3.12**.
  - Tersedia global: `ffmpeg`, `ffprobe`, `yt-dlp` (CLI), `youtube_transcript_api`, `PIL`, serta **HyperFrames CLI** (`hyperframes v0.10.73`).
  - Belum tersedia global: `yt_dlp` (modul Python), `google-genai`, `opencv-python`, `faster-whisper` (beserta `ctranslate2`).
  - File `.env` dan `cookies.txt` **tidak ada** di repo asal (`cheat-clip-pro-master`), jadi user mengisi sendiri dari `.env.example` (`GEMINI_API_KEY`, opsional `SUPADATA_API_KEYS`, `PROXY_URL`/`WEBSHARE_*`) dan `D:\Projects\Clips-Hamcuu\cookies.txt` (atau lewat `--cookies`).
  - Proyek baru menggunakan **virtual environment lokal** (`D:\Projects\Clips-Hamcuu\.venv`) dengan `requirements.txt` tanpa `fastapi`/`uvicorn`/`torch`/`openai-whisper`. *(Catatan implementasi: verifikasi wheel `faster-whisper`/`ctranslate2` dan `opencv-python` di Python 3.14.9 saat setup awal venv.)*
- **Aset yang dibawa dari repo asal:**
  - `backend/fonts/` (`Anton.ttf`, `Bebas Neue.ttf`, `Inter.ttf`, `Montserrat.ttf`, `Outfit.ttf`, `Poppins.ttf`, `seguiemj.ttf` — ~14 MB total).
  - `backend/haarcascade_frontalface_default.xml` (~0.9 MB).
  - Logika inti dari `backend/video_engine.py` dan helper non-HTTP dari `backend/main.py` (transkrip 7-tier, parser subtitle, heatmap scoring, prompt Gemini, sanitasi judul orang-pertama).

---

## 4. Approaches

Tiga alternatif yang dipertimbangkan:

1. **CLI Dua-Tahap + Sub-modul Terpisah di `D:\Projects\Clips-Hamcuu` *(Dipilih User)***
   - Pisahkan logika inti (ingest, transcript, analyzers, renderer, jobs) dari FastAPI ke paket Python `clips_hamcuu/`.
   - Menyediakan subcommand modular: `decompose`, `analyze`, `render`, `run`, `status`, `list-jobs`, `doctor`.
   - *Trade-off:* Butuh refactor awal memisahkan helper dari `backend/main.py`, namun paling ringan di RAM (tanpa daemon), paling mudah dipakai agent lokal (baca/tulis JSON langsung), dan tetap rapi untuk ditambah UI FastAPI di masa depan.

2. **Wrapper CLI di Atas `cheat-clip-pro-master` Apa Adanya**
   - Biarkan `backend/main.py` utuh, tambahkan `cli.py` yang mengimpor helper/endpoint melalui FastAPI TestClient.
   - *Trade-off:* Lebih cepat di awal, tapi kode tetap terikat SSE/FastAPI, sulit menambah provider AI, sulit memisahkan mode agent lokal, dan tidak memenuhi kebutuhan rename/proyek bersih.

3. **Server FastAPI Background + CLI Client Tipis**
   - Jalankan `uvicorn` di background; CLI mengirim HTTP request ke `localhost:8000`.
   - *Trade-off:* Mudah tersambung ke UI web nanti, tapi memakan RAM terus-menerus pada host 8 GB dan alur agent lokal menjadi lebih rumit.

---

## 5. Architecture & Module Layout

```
D:\Projects\Clips-Hamcuu\
├── pyproject.toml              # Entrypoint CLI: `clips-hamcuu`
├── requirements.txt            # Core deps (tanpa fastapi/uvicorn)
├── .env.example                # Template GEMINI_API_KEY, SUPADATA_API_KEYS, proxy, dll.
├── README.md
├── assets/
│   ├── fonts/                  # Copy dari backend/fonts/
│   └── haarcascade_frontalface_default.xml
├── clips_hamcuu/
│   ├── __init__.py
│   ├── cli.py                  # argparse/click CLI commands + JSON stdout mode
│   ├── config.py               # Path config, .env loader, redaksi secret
│   ├── schemas.py              # Pydantic/dataclass schema (SourceContext, ClipCandidate, Manifest, JobState)
│   ├── ingest.py               # URL (yt-dlp metadata/heatmap/download) + Local video (ffprobe + validasi path)
│   ├── transcript.py           # 7-tier YouTube transcript fallback + manual SRT/VTT/TXT parser + Whisper full-video fallback
│   ├── analyzers/
│   │   ├── __init__.py
│   │   ├── base.py             # Interface/Protocol `ClipAnalyzer` (name, analyze(context, opts) -> AnalysisResult)
│   │   ├── gemini.py           # Gemini Flash fallback chain + retry + mock + fallback heatmap/segment
│   │   └── agent_prompt.py     # Generator prompt/panduan untuk mode local agent + validator clips.json
│   ├── renderer.py             # Refactor backend/video_engine.py (face Haar cascade, ASS karaoke, title PNG, BGM/SFX/watermark, FFmpeg filtergraph, encoder auto-fallback)
│   ├── hyperframes.py          # Builder blok metadata khusus HyperFrames + export hyperframes_rows.json (--batch)
│   ├── reviews.py              # Pencatatan review viral (skala 1-10), append reviews.jsonl, generator memory_summary.md
│   ├── jobs.py                 # State machine background job, detached subprocess runner (Windows-safe), polling status, log file
│   └── utils.py                # Slugify, atomic JSON write, ffprobe helpers, timestamp formatting
├── reviews/
│   ├── reviews.jsonl           # Log append-only hasil review performa viral (1-10)
│   └── memory_summary.md       # Ringkasan pola berhasil/gagal yang dibaca agent & prompt analisis
├── tests/
│   └── test_smoke.py           # Self-check schema, parser SRT/VTT, local video ffprobe, hyperframes block, review log, mock run -> MP4+JSON
└── skill/
    └── clips-hamcuu/
        └── SKILL.md            # Template skill agent (memuat alur API, agent lokal, handoff HyperFrames, dan review 1-10)
```

*Keputusan builder:* Gunakan `argparse` (stdlib) daripada menambah `click`/`typer`, dan `pydantic` (sudah menjadi dependency `google-genai`) untuk validasi schema JSON.

---

## 6. CLI Surface & Modes

Semua perintah mendukung `--output-dir <path>` (default: `D:\Projects\Clips-Hamcuu\jobs\<job_id>`) dan flag `--json` untuk output terstruktur ramah agent (satu objek JSON ke stdout, log ke stderr / file log). Sumber kebenaran path job selalu `jobs/<job_id>/` kecuali di-override `--output-dir` atau `--job-id`.

### Perintah Utama

1. **`clips-hamcuu doctor`**
   - Cek Python, venv, `ffmpeg`, `ffprobe`, `yt-dlp`, `cv2`, `whisper`, `google-genai`, ketersediaan `GEMINI_API_KEY` & `SUPADATA_API_KEYS` (boolean saja, nilai tidak dicetak), `cookies.txt` (ada/tidak), font, haarcascade, ruang disk drive `D:`, dan hardware encoder (`nvenc`/`amf`/`qsv`/`cpu`).

2. **`clips-hamcuu decompose <source>`** *(Tahap 1 — tanpa API AI)*
   - `<source>`: URL YouTube **atau** path file video lokal.
   - Menghasilkan `source_context.json` (metadata video, durasi, resolusi, fps, heatmap bila ada, transkrip dengan engagement score bila ada, plus pointer opsional `word_cache_path` bila hasil Whisper) dan `agent_brief.md` (instruksi singkat agar agent lokal tahu aturan pemilihan klip, aturan tanpa kata ganti orang pertama, batas durasi, chunking bila transkrip panjang, dan skema `clips.json`).
   - Opsi: `--subtitles <path.srt|vtt|txt>`, `--whisper-model <tiny|base|small|...>`, `--lang <id|en|auto>`, `--range-start <sec>`, `--range-end <sec>`, `--duration <15s|30s|60s>`, `--count <N>`, `--focus "<prompt>"`, `--cookies <path>`, `--proxy <url>`, `--force-whisper`, `--whisper-fallback / --no-whisper-fallback` (default aktif dengan **peringatan & batas default durasi audio `--max-whisper-seconds 1800`**; lewati batas bila di-set `0`).
   - *Untuk video lokal:* `ffprobe` membaca metadata; heatmap kosong; transkrip diambil dari `--subtitles` jika ada, jika tidak dijalankan Whisper lokal full-video (dibatasi `--range-start`/`--range-end` jika diberi).
   - *Untuk URL tanpa subtitle YouTube:* setelah 7-tier gagal, jika `--whisper-fallback` aktif dan durasi <= `--max-whisper-seconds`, download audio-only via `yt-dlp` lalu transkripsi dengan Whisper lokal.

3. **`clips-hamcuu analyze <source_or_context>`** *(Tahap 1 + 2 via AI Provider)*
   - Menerima URL, file video lokal, **atau** `source_context.json` hasil `decompose` (mewarisi `job_id` yang sama bila berasal dari `jobs/<job_id>/source_context.json`).
   - Jika diberi URL/file, otomatis menjalankan `decompose` dulu.
   - Opsi: `--provider <gemini|mock>` (default: `gemini`), `--model <name>`, `--duration <15s|30s|60s>`, `--count <N>`, `--focus "<prompt>"`, `--api-key <key>` (prioritas: flag → env `GEMINI_API_KEY` → `.env`).
   - Menghasilkan `analysis.json` (berisi `summary`, `model`, `provider`, `source`, dan daftar `clips` tervalidasi).

4. **`clips-hamcuu render <clips_or_analysis_json>`** *(Tahap 3 — Potong & Render + Output Ganda)*
   - Membaca `analysis.json` atau `clips.json` (hasil agent lokal). Validator menerima format **penuh** (dengan `source`) **maupun minimal** (`{ "clips": [...] }` atau array `[...]`) selama `--source` atau `job_id` menuju `source_context.json` tersedia. Memvalidasi timestamp terhadap durasi sumber (`0 <= start_time < end_time <= duration`, `hook_time` di dalam rentang klip, deteksi/peringatan overlap).
   - **Pewarisan job:** Jika input JSON berada di dalam `jobs/<job_id>/` atau memuat `job_id` yang sudah ada di `jobs/`, `render` memakai ulang direktori job itu (otomatis memperbarui `state.json` dan memuat `word_cache_path` dari `source_context.json` agar tidak mengulang Whisper). Jika tidak, dibuat `job_id` baru.
   - Menerima override sumber lewat `--source <url|local_path>` bila JSON tidak menyimpan path valid.
   - Untuk URL: opsi `--download-mode <segment|full>` (default: `segment` agar hemat disk `D:` — tersisa ~31 GB; `full` hanya jika diminta atau klip sangat banyak, dengan cache `tmp/raw_video.mp4` yang dibersihkan setelah render selesai kecuali `--keep-temp`).
   - Untuk lokal: slice segmen langsung dengan `ffmpeg` (`-ss`/`-to` akurat) tanpa copy ulang file besar.
   - Render tiap klip: face detection Haar Cascade → subtitle ASS karaoke → title PNG overlay (opsional) → watermark (opsional) → BGM + hook SFX + voice boost (opsional) → `ffmpeg` 1080×1920 MP4 (auto encoder + fallback `libx264`).
   - Opsi render: `--aspect-ratio <9:16|1:1|4:3|16:9>`, `--bg-style <black|blurred>`, `--face-tracking / --no-face-tracking`, `--streamer-preset <none|split_top_cam|pip_corner>`, `--facecam-pos <auto|bottom_right|top_right|bottom_left|top_left|center>`, `--caption-style <viral_pop|beast_punch|cyber_violet|fire_red|electric_cyan|golden_aura|clean_minimal|none>`, `--caption-font <font>`, `--font-size <small|medium|big>`, `--text-case <uppercase|capitalize|lowercase>`, `--title-pos <auto|safe_zone|middle|none>`, `--title-duration <entire|5s|10s>`, `--no-subtitles`, `--bgm <path>`, `--bgm-vol <0-1>`, `--bgm-offset <sec>`, `--sfx <path>`, `--sfx-vol <0-2>`, `--orig-vol <0-2>`, `--watermark-img <path>` / `--watermark-text <text>`, `--hwaccel <auto|nvenc|amf|qsv|cpu>`, `--zip` (opsional kemas semua MP4+JSON jadi `.zip`), `--per-clip-json` (default: aktif), `--clip-indices <1,2,3>` (render subset tertentu), `--config <render_preset.json>`.
   - Output:
     - `clips/clip_01_<slug>.mp4`
     - `clips/clip_01_<slug>.json` (bila `--per-clip-json`, default aktif)
     - `manifest.json` (master output job)

5. **`clips-hamcuu run <source>`** *(End-to-end 1 perintah)*
   - Mode default `--analyzer provider` (Gemini): jalankan `decompose` → `analyze` → `render` → hasilkan MP4 + JSON.
   - Mode `--analyzer agent`: jalankan `decompose` saja, tulis status `awaiting_agent_clips` pada `state.json`, cetak path `source_context.json` & `agent_brief.md` + `job_id`, lalu berhenti dengan exit code `0` (bukan error). Setelah agent menulis `clips.json` di folder job itu, lanjutkan dengan `clips-hamcuu render jobs/<job_id>/clips.json` (melanjutkan `job_id` dan `state.json` yang sama).
   - Mendukung `--background` (lihat §7). Pada kombinasi `--analyzer agent --background`, worker background berhenti di status `awaiting_agent_clips` dan exit `0` sehingga polling `status <job_id>` langsung memberi tahu agent untuk melanjutkan.

6. **`clips-hamcuu status <job_id>`** & **`clips-hamcuu list-jobs`** & **`clips-hamcuu cancel <job_id>`**
   - Baca progres terbaru dari `jobs/<job_id>/state.json` (persentase, tahap aktif, status per-klip, PID, log tail).
   - `cancel` menghentikan PID proses worker (beserta child ffmpeg/yt-dlp via taskkill/process tree di Windows) dan menandai status `cancelled`.

7. **`clips-hamcuu review`** *(Feedback loop performa viral 1–10 → memori agent)*
   - Mencatat penilaian pasca-upload/evaluasi agar skill agent dan prompt analisis belajar dari klip yang benar-benar viral vs sepi.
   - Subcommand:
     - `clips-hamcuu review add <job_id> --clip <index|clip_01> --score <1-10> [--platform <tiktok|instagram|youtube|other>] [--url <post_url>] [--views <N>] [--likes <N>] [--notes "<alasan>"] [--tags "hook-kuat,pacing-cepat"]`
       - Menvalidasi skor bilangan bulat/desimal **1–10**, memverifikasi `job_id` dan klip dari `manifest.json` (tetap menerima catatan manual via `--clip-title` bila file MP4 sudah dipindah).
       - Menulis satu baris baru ke `reviews/reviews.jsonl` (append-only), memperbarui field `review` (atau ringkasan `latest_review`) di `clip_XX_<slug>.json` / `manifest.json` bila masih ada, dan meregenerasi `reviews/memory_summary.md`.
     - `clips-hamcuu review list [--job-id <id>] [--min-score <1-10>] [--max-score <1-10>] [--limit <N>] [--json]`
       - Menampilkan riwayat review terfilter.
     - `clips-hamcuu review summary [--json]`
       - Menampilkan rata-rata skor, pola skor tinggi (`>= 8`) vs skor rendah (`<= 4`), tag yang paling sering berhasil, perbandingan `virality_score` prediksi (0–100) vs skor aktual (1–10), serta path `reviews/memory_summary.md`.
   - Flag di `decompose` / `analyze`: `--use-memory / --no-use-memory` (default: aktif bila `reviews/memory_summary.md` ada) — otomatis menyertakan pelajaran ringkas dari review sebelumnya ke `agent_brief.md` dan prompt Gemini.

*Catatan desain terkait background:* Karena proses dijalankan di luar sesi shell (terutama oleh agent), `run --background` / `analyze --background` / `render --background` me-spawn proses Python terpisah (Windows `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`, stdout/stderr diarahkan ke `run.log`) dan langsung mengembalikan `{ "job_id": "...", "state_path": "...", "log_path": "...", "pid": 12345 }`.

---

## 7. Data Contracts (Skema JSON)

Semua file JSON ditulis secara atomik (tulis ke `.tmp` lalu `os.replace`) dan memakai `schema_version: "1.0"`.

### 7.1 `source_context.json` (Output `decompose`)
```json
{
  "schema_version": "1.0",
  "job_id": "20261228_103000_abcd",
  "source": {
    "type": "local",
    "input": "D:\\Videos\\podcast.mp4",
    "canonical_path_or_url": "D:\\Videos\\podcast.mp4",
    "video_id": "local_a1b2c3d4e5",
    "title": "podcast",
    "channel": "",
    "duration_seconds": 1824.5,
    "width": 1920,
    "height": 1080,
    "fps": 30.0,
    "has_audio": true
  },
  "options": {
    "target_duration": "30s",
    "target_clip_count": null,
    "range_start": 0.0,
    "range_end": 1824.5,
    "focus_prompt": null
  },
  "heatmap": [],
  "transcript_source": "whisper_base",
  "transcript": [
    { "start": 0.0, "end": 3.4, "text": "...", "engagement": 0.0 }
  ]
}
```
Untuk sumber YouTube: `source.type = "url"`, `video_id` adalah YouTube ID, `transcript_source` misalnya `"supadata"`, `"youtube_transcript_api"`, `"yt_dlp"`, `"manual_srt"`, atau `"whisper_base"`.

### 7.2 `clips.json` / `analysis.json` (Input `render`, Output `analyze` atau Agent Lokal)
```json
{
  "schema_version": "1.0",
  "job_id": "20261228_103000_abcd",
  "analyzer": {
    "mode": "agent",
    "provider": "local-agent",
    "model": "agent-current"
  },
  "source": {
    "type": "local",
    "canonical_path_or_url": "D:\\Videos\\podcast.mp4",
    "video_id": "local_a1b2c3d4e5",
    "title": "podcast",
    "channel": "",
    "duration_seconds": 1824.5
  },
  "summary": "Ringkasan 1-2 kalimat isi video #topik #clips",
  "clips": [
    {
      "clip_index": 1,
      "title": "Pembicara Bongkar Rahasia Produktivitas",
      "start_time": 112.4,
      "end_time": 146.8,
      "hook_time": 115.0,
      "virality_score": 92,
      "reason": "Opening kontroversial dengan angka konkret.",
      "key_quotes": ["..."],
      "transcript": "...",
      "title_suggestion": "...",
      "caption_suggestion": "...",
      "hashtag_suggestion": "#produktivitas #podcast"
    }
  ]
}
```
*Field opsional baru:* `reason` (penjelasan singkat mengapa klip dipilih — membantu editing/review lanjut) dan `clip_index` (diisi otomatis jika kosong). Field wajib yang dijaga kompatibel dengan Cheat Clip PRO: `title`, `start_time`, `end_time`, `hook_time`, `virality_score`, `key_quotes`, `transcript`, `title_suggestion`, `caption_suggestion`, `hashtag_suggestion`.

### 7.3 `manifest.json` (Output Akhir `render` — Pasangan MP4 + JSON)
```json
{
  "schema_version": "1.0",
  "job_id": "20261228_103000_abcd",
  "status": "completed",
  "created_at": "2026-12-28T10:30:00+07:00",
  "completed_at": "2026-12-28T10:36:12+07:00",
  "source": { "...": "sama dengan source_context.json" },
  "analyzer": { "...": "sama dengan analysis.json" },
  "render_settings": {
    "aspect_ratio": "9:16",
    "background_style": "black",
    "enable_face_tracking": true,
    "streamer_preset": "none",
    "caption_style": "viral_pop",
    "caption_font": "Montserrat",
    "encoder_requested": "auto",
    "encoder_used": "libx264"
  },
  "outputs": {
    "manifest_path": "D:\\Projects\\Clips-Hamcuu\\jobs\\20261228_103000_abcd\\manifest.json",
    "clips_dir": "D:\\Projects\\Clips-Hamcuu\\jobs\\20261228_103000_abcd\\clips",
    "hyperframes_rows_path": "D:\\Projects\\Clips-Hamcuu\\jobs\\20261228_103000_abcd\\hyperframes_rows.json",
    "zip_path": null
  },
  "clips": [
    {
      "clip_index": 1,
      "id": "clip_01",
      "status": "completed",
      "title": "Pembicara Bongkar Rahasia Produktivitas",
      "start_time": 112.4,
      "end_time": 146.8,
      "duration_seconds": 34.4,
      "hook_time": 115.0,
      "hook_offset_seconds": 2.6,
      "virality_score": 92,
      "reason": "Opening kontroversial dengan angka konkret.",
      "key_quotes": ["..."],
      "transcript": "...",
      "title_suggestion": "...",
      "caption_suggestion": "...",
      "hashtag_suggestion": "#produktivitas #podcast",
      "face_box": { "found": true, "cx": 0.51, "cy": 0.34, "w": 0.21, "h": 0.26 },
      "word_timestamps_source": "faster_whisper_base",
      "video_path": "D:\\...\\clips\\clip_01_pembicara-bongkar-rahasia.mp4",
      "metadata_path": "D:\\...\\clips\\clip_01_pembicara-bongkar-rahasia.json",
      "width": 1080,
      "height": 1920,
      "fps": 30.0,
      "file_size_bytes": 12485760,
      "encoder_used": "libx264",
      "hyperframes": {
        "schema_version": "1.0",
        "composition_id": "clip_01",
        "width": 1080,
        "height": 1920,
        "fps": 30.0,
        "duration_seconds": 34.4,
        "media_start_seconds": 0.0,
        "has_audio": true,
        "video_src": "assets/clip_01_pembicara-bongkar-rahasia.mp4",
        "source_video_path": "D:\\...\\clips\\clip_01_pembicara-bongkar-rahasia.mp4",
        "safe_zones": {
          "action_safe_percent": 90,
          "title_safe_percent": 80,
          "suggested_caption_zone": "bottom_safe",
          "suggested_title_zone": "top_safe"
        },
        "subject_anchor": {
          "face_found": true,
          "cx": 0.51,
          "cy": 0.34,
          "w": 0.21,
          "h": 0.26
        },
        "hook": {
          "offset_seconds": 2.6,
          "suggested_duration_seconds": 3.0,
          "headline": "Pembicara Bongkar Rahasia Produktivitas"
        },
        "captions": {
          "source": "faster_whisper_base",
          "words_path": "clips/clip_01_pembicara-bongkar-rahasia.words.json",
          "word_count": 68,
          "style_preset": "viral_pop",
          "font_family": "Montserrat",
          "needs_font_face": false
        },
        "tracks": {
          "video": { "id": "clip-01-video", "track_index": 0, "has_audio": true },
          "graphics": { "id": "clip-01-overlay", "track_index": 1, "track_kind": "graphics" },
          "captions": { "id": "clip-01-captions", "track_index": 2, "track_kind": "captions" }
        },
        "variables": {
          "name": "clip_01",
          "headline": "Pembicara Bongkar Rahasia Produktivitas",
          "caption": "...",
          "hashtags": "#produktivitas #podcast",
          "video_src": "assets/clip_01_pembicara-bongkar-rahasia.mp4",
          "hook_offset": 2.6,
          "duration": 34.4
        },
        "notes": "Bawa MP4 ke assets/ proyek HyperFrames atau gunakan variabel dari hyperframes_rows.json untuk render --batch."
      },
      "latest_review": null,
      "error": null
    }
  ],
  "summary_stats": {
    "total": 5,
    "completed": 5,
    "failed": 0
  }
}
```
Setiap file `clip_XX_<slug>.json` berisi objek klip yang sama seperti elemen `manifest.clips[]` ditambah `source_video_id` dan `schema_version`, sehingga satu pasangan `.mp4` + `.json` bisa dipindahkan berdiri sendiri langsung ke pipeline HyperFrames.

**Catatan blok `hyperframes` & `hyperframes_rows.json`:**
- Selaras dengan kontrak HyperFrames: `width`/`height` (`1080×1920`), `fps`, `duration_seconds` (`data-duration`), `media_start_seconds` (`data-media-start`), `has_audio` (`data-has-audio="true"`), path relatif `assets/...`, zona aman 90% action-safe / 80% title-safe, track `graphics`/`captions`, serta daftar font bundled HyperFrames (menandai `needs_font_face: true` bila font seperti `Anton`/`Bebas Neue` butuh `@font-face` lokal).
- File `hyperframes_rows.json` (opsional, dibuat otomatis saat render selesai; bisa dimatikan dengan `--no-hyperframes-rows`) memakai format `{ "rows": [ { "name": "clip_01", "headline": "...", ... } ] }` yang berisi nilai primitif (string/number/boolean, tanpa `null`/object/array) agar langsung kompatibel dengan `npx hyperframes render --batch`.
- File `clip_XX_<slug>.words.json` (dibuat bila word timestamps tersedia) menyimpan array `[{ "word": "...", "start": 0.12, "end": 0.45 }]` dalam waktu **lokal klip** (mulai dari `0.0`) agar HyperFrames mudah membangun animasi caption/kinetic text.
- Jika Clips-Hamcuu dijalankan dengan opsi `--clean-for-hyperframes` (opsional, untuk tahap lanjut), subtitle tidak dibakar ke MP4 (`--no-subtitles`) dan title PNG dilewati supaya HyperFrames bebas merender teks kinetik sendiri di atas video bersih.

### 7.4 `reviews/reviews.jsonl` & `reviews/memory_summary.md` (Memori Feedback Viral 1–10)
Satu baris JSON per entri di `reviews/reviews.jsonl` (append-only agar aman di-edit/audit):
```json
{
  "schema_version": "1.0",
  "review_id": "rev_20261229_140000_ab12",
  "reviewed_at": "2026-12-29T14:00:00+07:00",
  "job_id": "20261228_103000_abcd",
  "clip_id": "clip_01",
  "clip_index": 1,
  "clip_title": "Pembicara Bongkar Rahasia Produktivitas",
  "source_video_id": "local_a1b2c3d4e5",
  "duration_seconds": 34.4,
  "predicted_virality_score": 92,
  "viral_score_actual": 9,
  "platform": "tiktok",
  "post_url": "https://...",
  "metrics": { "views": 120000, "likes": 8400 },
  "tags": ["hook-kuat", "angka-konkret", "pacing-cepat"],
  "notes": "Hook 2.6 detik langsung menahan retensi; topik kontroversial memicu komentar."
}
```
`reviews/memory_summary.md` diregenerasi otomatis setiap kali `review add` dipanggil:
- Total klip direview, rata-rata skor aktual (1–10), perbandingan dengan prediksi awal.
- Pola skor tinggi (`>= 8`): karakteristik hook, rentang durasi, tag, dan contoh ringkas.
- Pola skor rendah (`<= 4`): hal yang sebaiknya dihindari.
- Batas ukuran ringkasan dijaga pendek (maks ~2 KB / top 5 contoh tinggi + 5 contoh rendah) agar hemat konteks saat dibaca agent maupun disuntikkan ke prompt Gemini/`agent_brief.md`.

### 7.5 `state.json` (Pelacakan Background Job)
```json
{
  "schema_version": "1.0",
  "job_id": "20261228_103000_abcd",
  "command": "run",
  "status": "running",
  "stage": "rendering",
  "progress_percent": 58,
  "detail": "Rendering clip 2/5...",
  "pid": 12345,
  "started_at": "...",
  "updated_at": "...",
  "finished_at": null,
  "artifacts": {
    "source_context_path": "...",
    "analysis_path": null,
    "manifest_path": null,
    "log_path": "..."
  },
  "clips": [
    { "clip_index": 1, "status": "completed", "progress_percent": 100, "error": null },
    { "clip_index": 2, "status": "rendering", "progress_percent": 40, "error": null }
  ],
  "error": null
}
```
Status valid: `queued`, `running`, `awaiting_agent_clips`, `completed`, `completed_with_errors`, `failed`, `cancelled`.

---

## 8. Ekstensi AI Provider & Mode Local Agent

- Semua analyzer mengimplementasi kontrak `ClipAnalyzer`:
  - `analyze(source_context: SourceContext, options: AnalyzeOptions) -> AnalysisResult`
- Registry sederhana di `clips_hamcuu/analyzers/__init__.py`:
  - `"gemini"` (default) — memindahkan prompt, sanitasi judul orang-pertama, penemuan & fallback model Flash, retry 429/503/404, serta fallback berbasis heatmap dari `backend/main.py`.
  - `"mock"` — menghasilkan klip contoh deterministik untuk pengujian end-to-end tanpa biaya API key.
  - Provider masa depan (OpenAI-compatible / Anthropic / Ollama / dll.) cukup menambah 1 file di `analyzers/` dan 1 baris di registry.
- **Mode `agent` (Local Agent):**
  - Tidak memanggil LLM eksternal sama sekali.
  - `clips-hamcuu decompose <source>` menulis `source_context.json` dan `agent_brief.md`.
  - Agent membaca `source_context.json` (untuk video panjang, transkrip dipecah/diringkas dengan chunking bila melebihi batas baris), menentukan klip sesuai aturan, lalu menulis `clips.json`.
  - `clips-hamcuu render <clips.json>` memvalidasi JSON lalu merender semua MP4 + `manifest.json`.
  - Jika user meminta agent (mis. Hamcuu_CEO atau bot programmer/clipper) menjalankan Clips-Hamcuu dalam mode lokal, agent menjalankan alur `decompose` → analisis sendiri → `render`.

---

## 9. Penanganan Transkrip & Edge Case Video Lokal

1. **Video lokal tanpa audio:** `ffprobe` mendeteksi `has_audio = false`. Jika tidak ada `--subtitles`, gagal dengan pesan jelas (`no_audio_and_no_subtitles`) agar tidak membuang waktu menjalankan `faster-whisper`.
2. **Video lokal panjang (>60 menit) di CPU RAM 8 GB:**
   - Ekstrak audio mono 16kHz `.wav` sementara di `D:\Projects\Clips-Hamcuu\jobs\<job_id>\tmp\` sebelum dikirim ke `faster-whisper` (jauh lebih hemat RAM dibanding membuka video HD langsung).
   - Default model `faster-whisper`: `base` (`compute_type="int8"`, `device="cpu"`). Simpan cache hasil transkrip (`source_context.json`) agar re-analyze atau re-render tidak mengulang transkripsi.
   - Hormati `--range-start` / `--range-end` saat ekstraksi audio supaya hanya bagian yang dicari yang ditranskripsi.
3. **Word-level timestamps saat render & handoff HyperFrames:**
   - Jika `transcript_source` berasal dari `faster-whisper` full-video dengan word timestamps, simpan `words` di cache internal job (dan export `clip_XX_<slug>.words.json` dalam waktu relatif klip `0.0..duration` untuk HyperFrames) agar animasi kata/karaoke jauh lebih presisi daripada pembagian rata.
   - Jika sumber transkrip berupa SRT/YouTube/tanpa word timestamps, pertahankan metode Cheat Clip PRO (bagi rata per baris; fallback `faster-whisper` per-klip jika transkrip kosong).
4. **Slicing video lokal:**
   - Pakai `ffmpeg -ss <start> -to <end> -i <input> -c:v libx264 -preset ultrafast -crf 18 -c:a aac` (atau stream copy bila dekat keyframe, tapi re-encode cepat menjamin akurasi frame saat potong). *Keputusan builder:* gunakan re-encode cepat `-ss` sebelum `-i` + `-t` akurat agar awal klip tidak macet/blank beberapa detik.
5. **Validasi output:**
   - Jika 1 klip gagal dirender, lanjutkan klip berikutnya dan tandai job `completed_with_errors` (jangan buang klip lain yang sudah selesai).
   - Selalu cek keberadaan & ukuran file MP4 (`> 1000` byte) sebelum menandai klip `completed`.
6. **Keamanan & Path:**
   - Tidak ada shell=True saat memanggil `ffmpeg`/`ffprobe`/`yt-dlp`.
   - Tidak menyimpan `api_key`, `cookies`, atau `proxy` berisi kredensial di JSON output maupun log.
   - `cookies.txt` hanya dibaca jika ada/diberikan via `--cookies` atau path standar proyek.
   - Path Windows dengan spasi di-escape benar saat dilempar ke filter `ass=` / `subtitles=` FFmpeg (gunakan path relatif dari `cwd=job_tmp_dir` atau escaping drive colon `\:` sesuai Windows FFmpeg).
7. **Pembersihan temp:**
   - Audio/slice temp per-job dihapus otomatis setelah `render` sukses (kecuali `--keep-temp` diaktifkan). `source_context.json`, `analysis.json`/`clips.json`, `manifest.json`, `hyperframes_rows.json`, `state.json`, `run.log`, dan folder `clips/` (termasuk `.mp4`, `.json`, `.words.json`) tetap dipertahankan.

---

## 10. Skill Integration (`clips-hamcuu`) & Memori Review

Folder `D:\Projects\Clips-Hamcuu\skill\clips-hamcuu\SKILL.md` berisi panduan ringkas untuk agent:
- Kapan memakai Clips-Hamcuu & lokasi executable (`.venv\Scripts\python.exe -m clips_hamcuu` atau `clips-hamcuu.exe`).
- **Alur 1 — Default API mode:** `run <source> --background --json` → polling `status <job_id> --json` → baca `manifest.json` + `.mp4`.
- **Alur 2 — Local Agent mode:** baca `reviews/memory_summary.md` → `decompose <source> --json` → baca `source_context.json` + `agent_brief.md` → susun & tulis `clips.json` sesuai aturan + pelajaran review → `render <clips.json> --background --json` → polling `status` → baca `manifest.json`.
- **Alur 3 — Handoff ke HyperFrames:** baca blok `hyperframes` di `clip_XX_<slug>.json` / `manifest.json` (plus `clip_XX_<slug>.words.json` dan `hyperframes_rows.json`), salin/tautkan MP4 ke `assets/` proyek HyperFrames (gunakan `--clean-for-hyperframes` bila ingin caption/overlay kinetik murni dibuat di HyperFrames), lalu jalankan workflow skill `hyperframes`.
- **Alur 4 — Review pasca-publikasi (memori viral 1–10):** setelah klip selesai diunggah dan performanya dinilai, agent menjalankan `clips-hamcuu review add <job_id> --clip <id> --score <1-10> --platform ... --notes "..." --tags "..."`. Setiap sesi berikutnya, agent membaca `reviews/memory_summary.md` (selain yang otomatis disuntikkan ke prompt) agar kualitas pemilihan klip terus membaik.
- **Target distribusi skill (disetujui user):** Hanya untuk **2 bot**: `hamcuu_ceo` dan `kilat_clip` (profil terverifikasi ada di `C:\Users\Hamcuu\AppData\Local\hermes\profiles\`). Keduanya membaca sumber skill & memori review bersama di `D:\Projects\Clips-Hamcuu\skill\` dan `D:\Projects\Clips-Hamcuu\reviews\memory_summary.md` (melalui `skills.external_dirs` pada config masing-masing profil saat tahap instalasi nanti). **Belum dipasang sekarang** sampai ada instruksi eksekusi/instalasi.
- Daftar opsi render paling sering dipakai dan cara penanganan error umum (`missing_api_key`, `bot_check_cookies`, `whisper_slow`, `ffmpeg_missing`).

---

## 11. Verification Plan (High-Level)

- `clips-hamcuu doctor --json` melaporkan seluruh status tool & encoder tanpa error.
- Uji unit: parser SRT/VTT/TXT, sanitasi judul orang pertama, validasi timestamp & overlap klip, generator blok `hyperframes` + `hyperframes_rows.json` (validasi tanpa `null`/object/array sesuai kontrak `--batch`), `review add/list/summary` (validasi skor 1–10, append `reviews.jsonl`, regenerasi `memory_summary.md`, injeksi memori ke prompt), atomic JSON writer, redaksi secret pada config/manifest.
- Uji end-to-end **mode mock + video lokal sintetis** (dibuat cepat via `ffmpeg testsrc` + tone audio 15 detik, tanpa internet & tanpa API key):
  - `run --analyzer mock --subtitles sample.srt` menghasilkan `.mp4` valid (1080×1920, durasi sesuai) + `manifest.json` + `clip_XX.json` (dengan blok `hyperframes`) + `hyperframes_rows.json`.
  - `run --analyzer mock --clean-for-hyperframes` menghasilkan MP4 bersih tanpa burned-in subtitle/title PNG.
  - `decompose` → agent tulis `clips.json` → `render --background` → `status` hingga `completed` → `review add <job_id> --clip 1 --score 9 --notes "..."` → cek `reviews.jsonl` & `memory_summary.md` & kemunculannya pada `decompose` berikutnya.
- Uji URL YouTube (opsional saat user menyediakan URL uji &/atau API key Gemini).

---

## 12. Left to the Builder / Minor Decisions

Keputusan teknis kecil yang bisa diputuskan saat implementasi tanpa mengubah tujuan:
- Penamaan file slug klip (mis. `clip_01_<max-40-chars>.mp4`).
- Struktur internal folder `jobs/` (satu sumber kebenaran: `D:\Projects\Clips-Hamcuu\jobs\<job_id>\`).
- Pengaturan `max_lines` chunking transkrip untuk video sangat panjang pada mode `gemini` (warisi default 800 / 2500 baris dari Cheat Clip PRO; untuk `agent_brief.md` cukup cantumkan jumlah baris & saran baca bertahap).
- Pembuatan wrapper `.cmd` / editable install `pip install -e .` agar command `clips-hamcuu` mudah dipanggil dari mana saja.
- Penyimpanan `SUPADATA_API_KEYS` & proxy tetap dibaca dari `.env` (`config.py`) persis seperti Cheat Clip PRO; tidak perlu flag CLI baru kecuali `--cookies` dan `--proxy`.
- Mapping daftar font bundled HyperFrames (dipakai untuk mengisi flag `needs_font_face` di blok `hyperframes`).

---

## 13. Decisions Locked

Semua keputusan desain sudah disetujui user (belum ada instalasi atau implementasi kode dilakukan):

1. **Lokasi proyek & kontrak output HyperFrames:** `D:\Projects\Clips-Hamcuu`, blok `hyperframes` di `manifest.json` & `clip_XX_<slug>.json`, `clip_XX_<slug>.words.json`, `hyperframes_rows.json` (`--batch`), dan flag opsional `--clean-for-hyperframes`.
2. **Engine transkripsi lokal:** `faster-whisper` (`base`, `compute_type="int8"`, `device="cpu"`).
3. **Target bot skill & memori `review` (1–10):** Hanya untuk 2 bot — **`hamcuu_ceo`** dan **`kilat_clip`** — berbagi skill di `D:\Projects\Clips-Hamcuu\skill\` dan memori di `D:\Projects\Clips-Hamcuu\reviews\memory_summary.md`.
4. **Status eksekusi:** Jangan instalasi atau modifikasi profil dulu; tahap berikutnya adalah menyusun rencana implementasi (`writing-plans`) atau menunggu aba-aba user untuk mulai eksekusi.
