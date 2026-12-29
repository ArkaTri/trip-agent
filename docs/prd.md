# PRD — Trip Agent (MVP)

Versi 1.2 · 29 Des 2026 · Status: **disetujui** · Pemilik: Arka
Label: FAKTA = ada sumber; ASUMSI = perkiraan, diukur saat build.

---

## 1. Ringkasan
Trip Agent membantu grup kecil (1–20 orang) menyusun rencana liburan darat di Pulau Jawa dengan kendaraan pribadi. Hasilnya: jadwal per hari dengan waktu tempuh yang dicek, estimasi biaya total, dan patungan per orang. Rencana tampil sebagai tabel yang bisa diedit dan dibagikan lewat link baca-saja.

## 2. Masalah
- Rencana liburan grup biasanya disusun manual di grup chat: cari tempat di Maps/TikTok, kira-kira waktu tempuh, hitung biaya di catatan. Lama dan sering salah: tempat ternyata tutup, jadwal terlalu padat, biaya bensin/tol/parkir lupa dihitung.
- Chatbot umum bisa membuat itinerary, tapi (ASUMSI, diukur lewat benchmark B di `eval-plan.md`): waktu tempuh tidak dicek sistematis, biaya tidak lengkap, hasil berupa teks yang sulit diedit dan dibagikan.

## 3. Tujuan
**Produk**
- G1. Pengguna mendapat rencana siap pakai dalam ≤60 detik (p95).
- G2. Setiap slot punya status jujur: **lolos / gagal / belum diketahui**, dengan alasan.
- G3. Biaya total dan per orang dihitung dengan rumus terbuka dan asumsi yang bisa diedit.

**Teknis**
- G4. Deploy + monitoring produksi.
- G5. Integrasi API pihak ketiga dengan kredensial aman (OIDC, tanpa access key permanen).
- G6. SQL + job terjadwal (rollup metrik, refresh data).
- G7. Frontend TypeScript.
- G8. CI/CD dengan gerbang eval.

## 4. Non-goal (tidak dikerjakan di MVP)
Booking/pembayaran · transport umum (kereta/pesawat/bus) selain input biaya manual · tujuan di luar Pulau Jawa · memori perilaku pengguna · voting grup · titik kumpul dari banyak kota · mode akhir pekan/date · notifikasi · aplikasi mobile native.

## 5. Pengguna sasaran
| Persona | Siapa | Yang dibutuhkan |
|---|---|---|
| P1 Penyusun rencana | 20–35 th, ditunjuk menyusun rencana keluarga/teman, mobil/motor pribadi, liburan 1–4 hari saat long weekend | Jadwal masuk akal + total biaya cepat |
| P2 Anggota grup | Menerima link dari P1 | Lihat jadwal dan berapa yang harus dibayar |
| P3 Pengunjung | Ingin melihat hasil tanpa mengisi form | Contoh rencana siap buka |

## 6. Cerita pengguna & kriteria penerimaan
Urutan = prioritas. Kalau waktu kurang, potong **dari bawah**.

| # | Cerita | Kriteria penerimaan |
|---|---|---|
| 1 | Sebagai tamu, saya mengisi form dan mendapat rencana | Validasi di klien dan server; kuota tamu 3 rencana/hari; progress tampil; selesai ≤60 dtk p95 |
| 2 | Rencana disusun dari tempat nyata | Setiap tempat punya ID penyedia valid; LLM hanya memilih dari kandidat |
| 3 | Rencana dicek otomatis | Validator deterministik menandai tiap slot lolos/gagal/belum diketahui + alasan; slot gagal diperbaiki 1x otomatis |
| 4 | Saya bisa mengedit tabel | Ubah jam, hapus, tambah slot, ganti tempat; validasi ulang ≤5 dtk; tiap simpan = versi baru; konflik versi ditolak dengan pesan |
| 5 | Saya melihat lokasi di peta | Pin per slot per hari + atribusi penyedia |
| 6 | Saya melihat biaya dan patungan | BBM, tol, parkir, tiket, makan, penginapan, lain-lain → total + per orang; asumsi bisa diedit |
| 7 | Saya membagikan rencana | Link baca-saja dengan token acak 128-bit; bisa dicabut |
| 8 | Saya memberi rating | 1–5 + komentar ≤500 karakter |
| 9 | Pengunjung bisa mencoba tanpa mengisi form | 3 rencana contoh (tersimpan di database) terbuka tanpa sesi dan tanpa menjalankan pembuatan rencana baru |
| 10 | Pemilik melihat metrik | Halaman admin: rencana/hari, pengguna unik, edit, link, rating, error, latensi, biaya |
| 11 | Infrastruktur andal | Deploy otomatis, CI dengan gerbang eval, log + error tracking, kuota & rate limit, job harian |
| 12 | Saya login agar rencana tamu tersimpan di akun | Login Google menautkan sesi tamu (data tidak hilang); **prioritas terakhir** |

