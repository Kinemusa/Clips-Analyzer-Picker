# Clips Analyzer Picker — Revisi Desain

- **Tanggal:** 2026-12-28
- **Status:** Menunggu persetujuan pengguna
- **Dokumen sebelumnya:** `2026-12-28-clips-hamcuu-design.md` — spesifikasi lama untuk MVP yang juga merender MP4; bagian yang bertentangan dengan dokumen ini diganti oleh revisi ini.
- **Tujuan revisi:** Mengubah produk menjadi alat analisis dan pemilih momen. Produk tidak merender atau membuat MP4.

## 1. Maksud

**Clips Analyzer Picker** menerima file video lokal atau URL YouTube, menganalisis rentang yang diminta, lalu menghasilkan satu JSON lengkap. JSON memuat transkrip seluruh rentang analisis dan daftar momen pilihan dengan waktu mulai/akhir. Agent dapat membaca JSON untuk melanjutkan pekerjaan di HyperFrames.

Alasan perubahan: keluaran utama yang dibutuhkan adalah data momen dan waktunya, bukan video hasil render. Menghapus render menghindari kerja CPU/encoder dan penyimpanan file video yang tidak diperlukan pada tahap ini.

## 2. Keputusan yang Sudah Dipilih

- **Nama produk:** `Clips Analyzer Picker` (ejaan Inggris yang disarankan).
- **Urutan pengembangan:** CLI JSON dahulu. UI tidak masuk implementasi tahap ini; UI tetap opsi masa depan.
- **Keluaran:** satu JSON hasil analisis untuk satu job. Tidak ada MP4 keluaran, fungsi render, atau metadata teknis render.
- **Isi transkrip:** seluruh transkrip dalam rentang analisis berada di JSON yang sama dengan momen pilihan.
- **Waktu tiap bagian transkrip dan momen:** simpan dalam dua bentuk:
  - detik numerik, misalnya `193.8`;
  - timecode `HH:MM:SS.mmm`, misalnya `00:03:13.800`.
- **Rentang default:** dari awal video selama 15 menit (900 detik), atau seluruh sumber jika sumber lebih pendek.
- **Rentang pilihan:** pengguna boleh menentukan awal dan akhir sendiri, termasuk timestamp di atas menit ke-30. Batas 30 menit adalah panjang maksimum rentang yang dianalisis (`end - start <= 1800` detik), bukan batas posisi timestamp.
- **Tanpa API:** `faster-whisper` lokal membuat transkrip; agent yang sedang bekerja memilih momen. `mock` hanya untuk pengujian pipeline dan bukan LLM.
- **HyperFrames:** aplikasi hanya menghasilkan JSON analisis yang bisa dibaca agent untuk pekerjaan lanjutan. Aplikasi tidak membuat komposisi, melakukan crop, menyetel format video, ataupun merender HyperFrames.
- **Data lama:** jangan menghapus job, MP4, atau JSON yang sudah ada. Revisi kode tidak mengubah atau merusak hasil lama.

## 3. Rentang Analisis

Opsi CLI perlu menyatakan rentang eksplisit, misalnya:

```text
clips-analyzer-picker analyze "D:\\Videos\\source.mp4"
clips-analyzer-picker analyze "D:\\Videos\\source.mp4" --range-start 00:30:00 --range-end 00:45:00
```

Rentang contoh kedua valid: durasi analisis 15 menit walau posisinya mulai pada menit ke-30. Rentang 00:10:00 sampai 00:45:00 tidak valid karena panjangnya 35 menit. CLI menolak rentang negatif, akhir sebelum/tepat awal, dan rentang di atas 30 menit dengan pesan yang menjelaskan batas panjang rentang.

Jika hanya awal yang diberikan tanpa akhir, aturan default perlu menjaga batas maksimum 30 menit. Untuk menghindari perilaku tersembunyi, dokumen implementasi perlu menetapkan apakah akhir otomatis `start + 900 detik` atau `min(durasi sumber, start + 900 detik)`. Pilihan desain yang disarankan: panjang default 15 menit dari `range_start`; bila tidak ada `range_start`, mulai dari 0.

Rentang yang dipilih juga menjadi rentang ekstraksi/transkripsi lokal. Jadi Whisper tidak perlu memproses bagian video di luar rentang itu. Default 15 menit mengurangi beban proses dan membatasi jumlah teks yang tersedia untuk konteks analisis. Batas 30 menit adalah pagar panjang rentang, tetapi **bukan jaminan jumlah token tetap tertentu**; token juga bergantung pada bahasa, kecepatan bicara, isi transkrip, dan cara agent memasukkan teks ke konteks.

## 4. Format JSON Hasil

Nama berkas yang disarankan: `analysis.json` di folder job. Semua waktu relatif ke awal video sumber, bukan relatif klip.

Contoh ringkas skema—transkrip di bawah hanya menampilkan beberapa baris untuk ilustrasi; hasil sebenarnya menyertakan seluruh baris dalam rentang:

