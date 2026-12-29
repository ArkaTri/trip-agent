# Hasil spike awal

Angka S1, S2, S3, S5, S8, dan S9 berasal dari skrip di `services/planner/spikes/`; S4, S6, dan S7 dari
dokumentasi resmi dan perhitungan. Hanya angka ringkasan; tidak ada respons mentah, nama tempat,
alamat, koordinat hasil, atau PlaceId dari penyedia.

<!-- SUMMARY:start -->
## Ringkasan (28–29 Des 2026)

| Gerbang | Syarat | Hasil | Keputusan |
|---|---|---|---|
| GA | ≥20 kandidat relevan per wilayah | `SearchNearby` + 10 kategori wisata: 5/5 wilayah (78–98 tempat ≤30 km). `SearchText` per kategori: 4/5 | Lolos. Kandidat dicari dengan `SearchNearby` + filter kategori (ADR-014) |
| GB | Jam buka ada untuk ≥30% tempat | 0% dari 100 `GetPlace` dan 1.976 hasil `SearchText` | Tidak lolos. Jam buka dari kurasi manual; sisanya "belum diketahui" (ADR-013) |
| GC | Ada model yang memenuhi ADR-012 | Tiga kandidat lolos tool use di `us-east-1`; di `ap-southeast-1` tidak ada | Lolos. Bedrock dipanggil di `us-east-1`; model final dipilih lewat golden set dan harga |
| GD | Biaya ≤ US$0,15 per rencana | US$0,059–0,138 | Lolos (S7) |
| GE | `PlaceId` sama ditemukan ulang untuk ≥80% tempat | 27/50 (54%) | Tidak lolos. Jalur cadangan ADR-014 berlaku: kandidat langsung dari `SearchText` + `Storage` |
| GF | `SearchText` saja memberi ≥20 tempat wisata dan ≥6 kuliner per wilayah | Lihat S9 | Wilayah yang tidak lolos di 30 km dicari di 50 km; tetap tidak lolos → tidak didukung |

### Temuan yang mengubah rancangan
1. **Jam buka tidak tersedia di region GrabMaps.** Referensi API menyatakan hal yang sama: `AdditionalFeatures` hanya menerima `TimeZone`. Parameter di skrip sudah benar.
2. **`IntendedUse=Storage` hanya diterima `SearchText`**, bukan `GetPlace` (diuji) atau `SearchNearby` (menurut dokumentasi). Nama nilai di API adalah `Storage`; `Stored` adalah nama bucket harganya.
3. **`Geocode` ditolak.** Geocode memakai `SearchText`.
4. **Hasil rute Grab tidak punya izin penyimpanan** di Service Terms (S6), sehingga menit dan km tidak disimpan (ADR-015).
5. **Nova 2 Lite tidak tersedia on-demand** di kedua region; yang tersisa `amazon.nova-lite-v1:0`.
6. **Hasil `SearchNearby` dan `SearchText` tidak saling menggantikan.** Hampir setengah kandidat `SearchNearby` tidak muncul lagi di `SearchText`, walaupun dicari dengan nama yang sama di posisi yang sama (S8). Kandidat yang akan disimpan harus dicari dengan operasi yang mengizinkan penyimpanan sejak awal.

### Catatan metode
- Di run pertama S1 + S2, kolom "filter kategori wisata" `SearchNearby` dan kolom `alam` ikut menghitung `parking_garage-parking_house` (cocok dengan fragmen "park"). Angka GA memakai run lanjutan dengan daftar kategori eksplisit.
- Kualitas isi kandidat belum dinilai manual.
- Kolom selisih di S3 belum terisi. Malang → Cemoro Lawang diperiksa lebih dulu karena rute mobilnya memutar, dan rute motornya lebih pendek tetapi lebih lama.
<!-- SUMMARY:end -->

<!-- S1S2:start -->
## S1 + S2 — Data tempat dan jam buka (GrabMaps, ap-southeast-1)

