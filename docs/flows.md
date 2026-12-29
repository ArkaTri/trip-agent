# Alur pengguna, edge case, wireframe low-fi

Versi 1.1 · 29 Des 2026 · Status: disetujui
Teks UI dalam Bahasa Indonesia. Wireframe = susunan isi, bukan desain visual.

---

## 1. Peta halaman
| Rute | Halaman | Akses |
|---|---|---|
| `/` | Landing + rencana contoh | Semua |
| `/contoh/[slug]` | Rencana contoh (baca-saja) | Semua |
| `/buat` | Form rencana | Semua (sesi tamu dibuat saat kirim) |
| `/rencana/[id]` | Progress → hasil → editor | Pemilik |
| `/rencana` | Rencana saya | Pemilik (tamu/member) |
| `/s/[token]` | Rencana bersama (baca-saja) | Pemegang link |
| `/privasi` | Kebijakan privasi & sumber data | Semua |
| `/admin/metrics` | Metrik harian | Admin |

## 2. Alur utama
**F1 — Coba contoh:** `/` → klik kartu contoh → `/contoh/[slug]` (tabel, peta, biaya, status) → tombol "Buat rencanamu sendiri" → `/buat`.

**F2 — Buat rencana (tamu):**
1. `/buat` → isi form (bagian: Siapa & kapan · Dari mana ke mana · Kendaraan & penginapan · Gaya liburan).
2. Validasi langsung per field (batas di `domain.md` §7).
3. Klik "Susun rencana" → bila belum ada sesi: Turnstile → sign-in anonim → `POST /api/v1/trips`.
4. Redirect ke `/rencana/[id]` → tampilan progress (langkah + persen).
5. Selesai → hasil tampil. Event: `form_start`, `form_submit`, `plan_ready`/`plan_failed`.

**F3 — Membaca hasil:** tab per hari · tabel slot (jam, jenis, tempat, jeda, biaya/orang, status) · peta pin bernomor sesuai urutan · panel biaya (total, per orang, asumsi) · daftar peringatan · atribusi.
Status slot: ✅ lolos · ❌ gagal + alasan · ❔ belum diketahui + "Cek di Google Maps".
Jeda dihitung di browser dari jam slot dan sudah mencakup waktu tempuh + 15 menit. Slot dengan jam buka kurasi menampilkan "Buka 08.00–16.00, dicek 29 Des 2026" + tautan sumber.

**F4 — Edit tabel:** klik sel jam → ubah → "Simpan" → `PUT .../itinerary` → status dihitung ulang. Aksi per baris: ubah jam, hapus, tambah slot di bawah, ganti tempat (F5). Satu tombol "Simpan perubahan" per sesi edit (bukan simpan tiap ketik).

**F5 — Ganti tempat:** klik "Ganti" → panel samping: kategori + kata kunci → `places/search` → pilih → `places/resolve` → slot diganti → simpan.

**F6 — Ubah asumsi biaya:** panel biaya → ubah harga BBM, konsumsi, tol, parkir, makan, penginapan → simpan → total dihitung ulang (lewat A5). Event `cost_edit`.

**F7 — Bagikan:** tombol "Bagikan" → link muncul + tombol salin + "Cabut link". Event `share_create`.

**F8 — Buka link bersama:** `/s/[token]` → baca-saja (tanpa tombol edit) + tombol "Buat rencanamu sendiri". Event `share_view` (dicatat di fungsi SQL).

**F9 — Rating:** di bawah hasil: bintang 1–5 + komentar opsional. Muncul setelah pengguna membuka hasil ≥30 detik atau setelah edit pertama.

**F10 — Login (prioritas terakhir):** banner di hasil: "Rencana tamu bisa hilang kalau cookie dihapus. Simpan ke akun Google." → link identitas Google → rencana tetap ada di `/rencana`. Event `login_link`.

**F11 — Admin:** `/admin/metrics` → grafik harian: rencana dibuat, pengguna unik, % diedit, link dibuat/dibuka, rating, error rate, p50/p95 latensi, perkiraan biaya kumulatif.