**Stretch** (hanya kalau sisa waktu): ekspor PNG ringkasan rencana + biaya, tombol "Cari di TikTok" per tempat.

Catatan: no. 11 tidak dipotong habis. Minimal yang wajib ada: deploy otomatis, CI lint+test+eval fixture, kuota + kill switch, log error.

## 7. Input & output
**Input** (detail tipe dan batas di `data-schema.md` → TripRequest):
jumlah orang · tanggal mulai · jumlah hari (1–4) · jam berangkat · kota asal · tujuan · titik mampir (maks 2) · area penginapan + biaya per malam (opsional; wajib untuk staycation) · kendaraan (mobil/motor, jumlah, jenis BBM) · mode (vacation/staycation) · level budget (hemat/sedang/nyaman) · preferensi (halal, ramah anak) · tol per kendaraan (opsional) · catatan ≤200 karakter.

**Output**:
- Per hari: daftar slot (jam mulai–selesai, jenis, tempat/kegiatan, jeda dari slot sebelumnya yang sudah mencakup waktu tempuh, perkiraan biaya per orang, status validasi + alasan, link "Buka di Google Maps").
- Ringkasan biaya: per komponen, total, per orang, selisih pembulatan, asumsi yang dipakai.
- Peringatan (contoh: hari libur nasional, menyetir >8 jam).
- Atribusi sumber data.

## 8. Metrik keberhasilan
**Kualitas (gerbang CI, golden set fixture sintetis)**
- 0 tempat tanpa ID penyedia valid.
- 100% hitungan biaya dan patungan benar.
- 100% output lolos skema; 0 slot tumpang tindih.
- ≥95% slot (yang datanya tersedia) lolos validator setelah 1x perbaikan — diukur di live eval.

**Operasional (produksi)**
- Latensi generate p50 ≤30 dtk, p95 ≤60 dtk.
- Error rate job <5%.
- Biaya pembuatan ≤ US$0,15 per rencana.

**Produk (7 hari setelah rilis)**
- ≥20 orang unik membuat rencana.
- Dipantau: % rencana diedit, % link dibuat, % link dibuka orang lain, rating rata-rata.

**Baseline**
- Benchmark B: jumlah kesalahan per rencana dari ChatGPT, Gemini, MaiA untuk 5 kasus yang sama (lihat `eval-plan.md`).
- Peserta uji 1: menit menyusun rencana manual vs dengan Trip Agent.

## 9. Batasan & asumsi
- Data tempat, rute, dan peta: Amazon Location Service dengan GrabMaps; cakupan Indonesia (FAKTA). Penyedia ini tidak menyediakan jam buka di region yang dipakai (FAKTA, `spike-results.md`); jam buka hanya dicek untuk tempat populer yang dikurasi manual (ADR-013).
- Infrastruktur AWS berjalan dengan kredit terbatas yang berakhir 7 Mar 2027. Ada batas biaya, kill switch, dan jalur migrasi (`architecture.md`).
- LLM: Amazon Bedrock. Bedrock tidak menyimpan prompt/hasil dan tidak memakainya untuk melatih model (FAKTA).
- Semua tujuan MVP di zona WIB (Pulau Jawa).
- Harga tiket dan makan = perkiraan, ditandai "perkiraan" dan bisa diedit.

## 10. Risiko utama
| Risiko | Dampak | Mitigasi |
|---|---|---|
| Jam buka hanya ada untuk tempat kurasi | Banyak slot "belum diketahui" | Kurasi ±50 tempat populer; status jujur + link Google Maps; pesan produk tidak menjanjikan jam buka semua tempat |
| Kredit habis sebelum 7 Mar 2027 | Akun ditangguhkan, aplikasi mati | Kuota per pengguna + batas global harian + kill switch + AWS Budgets |
| Model Bedrock terpilih ditarik dari `us-east-1` | Planner tidak jalan | Tiga kandidat lolos uji awal; ganti lewat env + live eval |
| Sepi pengguna | Metrik produk tidak tercapai | Rencana contoh dan link bagikan |
| Molor | Rilis mundur | Tanggal tetap, potong lingkup dari bawah |

## 11. Rilis
Target rilis MVP: Januari 2027, sebelum long weekend Imlek 5–7 Feb 2027. Metrik produk diukur 7 hari setelah rilis.

## 12. Dokumen terkait
`domain.md` (aturan & istilah) · `data-schema.md` · `architecture.md` · `adr.md` · `api.md` · `flows.md` · `security-config.md` · `eval-plan.md` · `../.env.example`

## Sumber
- GrabMaps di Amazon Location (cakupan Indonesia): https://aws.amazon.com/location/grabmaps
- Perlindungan data Bedrock: https://docs.aws.amazon.com/bedrock/latest/userguide/data-protection.html
- Kredit dan masa berlaku Free plan: https://aws.amazon.com/free/faqs/