### Uji dukungan operasi/parameter
| Uji | Hasil |
|---|---|
| Geocode | ditolak (ValidationException) |
| SearchNearby (tanpa filter) | diterima |
| SearchNearby + IncludeCategories | diterima |
| GetPlace AdditionalFeatures=[Contact] | ditolak (ValidationException) |
| GetPlace IntendedUse=Storage | ditolak (ValidationException) |
| SearchText IntendedUse=Storage | diterima |

### S1 — Kandidat dari SearchText
Relevan = PlaceId unik, ≤30 km dari pusat, punya ≥1 kategori. Cocok = ID kategori cocok dengan kategori query (heuristik fragmen).

| Wilayah | alam | pantai | hiburan | museum | budaya | viewpoint | kuliner | oleh_oleh | unik relevan | unik cocok | GA ≥20 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Batu | 5/13/50 | 0/0/50 | 0/0/50 | 50/50/50 | 2/9/50 | 3/8/50 | 4/6/50 | 6/17/50 | 103 | 70 | ya |
| Bromo | 0/15/50 | 0/0/50 | 0/0/50 | 13/13/50 | 1/2/50 | 0/0/50 | 0/1/50 | 1/1/50 | 32 | 15 | tidak |
| Lembang | 0/5/50 | 0/2/50 | 0/49/50 | 50/50/50 | 2/9/50 | 2/12/50 | 11/11/50 | 13/16/50 | 154 | 78 | ya |
| Yogyakarta | 2/12/50 | 0/16/50 | 1/3/50 | 50/50/50 | 7/32/50 | 0/0/50 | 15/16/50 | 12/13/50 | 142 | 87 | ya |
| Banyuwangi | 1/28/50 | 0/42/50 | 0/16/50 | 20/20/26 | 3/31/50 | 1/16/50 | 19/20/50 | 9/19/50 | 191 | 53 | ya |

Sel = cocok/relevan/total hasil.

### S1 — SearchNearby (radius 30 km)
| Wilayah | tanpa filter: total / ≤30 km | filter kategori wisata: total / ≤30 km |
|---|---|---|
| Batu | 100 / 91 | 88 / 88 |
| Bromo | 100 / 91 | 95 / 95 |
| Lembang | 100 / 97 | 78 / 78 |
| Yogyakarta | 100 / 90 | 97 / 97 |
| Banyuwangi | 100 / 100 | 85 / 85 |

### Geocode
| Wilayah | jarak hasil ke titik pusat (km) |
|---|---|
| Batu | — |
| Bromo | — |
| Lembang | — |
| Yogyakarta | — |
| Banyuwangi | — |

### Field di hasil pencarian (SearchText, semua wilayah)
- Total item: 1976
- Dengan OpeningHours: 0%
- Dengan Contacts: 0%
- Dengan Categories: 95%

### ID kategori paling sering (taksonomi penyedia, jumlah kemunculan)
`residential_area-building` 525, `tourist_attraction` 189, `restaurant` 183, `history_museum` 137, `zoo` 91, `gift,_antique_and_art` 90, `historical_monument` 55, `general_merchandise` 53, `wild_animal_park` 45, `art_museum` 45, `food_market-stall` 38, `local_transit` 37, `landmark-attraction` 27, `science_museum` 24, `museum` 22, `casual_dining` 20, `theatre,_music_and_culture` 15, `parking_garage-parking_house` 14, `education_facility` 13, `grocery` 13, `food-beverage_specialty_store` 13, `travel_agent-ticketing` 11, `recreation_center` 10, `nightlife-entertainment` 8, `park-recreation_area` 8

### S2 — GetPlace tanpa AdditionalFeatures (20 tempat/wilayah)
| Wilayah | n | OpeningHours | Contacts | Categories | FoodTypes | TimeZone |
|---|---|---|---|---|---|---|
| Batu | 20 | 0% | 0% | 100% | 0% | 0% |
| Bromo | 20 | 0% | 0% | 100% | 0% | 0% |
| Lembang | 20 | 0% | 0% | 100% | 0% | 0% |
| Yogyakarta | 20 | 0% | 0% | 100% | 0% | 0% |
| Banyuwangi | 20 | 0% | 0% | 100% | 0% | 0% |
| **Total** | 100 | 0% | 0% | 100% | 0% | 0% |

