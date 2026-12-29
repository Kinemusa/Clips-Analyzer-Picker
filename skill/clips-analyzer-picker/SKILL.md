---
name: clips-analyzer-picker
description: Use when analyzing local or YouTube video to select timestamped moments and produce complete JSON for HyperFrames agents.
---

# Clips Analyzer Picker

Gunakan skill ini saat pengguna ingin menganalisis video dan memilih momen dari transkrip. Hasil skill adalah JSON analisis; bukan video hasil edit.

## Kapan Dipakai
- Memilih momen dari file video lokal atau URL YouTube.
- Membuat satu `analysis.json` lengkap berisi transkrip dan momen terpilih untuk agent yang melanjutkan pekerjaan di HyperFrames.
- Memeriksa rentang waktu, konteks percakapan, alasan pemilihan, atau error proses analisis.

## Kapan Tidak Dipakai
- Membuat, mengedit, merender, atau mengekspor MP4. Gunakan skill editing/HyperFrames yang sesuai.
- Memilih momen hanya dari judul video atau dugaan tanpa bukti transkrip/timestamp.

## Langkah Kerja
1. **Cek masukan:** Pastikan sumber bisa diakses. Catat file/URL, durasi sumber, dan bahasa bila diketahui. Jangan mengunggah file lokal ke layanan luar tanpa persetujuan.
2. **Tentukan rentang:** Default 15 menit pertama. Pengguna boleh menentukan waktu mulai dan akhir pada posisi mana pun di video; panjang rentang maksimum 30 menit. Batas 30 menit adalah durasi yang dianalisis, bukan batas timestamp akhir. Jika akhir tidak diberikan, analisis 15 menit dari waktu mulai (atau dari 0), dipotong di akhir sumber.
3. **Transkripsikan rentang saja:** Gunakan subtitle yang pengguna sediakan bila ada; selain itu gunakan `faster-whisper` lokal. Jangan memproses bagian video di luar rentang terpilih. Transkripsi lokal tidak memakai token API, tetapi jika teks dikirim ke provider/agent, teks itu memakai konteks/token provider.
4. **Pilih momen:** Gunakan transkrip beserta waktu dan konteks. Untuk setiap momen, tulis alasan yang didukung isi transkrip. Skor viral adalah perkiraan editorial, bukan prediksi pasti.
5. **Tulis JSON lengkap:** Simpan seluruh transkrip dalam `transcript`; simpan momen dalam `clips`. Semua waktu relatif ke video sumber dan memuat detik numerik serta timecode `HH:MM:SS.mmm`. Hubungkan momen ke baris transkrip dengan `transcript_indexes`.
6. **Validasi hasil:** Pastikan JSON valid, seluruh baris transkrip ada, indeks momen mengacu pada baris yang benar, waktu akhir lebih besar dari waktu awal, dan sumber/rentang tercatat. Jangan membuat MP4 atau field crop/render.
7. **Laporkan:** Berikan lokasi `analysis.json`, jumlah momen dan rentang, sumber transkripsi/analyzer, error penting, serta tegaskan bahwa tidak ada render.

## Perintah CLI

Nama command baru: `clips-analyzer-picker`. Instalasi paket lokal memakai folder proyek `D:\Projects\Clips-Hamcuu`.

```bash
clips-analyzer-picker doctor --json
clips-analyzer-picker run "D:\\Videos\\podcast.mp4" --range-start 00:05:00 --range-end 00:15:00 --target-clip-count 2 --json
clips-analyzer-picker run "D:\\Videos\\podcast.mp4" --analyzer agent --json
clips-analyzer-picker decompose "D:\\Videos\\podcast.mp4" --subtitles "D:\\Videos\\podcast.srt" --json
clips-analyzer-picker status JOB_ID --json
```

`mock` hanya untuk mengetes pipeline, bukan LLM lokal dan bukan hasil analisis viral nyata. Mode agent meminta agent aktif memilih momen setelah membaca `agent_brief.md` dan `source_context.json`.

## Bentuk Hasil

`analysis.json` memiliki:
- `source`: jenis dan identitas sumber.
- `analyzed_range`: awal/akhir dalam detik dan timecode.
- `transcript`: seluruh baris transkrip, masing-masing berisi index, teks, detik awal/akhir, dan timecode.
- `clips`: judul, detik/timecode awal-akhir, hook bila ada, `transcript_indexes`, kutipan, alasan, serta skor editorial.

Jangan menambahkan dimensi output, aspect ratio, crop, encoder, video path hasil, fps output, track, overlay, atau instruksi render. Agent HyperFrames hilir yang menentukan komposisi/edit dari JSON.

## Error dan Troubleshooting
- `range_start` / `range_end` validation: berikan detik atau timecode `HH:MM:SS[.mmm]`; pastikan akhir lebih besar dari awal dan panjang rentang tidak lebih dari 30 menit.
- `whisper_duration_limit`: gunakan rentang lebih pendek atau subtitle. Default 15 menit; panjang maksimum rentang 30 menit.
- `no_audio_and_no_subtitles`: sumber lokal tidak punya audio; sediakan subtitle.
- `missing_api_key`: set `GEMINI_API_KEY` di `.env` proyek atau gunakan mode agent lokal yang tersedia. Jangan gunakan `mock` sebagai pengganti model nyata.
- Job `failed`: baca `state.json`/`run.log`, terjemahkan error teknis ke bahasa pengguna tanpa membuang pesan inti. Jangan mengarang error atau hasil.

## Aturan / Batasan
- Jangan merender video atau menjalankan perintah `render`; CLI produk JSON-only.
- Jangan menghapus atau menimpa sumber video, job lama, atau hasil lama tanpa izin.
- Jangan memindahkan atau mengubah folder proyek referensi `D:\\Clips\\Tools\\cheat-clip-pro-master`.
- Jangan pernah menyertakan API key, cookies, atau kredensial proxy dalam JSON, log, chat, maupun commit.
- Jangan menyebut skor editorial sebagai performa viral aktual.
- Folder skill ini disiapkan untuk `hamcuu_ceo` dan `kilat_clip`; jangan memasang atau mengubah profil Hermes tanpa persetujuan eksplisit.