## 3. Edge case
| # | Situasi | Perilaku |
|---|---|---|
| E1 | Tujuan tidak ditemukan | Job `failed` `DESTINATION_NOT_FOUND`: "Tujuan tidak ditemukan. Coba tulis nama kota/kabupaten." Form terisi ulang |
| E2 | Tujuan di luar Pulau Jawa | `UNSUPPORTED_REGION`: "Saat ini baru mendukung tujuan di Pulau Jawa." |
| E3 | Kandidat < 6 | Radius diperlebar ke 50 km sekali; tetap kurang → rencana dengan kegiatan lebih sedikit + peringatan; < 2 → `NOT_ENOUGH_CANDIDATES` |
| E4 | Output LLM tidak sesuai skema | Ulang 1x; gagal → `LLM_INVALID_OUTPUT` |
| E5 | LLM memilih ID di luar kandidat | Slot dibuang, masuk perbaikan |
| E6 | Bedrock throttling/timeout | Retry backoff 2x; gagal → `PROVIDER_UNAVAILABLE` |
| E7 | Amazon Location error | Retry 2x; rute gagal → waktu tempuh perkiraan + status ❔ |
| E8 | Tempat tidak punya jam buka kurasi, atau tanggal cek > 180 hari | ❔ + "Cek di Google Maps"; tidak menebak jam |
| E9 | Tempat tutup di hari itu | ❌ → perbaikan otomatis; masih gagal → tetap ❌ dengan alasan "Tutup hari Senin" |
| E10 | Jadwal melebihi jam aktif | Kegiatan prioritas terendah dibuang + peringatan |
| E11 | Menyetir > 8 jam sehari | Peringatan + saran tambah hari |
| E12 | Kuota tamu habis | 429: "Kuota 3 rencana hari ini habis. Coba lagi besok atau buka rencana contoh." (+ "Login untuk kuota lebih banyak" bila login aktif) |
| E13 | Batas global / kill switch | Banner di `/buat`: "Kuota harian aplikasi sudah habis. Rencana contoh tetap bisa dibuka." Tombol kirim nonaktif |
| E14 | Job > 90 dtk di layar | "Masih diproses. Kamu bisa menutup halaman ini; rencana muncul di Rencana saya." |
| E15 | Edit di dua tab (versi bentrok) | 409: "Rencana sudah diubah di tempat lain. Muat ulang untuk melihat versi terbaru." |
| E16 | Edit membuat jam bertabrakan | Tetap tersimpan; slot ❌ `NO_OVERLAP` dengan alasan |
| E17 | Link bersama dicabut | 404: "Link ini sudah tidak aktif." |
| E18 | Cookie tamu hilang | Rencana tidak bisa dibuka lagi kecuali lewat link bersama. Diinformasikan di banner F10 |
| E19 | Tanggal libur nasional | Peringatan `HOLIDAY_HOURS` |
| E20 | Staycation tanpa penginapan | Ditolak di form: "Isi area penginapan untuk mode staycation." |
| E21 | Motor + tol | Tol tidak dihitung; field tol disembunyikan |
| E22 | Orang melebihi kapasitas kendaraan | Ditolak di form: "6 orang butuh minimal 3 motor atau 1 mobil." |
| E23 | Catatan berisi instruksi aneh | Diperlakukan sebagai data; tidak bisa menambah tempat di luar kandidat; output tetap divalidasi |
| E24 | Membuka `/rencana/[id]` milik orang lain | 404 (RLS) |
| E25 | Penyedia mengembalikan tempat tanpa kategori | Kategori `other`, durasi default 60 mnt |
| E26 | Hari 1 habis untuk perjalanan | Hari 1 hanya perjalanan + makan + check-in; bukan error |

## 4. Wireframe low-fi

### 4.1 Landing `/`
```text
+------------------------------------------------------------+
| Trip Agent                                   [Rencana saya] |
|                                                            |
|  Rencana liburan grup dengan waktu tempuh dan patungan     |
|  yang dihitung otomatis.                                   |
|  [ Susun rencana ]                                         |
|                                                            |
|  Coba contoh:                                              |
|  [Jombang→Batu 3H] [Surabaya→Bromo 2H] [Jakarta→Lembang 3H]|
|                                                            |
|  Cara kerja: 1 Isi form  2 Agen menyusun  3 Cek & edit     |
|  Footer: Privasi · Sumber data & atribusi · GitHub         |
+------------------------------------------------------------+
```