- Field rating ada di respons GetPlace: tidak
- Field top-level terisi (jumlah tempat): `PricingBucket` 100, `PlaceId` 100, `PlaceType` 100, `Title` 100, `Address` 100, `Position` 100, `MapView` 100, `Categories` 100

### Gerbang sementara
- GA (≥20 kandidat cocok per wilayah): 4/5 wilayah lolos
- GB (jam buka ≥30% tempat): tidak lolos (0%)

### Latensi dan error
| Operasi | n sukses | p50 ms | p95 ms |
|---|---|---|---|
| GetPlace | 100 | 76 | 142 |
| SearchNearby | 5 | 195 | 221 |
| SearchNearbyFiltered | 5 | 182 | 214 |
| SearchText | 40 | 329 | 499 |
| SearchText+Storage | 1 | 285 | 285 |

- Geocode: ValidationException ×1
- GetPlace+Contact: ValidationException ×1
- GetPlace+Storage: ValidationException ×1

Panggilan run ini: 154
<!-- S1S2:end -->

<!-- S1S2B:start -->
## S1 + S2 — Run lanjutan

- Geocode tanpa Filter: ditolak (ValidationException)
- PricingBucket SearchText: `Core`
- PricingBucket GetPlace: `Core`

### SearchNearby dengan kategori wisata eksplisit (radius 30 km, MaxResults 100)
Kategori: `tourist_attraction`, `landmark-attraction`, `historical_monument`, `history_museum`, `museum`, `art_museum`, `science_museum`, `zoo`, `wild_animal_park`, `park-recreation_area`

| Wilayah | total | ≤30 km | per kategori (≤30 km) | GA ≥20 |
|---|---|---|---|---|
| Batu | 91 | 91 | tourist_attraction 50, landmark-attraction 22, historical_monument 8, park-recreation_area 5, wild_animal_park 3, zoo 1, museum 1, history_museum 1 | ya |
| Bromo | 95 | 95 | tourist_attraction 60, landmark-attraction 13, wild_animal_park 8, historical_monument 7, park-recreation_area 6, museum 1 | ya |
| Lembang | 78 | 78 | tourist_attraction 39, landmark-attraction 14, wild_animal_park 9, historical_monument 7, park-recreation_area 6, museum 1, history_museum 1, zoo 1 | ya |
| Yogyakarta | 98 | 98 | tourist_attraction 46, historical_monument 27, landmark-attraction 17, history_museum 5, park-recreation_area 2, wild_animal_park 1 | ya |
| Banyuwangi | 86 | 86 | tourist_attraction 37, landmark-attraction 24, historical_monument 12, wild_animal_park 6, park-recreation_area 4, history_museum 2, art_museum 1 | ya |

GA versi SearchNearby: 5/5 wilayah lolos.

| Operasi | n sukses | p50 ms | p95 ms |
|---|---|---|---|
| GetPlace | 1 | 94 | 94 |
| SearchNearbyFiltered | 5 | 214 | 340 |
| SearchText | 1 | 100 | 100 |

- Geocode: ValidationException ×1

Panggilan run ini: 8
<!-- S1S2B:end -->

<!-- S3:start -->
## S3 — Waktu tempuh (CalculateRoutes, ap-southeast-1)

Titik awal/akhir = landmark publik dengan koordinat manual. Memutar = jarak rute mobil lebih dari 3x garis lurus. Menit dan km tidak dicatat (ADR-015). Kolom selisih diisi manual dalam persen terhadap Google Maps.

| Leg | Rute mobil | Rute motor | Memutar | Selisih mobil | Selisih motor |
|---|---|---|---|---|---|
| Alun-alun Batu → Jatim Park 2 | ada | ada | tidak |  |  |
| Malang Kota Baru → Cemoro Lawang (Bromo) | ada | ada | ya |  |  |
| Gedung Sate → Lembang | ada | ada | tidak |  |  |
| Tugu Yogyakarta → Candi Prambanan | ada | ada | tidak |  |  |
| Banyuwangi → Paltuding (Ijen) | ada | ada | tidak |  |  |

