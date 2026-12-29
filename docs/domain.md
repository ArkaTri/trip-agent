# Aturan domain & glosarium

Versi 1.1 · 29 Des 2026 · Status: disetujui
Dokumen ini adalah sumber kebenaran untuk istilah, aturan waktu, aturan validasi, dan rumus biaya. Kode validator dan kalkulator biaya (`services/planner`) harus mengikuti dokumen ini. Kalau aturan berubah: ubah dokumen ini dulu, lalu kode dan tes.
Label: ASUMSI = nilai default yang bisa diedit pengguna atau diubah setelah data nyata terkumpul.

---

## 1. Glosarium
| Istilah | Arti |
|---|---|
| Rencana (trip) | Satu permintaan liburan beserta semua versi itinerary-nya |
| Itinerary | Jadwal per hari. Setiap simpan menghasilkan versi baru |
| Slot | Satu baris jadwal dengan jam mulai dan jam selesai |
| Jenis slot | `travel` (perjalanan), `activity` (kegiatan di tempat), `meal` (makan), `rest` (istirahat), `checkin`, `checkout`, `lodging_activity` (kegiatan di penginapan) |
| Tempat | Lokasi dari penyedia data, dirujuk dengan ID penyedia (`provider_place_id`) dan ID internal (`places.id`) |
| Kandidat | Tempat hasil pencarian yang boleh dipilih LLM. Hanya ada di memori selama job |
| Penyedia (provider) | Sumber data tempat/rute: `aws` (Amazon Location + GrabMaps), `fixture` (data fiktif untuk tes), `osm` (cadangan, belum dibangun) |
| Mode vacation | Fokus kegiatan di luar penginapan |
| Mode staycation | Fokus di penginapan; kegiatan luar maksimal 2 per hari |
| Mampir | Titik singgah di perjalanan berangkat, maksimal 2 |
| Level budget | `hemat`, `sedang`, `nyaman` — memengaruhi default biaya makan dan jenis tempat |
| Patungan | Total biaya dibagi rata per orang |
| Validasi | Pemeriksaan deterministik (kode, bukan LLM) per slot |
| Jam buka kurasi | Jam buka yang dikumpulkan manual dari sumber resmi pengelola, lengkap dengan URL dan tanggal cek |
| Jeda | Selisih selesai slot sebelumnya dan mulai slot ini; mencakup waktu tempuh dan buffer |
| Status slot | `pass` (lolos), `fail` (gagal), `unknown` (belum diketahui — data tidak tersedia) |
| Peringatan | Hal yang perlu dicek pengguna tapi tidak membuat slot gagal |
| Perbaikan (repair) | 1x panggilan LLM untuk mengganti slot yang gagal |
| Rencana contoh | 3 rencana jadi yang disimpan di database (`trips.is_sample`), bisa dibuka tanpa sesi |
| Tamu | Pengguna dengan sesi anonim (tanpa login) |
| Member | Pengguna yang sudah menautkan akun Google |

## 2. Aturan waktu
| Kode | Aturan | Default | Bisa diubah pengguna |
|---|---|---|---|
| T1 | Zona waktu semua tujuan MVP | WIB (UTC+7) | Tidak |
| T2 | Jam aktif harian | vacation 08.00–21.00; staycation 09.00–20.00 | Ya (05.00–23.00) |
| T3 | Jam berangkat hari 1 | 06.00 | Ya |
| T4 | Jendela makan siang / makan malam | 11.30–13.30 / 18.00–20.00, durasi 60 mnt | Durasi ya |
| T5 | Sarapan | Dianggap di penginapan, tidak dijadwalkan | — |
| T6 | Buffer setiap perpindahan | waktu tempuh penyedia + 15 mnt; jam mulai hasil penjadwal dibulatkan ke atas ke kelipatan 5 mnt | Tidak |
| T7 | Istirahat menyetir | Setelah >180 mnt menyetir tanpa henti, sisipkan `rest` 20 mnt | Tidak |
| T8 | Durasi default kegiatan per kategori (ASUMSI) | alam/pantai/air terjun 120 · taman hiburan/kebun binatang 180 · museum/budaya/candi 90 · viewpoint/taman kota 45 · kuliner 60 · oleh-oleh/belanja 45 · tempat ibadah 30 (menit) | Ya |
| T9 | Staycation check-in / check-out | 14.00 / 12.00 | Ya |
| T10 | Hari terakhir | Slot `travel` pulang dijadwalkan; tiba setelah jam aktif berakhir → peringatan | — |
| T11 | Slot melewati 00.00 | Tidak diizinkan | — |
| T12 | Jumlah kegiatan luar per hari | vacation 3–4 (di luar makan); staycation 0–2 | Lewat edit |