### 4.2 Form `/buat`
```text
+------------------------------------------------------------+
| 1. Siapa & kapan                                           |
|   Jumlah orang [ 6 ]  Tanggal mulai [05/02/2027]           |
|   Lama [3 hari v]     Berangkat jam [06:00]                |
| 2. Dari mana ke mana                                       |
|   Asal [Jombang]   Tujuan [Batu, Malang]                   |
|   Mampir (opsional, maks 2) [+ tambah]                     |
| 3. Kendaraan & penginapan                                  |
|   (o) Mobil ( ) Motor   Jumlah [1]  BBM [Pertalite v]      |
|   Area penginapan [Batu]  Biaya/malam [Rp 1.500.000]       |
|   Tol per kendaraan PP (opsional) [      ]                 |
| 4. Gaya liburan                                            |
|   (o) Vacation ( ) Staycation   Budget [Hemat v]           |
|   [x] Halal  [ ] Ramah anak   Catatan (≤200) [        ]    |
|                                                            |
|   [ Susun rencana ]   sisa kuota hari ini: 3               |
+------------------------------------------------------------+
```

### 4.3 Progress
```text
+------------------------------------------------------------+
| Menyusun rencana Jombang → Batu (3 hari)                   |
| [##########--------------] 50%                             |
| ✓ Mencari lokasi  ✓ Mencari tempat  • Memilih & mengurutkan|
|   Menyimpan tempat  Menghitung waktu tempuh  Mengecek      |
|   jadwal  Menghitung biaya                                 |
+------------------------------------------------------------+
```

### 4.4 Hasil + editor `/rencana/[id]` (desktop)
```text
+------------------------------------------------------------+
| Jombang → Batu · 6 orang · 5–7 Feb 2027   [Bagikan] [Edit] |
| Siap pakai: 12 ✅  0 ❌  3 ❔   Per orang: Rp709.000        |
| [Hari 1] [Hari 2] [Hari 3]                                 |
+-----------------------------------+------------------------+
| Jam         Kegiatan     Jeda   St|        PETA            |
| 06:00-08:20 Perjalanan   -      ✅|   (1)                  |
| 08:35-10:35 Tempat A     15m    ✅|        (2)             |
| 11:30-12:30 Makan siang  55m    ❔|  (3)                   |
|   └ Jam buka belum diketahui [Cek di Google Maps]          |
| ...                    [Ganti][Hapus][+]                   |
+-----------------------------------+------------------------+
| Biaya: BBM 200rb · Tol 0 · Parkir 60rb · Tiket 900rb ·     |
| Makan 1,8jt · Penginapan 3jt  = Rp4.250.000 [Ubah asumsi]  |
| Peringatan: 5 Feb libur nasional — jam buka bisa berbeda   |
| Atribusi data & peta                                       |
| Seberapa berguna rencana ini? ☆☆☆☆☆ [komentar] [Kirim]     |
+------------------------------------------------------------+
```
Mobile: tab `Jadwal | Peta | Biaya`; tabel menjadi kartu per slot.

### 4.5 Panel ganti tempat
```text
+--------------------------------+
| Ganti "Tempat A"               |
| Kategori [Alam v] Cari [     ] |
| ( ) Tempat B   2,4 km          |
| ( ) Tempat C   5,1 km          |
| [Batal]            [Pakai ini] |
+--------------------------------+
```

### 4.6 Link bersama `/s/[token]`
Sama dengan 4.4 tanpa tombol Edit/Ganti/Hapus/Bagikan/rating. Header: "Dibagikan lewat Trip Agent" + [Buat rencanamu sendiri].

### 4.7 Admin `/admin/metrics`
```text
+------------------------------------------------------------+
| Rentang [30 Des – 5 Jan]                                   |
| Kartu: Rencana 48 · Pengguna unik 21 · Rating 4,1 ·        |
|        Error 3% · p95 42 dtk · Biaya kumulatif US$6,10     |
| Grafik garis: rencana per hari | Grafik: funnel            |
| landing → form_start → form_submit → plan_ready → share    |
+------------------------------------------------------------+
```

## 5. Status UI wajib
Setiap halaman data punya: **loading** (skeleton), **kosong** ("Belum ada rencana. [Susun rencana]"), **error** (pesan dari `error.message` + tombol coba lagi), **sukses**.