### Latensi dan error
| Operasi | n sukses | p50 ms | p95 ms |
|---|---|---|---|
| CalculateRoutes Car | 5 | 104 | 413 |
| CalculateRoutes Scooter | 5 | 112 | 210 |

Tidak ada error API.

Panggilan run ini: 10
<!-- S3:end -->

<!-- S5:start -->
## S5 — Model Bedrock (ADR-012)

### Model on-demand (serverless, output teks)
| Region | Jumlah model | Per penyedia |
|---|---|---|
| ap-southeast-1 | 1 | Anthropic 1 |
| us-east-1 | 47 | Amazon 5, Cohere 1, DeepSeek 1, Google 3, Meta 2, MiniMax 3, Mistral AI 12, Moonshot AI 2, NVIDIA 4, OpenAI 4, Qwen 5, TwelveLabs 1, Writer 1, Z.AI 3 |

### Kandidat ADR-012 (kriteria 1: on-demand tanpa inference profile)
| Kandidat | ap-southeast-1 | us-east-1 |
|---|---|---|
| Amazon Nova 2 Lite / Nova Lite | tidak ada | `amazon.nova-lite-v1:0` |
| Ministral 14B | tidak ada | `mistral.ministral-3-14b-instruct` |
| Qwen3 Next 80B A3B | tidak ada | `qwen.qwen3-next-80b-a3b` |

### Uji Converse + tool use (1 kasus fiktif, toolChoice dipaksa)
| Model | Region | toolChoice | Tool use | Output valid | Latensi ms | Token in | Token out | stopReason | Error |
|---|---|---|---|---|---|---|---|---|---|
| `amazon.nova-lite-v1:0` | us-east-1 | tool | ya | ya | 892 | 833 | 121 | tool_use | — |
| `mistral.ministral-3-14b-instruct` | us-east-1 | tool | ya | ya | 1163 | 479 | 126 | tool_use | — |
| `qwen.qwen3-next-80b-a3b` | us-east-1 | tool | ya | ya | 1072 | 568 | 92 | tool_use | — |

### Gerbang sementara
- GC (ada model memenuhi ADR-012 kriteria 1–2): lolos (3/3 model diuji lolos tool use + output valid)

Tidak ada error API.

Panggilan run ini: 5
<!-- S5:end -->

<!-- S8:start -->
## S8 — Kandidat kuliner dan pencarian ulang tempat terpilih

Sampel merata dari hasil `SearchNearby` (≤30 km), lalu `SearchText` + `IntendedUse=Storage` dengan nama tempat di lingkaran 1000 m.

| Wilayah | kandidat wisata | kandidat kuliner | PlaceId sama | nama sama ≤100 m, PlaceId beda | hanya tempat lain | 0 hasil | error API |
|---|---|---|---|---|---|---|---|
| Batu | 91 | 99 | 3 | 0 | 5 | 2 | 0 |
| Bromo | 95 | 99 | 6 | 0 | 3 | 1 | 0 |
| Lembang | 78 | 98 | 6 | 0 | 4 | 0 | 0 |
| Yogyakarta | 98 | 99 | 6 | 0 | 4 | 0 | 0 |
| Banyuwangi | 86 | 100 | 6 | 0 | 4 | 0 | 0 |

- PlaceId sama, wisata: 18/35 (51%)
- PlaceId sama, kuliner: 9/15 (60%)
- GE (PlaceId sama ≥80%): tidak lolos — 27/50 (54%)
- PricingBucket `SearchText` + `Storage`: `Stored` 50

| Operasi | n sukses | p50 ms | p95 ms |
|---|---|---|---|
| SearchNearby | 10 | 245 | 554 |
| SearchText+Storage | 50 | 297 | 452 |

Tidak ada error API.

Panggilan run ini: 60
<!-- S8:end -->

<!-- S9:start -->
## S9 — Kandidat dari SearchText dengan filter lingkaran