## 3. Aturan validasi
Status slot: `fail` jika ada cek tingkat **error** yang gagal; selain itu `unknown` jika ada cek berstatus `unknown`; selain itu `pass`. Peringatan tidak mengubah status slot.
Status rencana: jumlah slot per status. Label "siap pakai" bila 0 slot `fail`.

| Kode | Cek | Tingkat | Bila data tidak ada |
|---|---|---|---|
| V1 `PLACE_REF` | Slot `activity`/`meal` merujuk tempat yang ada di tabel `places` (atau kandidat job) | error | — (wajib) |
| V2 `NO_OVERLAP` | Slot dalam satu hari tidak tumpang tindih | error | — |
| V3 `TRAVEL_TIME` | mulai slot ≥ selesai slot sebelumnya + waktu tempuh + 15 mnt | error | Rute gagal dihitung → status `unknown`, waktu tempuh diisi perkiraan (jarak garis lurus × 1,4 ÷ 40 km/jam) dan ditandai "perkiraan" |
| V4 `OPENING_HOURS` | [mulai, selesai] berada di dalam jam buka hari itu | error | Tidak ada jam buka kurasi untuk tempat dan hari itu, atau `checked_at` > 180 hari → `unknown` + tombol "Cek di Google Maps" |
| V5 `DAY_WINDOW` | Slot di dalam jam aktif harian | peringatan | — (contoh sah: sunrise Bromo) |
| V6 `HOLIDAY_HOURS` | Tanggal libur nasional/cuti bersama | peringatan | "Jam buka hari libur bisa berbeda" |
| V7 `DRIVING_LIMIT` | Total menyetir per hari ≤ 8 jam | peringatan | — |
| V8 `MEALS_PRESENT` | Hari penuh punya makan siang dan makan malam | peringatan | — |
| V9 `MIN_DURATION` | Durasi `activity`/`meal` ≥ 15 mnt | error | — |
| V10 `VARIETY` | Maksimal 2 kegiatan kategori sama per hari | peringatan | — |
| V11 `VEHICLE_CAPACITY` | orang ≤ kendaraan × kapasitas (mobil 7, motor 2) | error (ditolak di form) | — |

## 4. Aturan biaya
Semua nilai dalam Rupiah bulat. Setiap komponen menyimpan rumus dan asumsi yang dipakai agar bisa diaudit dan diedit. Pengecualian: total kilometer pada C1 tidak disimpan maupun ditulis di rumus (D7).

| Kode | Komponen | Rumus | Default (ASUMSI kecuali disebut) |
|---|---|---|---|
| C1 | BBM | (total jarak rute km ÷ konsumsi km/L) × harga per liter × jumlah kendaraan | Konsumsi mobil 12 km/L, motor 40 km/L. Harga dari `data/fuel_prices.json`: Pertalite Rp10.000, Pertamax Rp15.950 (FAKTA, Des 2026) |
| C2 | Tol | input pengguna per kendaraan (pulang-pergi) **atau** preset `data/toll_presets.json` × jumlah mobil | Motor tidak dihitung tol |
| C3 | Parkir | tarif × jumlah kendaraan × jumlah slot `activity`/`meal` di luar penginapan | Mobil Rp10.000, motor Rp3.000 |
| C4 | Tiket | perkiraan per orang per tempat × jumlah orang | Dari LLM, ditandai "perkiraan" |
| C5 | Makan | tarif per orang per makan × orang × jumlah slot `meal` | hemat Rp25.000 · sedang Rp50.000 · nyaman Rp100.000 |
| C6 | Penginapan | biaya per malam (input) × (jumlah hari − 1) | Kosong = 0 + peringatan |
| C7 | Lain-lain | input bebas | 0 |
| C8 | Total & patungan | total = C1+…+C7; per orang = total ÷ orang, **dibulatkan ke atas ke Rp1.000**; selisih pembulatan ditampilkan | — |