```json
{
  "schema_version": "1.0",
  "job_id": "job_example",
  "source": {
    "type": "local",
    "path_or_url": "D:\\Videos\\source.mp4",
    "title": "source"
  },
  "analyzed_range": {
    "start_seconds": 0.0,
    "end_seconds": 900.0,
    "start_timecode": "00:00:00.000",
    "end_timecode": "00:15:00.000",
    "duration_seconds": 900.0
  },
  "transcript": [
    {
      "index": 0,
      "start_seconds": 0.0,
      "end_seconds": 4.8,
      "start_timecode": "00:00:00.000",
      "end_timecode": "00:00:04.800",
      "text": "What's good guys, in today's video..."
    },
    {
      "index": 1,
      "start_seconds": 193.8,
      "end_seconds": 197.2,
      "start_timecode": "00:03:13.800",
      "end_timecode": "00:03:17.200",
      "text": "Take those words off the screen!"
    }
  ],
  "clips": [
    {
      "clip_index": 1,
      "title": "A Chess Game Turns Into a Cheating Accusation",
      "start_seconds": 193.8,
      "end_seconds": 217.7,
      "start_timecode": "00:03:13.800",
      "end_timecode": "00:03:37.700",
      "hook_seconds": 194.5,
      "hook_timecode": "00:03:14.500",
      "transcript_indexes": [1, 2, 3],
      "transcript_excerpt": "Take those words off the screen! ... Bro, you're going to get banned.",
      "reason": "Konflik cepat meningkat dan punya taruhan yang jelas.",
      "virality_score": 89
    }
  ]
}
```

### Yang boleh ada

- Identitas dan informasi sumber yang diperlukan untuk menemukan video lagi.
- Rentang analisis.
- Seluruh baris transkrip beserta indeks, teks, detik, dan timecode.
- Momen pilihan dengan judul, rentang waktu, hook, tautan indeks baris transkrip, kutipan/teks relevan, alasan, dan skor editorial bila tetap diinginkan.
- Metadata analisis seperti sumber transkripsi dan analyzer, bila membantu audit.

### Yang tidak boleh ada

- Lokasi MP4 hasil render, lokasi render settings, encoder, ukuran/dimensi output, fps output, instruksi crop, aspect ratio, struktur track/overlay/caption HyperFrames, atau field yang menyiratkan video sudah dibuat.
- API key, cookies, token, atau proxy berkredensial.

Nilai `virality_score` adalah penilaian editorial dari analyzer/agent, bukan prediksi terukur dan bukan bukti performa publikasi.

## 5. Alur Penggunaan

1. Pengguna menjalankan CLI dengan file lokal atau URL dan rentang (default 15 menit, maksimal 30 menit per job).
2. Program mengambil metadata sumber dan membuat transkrip lokal hanya untuk rentang itu, kecuali subtitle yang disediakan pengguna dipakai.
3. Program menyimpan transkrip lengkap di konteks job untuk dibaca analyzer/agent.
4. Analyzer/agent memilih momen dan menulis satu `analysis.json` yang berisi transkrip lengkap + momen pilihan.
5. Agent hilir membaca JSON dan menentukan langkah HyperFrames. Clips Analyzer Picker tidak membuat video.
6. Pengguna dapat memakai status/log job bila analisis berjalan di background.

## 6. UI (Opsional, Bukan Cakupan Sekarang)

UI belum dipilih untuk tahap ini. Gagasan yang bisa dipertimbangkan nanti: pemutar video lokal/YouTube dan daftar momen; saat momen dipilih, player lompat ke timecode terkait. URL YouTube dapat memakai player YouTube; video lokal diputar dari file lokal. Kedua input menghasilkan kontrak JSON yang sama.

UI baru layak diprioritaskan setelah alur JSON stabil atau bila pengguna memerlukan tinjauan visual momen langsung. Tidak ada keputusan atau implementasi UI dalam revisi ini.

## 7. Perubahan yang Tercakup pada Revisi Berikutnya

Jika dokumen ini disetujui, perubahan implementasi berikutnya perlu:

- Mengubah nama CLI, label package/dokumentasi/skill menjadi `Clips Analyzer Picker` / `clips-analyzer-picker`; pertahankan folder proyek `D:\Projects\Clips-Hamcuu` untuk kompatibilitas path saat ini.
- Menghapus jalur render MP4 dan opsi render dari antarmuka produk, bukan sekadar menyembunyikannya dari output.
- Menyelaraskan skema dan validator untuk transkrip penuh + timecode pada transkrip dan momen.
- Mengubah default panjang analisis dari 30 menit ke 15 menit; izinkan override sampai 30 menit untuk rentang pilihan pada posisi mana pun dalam sumber.
- Memastikan rentang yang sama digunakan untuk ekstraksi audio/transkripsi Whisper.
- Memperbarui README dan skill agar agent memahami keluaran JSON-only serta batas rentang.
- Mempertahankan pembacaan data lama yang aman; tidak menghapus hasil lama atau mengubah profil Hermes pada tahap desain.

## 8. Pendekatan yang Dipertimbangkan

1. **JSON lengkap satu file — dipilih pengguna.** Transkrip seluruh rentang dan momen ada dalam satu berkas. Mudah dibaca, diaudit, dan memberi konteks penuh kepada agent. Kekurangan: JSON lebih besar dan agent dapat memakai lebih banyak konteks bila seluruh isi dimuat.
2. **JSON momen ringkas + transkrip file terpisah.** Hemat konteks saat hanya membaca kandidat. Kekurangan: perlu mengelola/membuka dua file dan konteks tidak terlihat langsung di berkas hasil utama.
3. **UI bersama pipeline analisis sekarang.** Memungkinkan pemilihan momen langsung dari player, tetapi menambah ruang kerja dan tidak dibutuhkan untuk menguji keluaran JSON. Ditunda.

## 9. Hal untuk Persetujuan

- Apakah format JSON lengkap di atas sudah sesuai: seluruh transkrip dalam `transcript`, dan momen menunjuk baris terkait lewat `transcript_indexes`?
- Apakah `virality_score` dan `hook_seconds` tetap diinginkan sebagai metadata analisis, tanpa field render?
- Apakah usulan perilaku rentang tanpa `--range-end` benar: mulai dari `--range-start` (atau 0) selama 15 menit, dipotong di akhir sumber bila sumber lebih pendek?