Syarat GF per wilayah: ≥20 tempat wisata unik dan ≥6 tempat kuliner unik. Wilayah yang belum memenuhi dicari sekali lagi di radius 50 km.

| Wilayah | radius km | hasil di radius | wisata unik | kuliner unik | query gagal | GF |
|---|---|---|---|---|---|---|
| Batu | 30 | 400 | 113 | 31 | 0 | ya |
| Bromo | 30 | 363 | 59 | 30 | 0 | ya |
| Lembang | 30 | 400 | 111 | 38 | 0 | ya |
| Yogyakarta | 30 | 400 | 129 | 43 | 0 | ya |
| Banyuwangi | 30 | 370 | 64 | 34 | 0 | ya |

- GF (5 wilayah): lolos di 30 km 5

| Operasi | n sukses | p50 ms | p95 ms |
|---|---|---|---|
| SearchText 30 km | 40 | 320 | 464 |

Tidak ada error API.

Panggilan run ini: 40
<!-- S9:end -->

## S4 — Harga Amazon Location (ap-southeast-1)
| Bucket | US$ per 1.000 permintaan |
|---|---|
| Places Core | 0,50 |
| Places Advanced | 1,50 |
| Places Stored | 4,00 |
| Suggest Label | 0,20 |
| Routes Core (mobil) | 0,50 |
| Routes Advanced (motor) | 1,50 |
| Routes Premium | 4,00 |
| Tile peta | 0,04 |

Sumber: data harga halaman https://aws.amazon.com/location/pricing/ (publikasi 11 Sep 2026). Uji coba gratis 3 bulan mencakup 20.000 Places Core, 10.000 rute Core, dan 500.000 tile per bulan; status di akun belum dicek, jadi tidak dipakai di S7.

## S6 — Syarat tampilan & penyimpanan
| Data | Boleh disimpan? | Dasar |
|---|---|---|
| Hasil `SearchText` + `IntendedUse=Storage` | Ya | Panduan harga Places dan dokumentasi `SearchText` |
| Hasil `SearchNearby`, `GetPlace` di region GrabMaps | Tidak | Parameter `IntendedUse` tidak didukung |
| Waktu tempuh, jarak, geometri rute | Tidak | Service Terms 82.4(a); pengecualian 30 hari hanya menyebut HERE dan Esri |

- Atribusi: tautan ke https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html yang terlihat wajar oleh pengguna, dan atribusi bawaan peta tidak dihapus.
- Service Terms 82.4(d) melarang Location Data digabung sampai terkena lisensi database terbuka.
- Bagian ini adalah pembacaan atas syarat layanan, bukan nasihat hukum. Sumber: https://aws.amazon.com/service-terms/ Section 82.

## S7 — Biaya per rencana (3 hari, tanpa cache, tanpa uji coba gratis)
| Skenario | Geocode | Cari | Simpan tempat | Leg | Model | Mobil | Motor |
|---|---|---|---|---|---|---|---|
| Ringan | 3 | 8 | 8 | 12 | Ministral 14B | US$0,059 | US$0,071 |
| Berat + perbaikan | 5 | 12 | 17 | 24 | Qwen3 Next 80B | US$0,114 | US$0,138 |
| Ringan, jalur cadangan ADR-014 | 3 | 8 | 0 | 12 | Ministral 14B | US$0,055 | US$0,067 |
| Berat, jalur cadangan ADR-014 | 5 | 12 | 0 | 24 | Qwen3 Next 80B | US$0,088 | US$0,112 |

Rumus di `architecture.md` §10. Geocode dan simpan tempat memakai bucket Stored. Di jalur cadangan, pencarian juga memakai bucket Stored, tetapi tidak ada panggilan simpan terpisah. Token = ASUMSI 20 ribu input dan 4 ribu output. Harga LLM: https://aws.amazon.com/bedrock/pricing/ (Nova Lite belum dicatat).

<!-- LEDGER:start -->
## Pemakaian kuota spike (kumulatif)
| Layanan | Panggilan | Batas |
|---|---|---|
| location | 272 | 300 |
| bedrock | 5 | 10 |
<!-- LEDGER:end -->