## 5. Aturan rekomendasi
| Kode | Aturan |
|---|---|
| R1 | LLM hanya boleh memilih tempat dari daftar kandidat (berdasarkan ID). ID di luar daftar dibuang dan masuk perbaikan |
| R2 | Kandidat dicari per kategori sesuai mode dan preferensi, radius 30 km dari penginapan/tujuan; maksimal 60 kandidat. Kalau <6 kandidat: perlebar ke 50 km sekali, lalu tampilkan peringatan |
| R3 | Urutan kegiatan dalam sehari mengikuti kedekatan (tetangga terdekat dari titik awal hari), lalu disesuaikan dengan jendela makan |
| R4 | Preferensi halal: LLM diminta menghindari tempat makan yang jelas tidak halal. Aplikasi **tidak menjamin** status halal → peringatan "cek label halal" pada slot makan |
| R5 | Ramah anak: hindari kategori bar/hiburan malam |
| R6 | Titik mampir dijadwalkan di hari 1, di antara asal dan tujuan |
| R7 | Staycation: kegiatan di penginapan dibuat LLM tanpa tempat (`lodging_activity`), biaya default 0 |
| R8 | Kalau jadwal hari melewati jam aktif, kegiatan dengan prioritas terendah dibuang sebelum validasi, dan peringatan ditampilkan |

## 6. Aturan data & privasi
| Kode | Aturan |
|---|---|
| D1 | Data tempat dari penyedia hanya disimpan bila diambil lewat `SearchText` dengan `IntendedUse=Storage` (FAKTA: hasil Places boleh disimpan tanpa batas waktu hanya dengan pengaturan ini; ADR-014) |
| D2 | Hasil pencarian kandidat (`SingleUse`) hanya di memori job: tidak masuk DB dan tidak ditulis ke log |
| D3 | Atribusi penyedia data/peta tampil di peta dan halaman bagikan berupa atribusi bawaan peta ditambah tautan ke halaman sumber data Amazon Location (FAKTA: tautan itu wajib terlihat wajar oleh pengguna) |
| D4 | Form tidak meminta nama, nomor HP, atau alamat rumah. Titik berangkat = nama kota/kecamatan |
| D5 | Kalender libur di `data/holidays_2027.json`, diisi dari SKB libur nasional dan cuti bersama resmi |
| D6 | Rencana tamu yang tidak dibuka 90 hari dihapus otomatis oleh job harian |
| D7 | Menit, jarak, dan geometri rute dari penyedia tidak masuk DB, log, atau respons API. Yang disimpan: jam slot, status, dan nominal biaya (ADR-015) |
| D8 | Jam buka kurasi disimpan di `data/opening_hours.json`. Setiap entri wajib punya `source_url` resmi pengelola dan `checked_at` (ADR-013) |

## 7. Batas input
| Field | Batas |
|---|---|
| Jumlah orang | 1–20 |
| Jumlah hari | 1–4 |
| Jumlah kendaraan | 1–4 |
| Titik mampir | 0–2 |
| Catatan | ≤200 karakter, diperlakukan sebagai data, bukan instruksi |
| Tanggal mulai | hari ini s.d. 180 hari ke depan |
| Tujuan | Pulau Jawa (WIB); di luar itu ditolak dengan pesan |

## Sumber
- Bucket harga dan penyimpanan hasil Places: https://docs.aws.amazon.com/location/latest/developerguide/places-pricing.html
- Kewajiban atribusi: https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html
- Harga BBM Des 2026: https://www.viva.co.id/bisnis/1947615-cek-harga-bbm-pertamina-terbaru-1-desember-2026-pertamax-hingga-pertalite-masih-segini
