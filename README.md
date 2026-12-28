# Clips Analyzer Picker

**Status: WIP.** CLI Python untuk menganalisis video lokal atau YouTube dan memilih momen. Target keluaran: satu JSON berisi transkrip lengkap beserta momen yang terpilih. Aplikasi ini tidak merender MP4. Handoff HyperFrames dilakukan agent hilir dari JSON tersebut.

Implementasi JSON-only masih berjalan; beberapa tes lama yang mengharapkan renderer belum diperbarui. Jangan gunakan README ini sebagai klaim bahwa semua fitur sudah siap.

## Rencana perilaku

- Rentang default: 15 menit dari posisi awal yang dipilih (atau dari awal video). Berakhir lebih awal bila sumber habis.
- Pengguna boleh memilih posisi waktu mana pun di sumber. Panjang rentang maksimal 30 menit; batas ini bukan batas timestamp menit ke-30.
- Hasil analisis: satu `analysis.json` berisi transkrip lengkap, timecode, momen pilihan, kutipan, alasan, dan skor editorial.
- Transkripsi lokal memakai `faster-whisper`; agent memilih momen. Transkripsi lokal tidak memakai token API, tetapi analisis agent/API tetap memakai konteks/token sesuai provider.
- UI ditunda; tahap sekarang CLI saja.

## Setup lokal (Windows)

```bat
cd /d D:\Projects\Clips-Hamcuu
copy .env.example .env
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install -e .
```

FFmpeg dan FFprobe perlu tersedia di `PATH`. Isi `GEMINI_API_KEY` pada `.env` bila memakai provider Gemini. Jangan commit `.env`, cookies, log, hasil job, atau data review.

## Perintah

Setelah instalasi entry point baru:

```bat
clips-analyzer-picker doctor --json
clips-analyzer-picker run "D:\Videos\podcast.mp4" --range-start 00:30:00 --range-end 00:45:00 --json
clips-analyzer-picker run "D:\Videos\podcast.mp4" --analyzer agent --json
```

Rentang waktu CLI dan keluaran JSON masih dalam tahap implementasi. Untuk analyzer `mock`, gunakan hanya untuk pengujian; itu bukan LLM lokal.

## Data dan privasi

- `.gitignore` mengecualikan virtualenv, cache, hasil job, media lokal, rahasia, dan data review.
- Font sistem `seguiemj.ttf` dikecualikan karena aset sistem lokal dan tidak diperlukan untuk JSON-only.
- Folder kerja yang sedang dipakai tetap `D:\Projects\Clips-Hamcuu` agar job lama tidak berpindah.
- File job yang sudah ada tidak dihapus.
- Repo referensi `D:\Clips\Tools\cheat-clip-pro-master` tidak diubah.
- Folder skill hanya disimpan di repo; tidak dipasang ke profil Hermes.
