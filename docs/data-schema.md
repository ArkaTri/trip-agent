# Skema data

Versi 1.1 · 29 Des 2026 · Status: disetujui
Isi: kontrak JSON (input, itinerary, biaya), tabel SQL, fungsi SQL, aturan migrasi, dan data statis.

---

## 1. Prinsip
1. **Satu sumber kontrak.** Model Pydantic di `services/planner/src/planner/schemas/` → diekspor ke `schemas/*.schema.json` → tipe TypeScript di `apps/web` dan validasi request dengan Ajv. CI gagal kalau file hasil ekspor tidak sinkron (ADR-008).
2. **Itinerary = JSONB berversi.** Disimpan di `itinerary_versions`. Setiap simpan menambah baris baru; baris lama tidak diubah (ADR-011).
3. **Data penyedia yang disimpan hanya tempat dari `SearchText` + `IntendedUse=Storage`** (domain D1). Menit, jarak, dan geometri rute tidak disimpan (domain D7). Data penyedia tidak pernah masuk ke file repo.
4. **Semua tabel memakai RLS.** Detail kebijakan di `security-config.md`.
5. **Uang = integer Rupiah. Waktu slot = string `HH:MM` WIB. Timestamp = `timestamptz` UTC.**

## 2. Kontrak JSON (schema_version 1.0)

### 2.1 TripRequest
```json
{
  "schema_version": "1.0",
  "people": 6,
  "start_date": "2027-02-05",
  "days": 3,
  "departure_time": "06:00",
  "origin": { "text": "Jombang" },
  "destination": { "text": "Batu, Malang" },
  "stopovers": [],
  "lodging": { "area_text": "Batu", "cost_per_night_idr": 1500000 },
  "vehicle": { "type": "car", "count": 1, "fuel": "pertalite", "km_per_liter": 12 },
  "mode": "vacation",
  "budget_level": "hemat",
  "preferences": { "halal": true, "kid_friendly": false },
  "toll_idr_per_vehicle": null,
  "notes": ""
}
```
| Field | Tipe | Aturan |
|---|---|---|
| people | int | 1–20 |
| start_date | date | hari ini s.d. +180 hari |
| days | int | 1–4 |
| departure_time | `HH:MM` | default 06:00 |
| origin.text, destination.text | string | 2–80 karakter |
| stopovers | array | 0–2 item `{text}` |
| lodging | object \| null | wajib bila `mode = staycation` |
| vehicle.type | enum | `car`, `motorcycle` |
| vehicle.count | int | 1–4; `people ≤ count × kapasitas` (mobil 7, motor 2) |
| vehicle.fuel | enum | `pertalite`, `pertamax` |
| vehicle.km_per_liter | number \| null | null = default domain C1 |
| mode | enum | `vacation`, `staycation` |
| budget_level | enum | `hemat`, `sedang`, `nyaman` |
| toll_idr_per_vehicle | int \| null | ≥0; null = pakai preset bila ada |
| notes | string | ≤200 karakter |

### 2.2 Itinerary
```json
{
  "schema_version": "1.0",
  "days": [
    {
      "day_index": 1,
      "date": "2027-02-05",
      "start_time": "06:00",
      "end_time": "21:00",
      "base": { "label": "Batu", "lat": -7.87, "lng": 112.52 },
      "slots": [
        {
          "id": "d1s1",
          "kind": "travel",
          "start": "06:00",
          "end": "08:20",
          "title": "Perjalanan Jombang → Batu",
          "place": null,
          "travel": { "source": "provider" },
          "est_cost_per_person_idr": 0,
          "cost_is_estimate": false,
          "note": "",
          "validation": {
            "status": "pass",
            "checks": [
              { "code": "TRAVEL_TIME", "severity": "error", "status": "pass", "message": "" }
            ]
          },
          "links": { "google_maps": null, "opening_hours_source": null }
        }
      ]
    }
  ],
  "costs": { "...": "lihat 2.3" },
  "warnings": [ { "code": "HOLIDAY_HOURS", "day_index": 1, "message": "Jam buka hari libur bisa berbeda" } ],
  "attribution": [ "teks atribusi penyedia" ],
  "generated": { "provider": "aws", "model_id": "...", "prompt_version": "select_v1", "repaired": false }
}
```
**Place di dalam slot** (`place` bila `kind` = `activity`/`meal`):
`{ "place_id": "uuid", "provider": "aws", "provider_place_id": "...", "name": "...", "category": "nature", "lat": 0, "lng": 0 }`

**Kategori internal:** `nature`, `theme_park`, `culture`, `viewpoint`, `culinary`, `shopping`, `worship`, `lodging`, `other`.
**`travel.source`:** `provider` (dari API rute) atau `estimate` (perkiraan garis lurus, domain V3). Menit dan km tidak ada di kontrak ini (ADR-015); jeda antar slot dihitung dari `start` dan `end`.
**`validation.status`:** `pass` / `fail` / `unknown`. `checks[].severity`: `error` / `warning`.
**`links.google_maps`:** URL pencarian Google Maps (nama + koordinat), hanya link, tanpa API key.
**`links.opening_hours_source`:** `source_url` dari jam buka kurasi yang dipakai di cek V4; `null` bila tidak ada.

### 2.3 CostBreakdown
```json
{
  "assumptions": {
    "fuel_price_per_liter_idr": 10000,
    "km_per_liter": 12,
    "vehicles": 1,
    "parking_per_vehicle_idr": 10000,
    "meal_per_person_idr": 25000,
    "lodging_per_night_idr": 1500000
  },
  "items": [
    { "code": "fuel", "label": "BBM", "amount_idr": 200000, "is_estimate": true, "formula": "jarak rute ÷ 12 km/L × Rp10.000 × 1 kendaraan" }
  ],
  "total_idr": 4250000,
  "per_person_idr": 709000,
  "rounding_diff_idr": 4000
}
```
Kode item: `fuel`, `toll`, `parking`, `tickets`, `meals`, `lodging`, `other` (domain C1–C7).

### 2.4 Versi kontrak
- Tambah field opsional → minor (`1.1`), kode lama tetap bisa membaca.
- Hapus field / ubah arti → major (`2.0`) + fungsi migrasi data di Python + catatan ADR.

## 3. Tabel SQL (Postgres + PostGIS, Supabase)

```mermaid
erDiagram
  AUTH_USERS ||--o{ TRIPS : owns
  TRIPS ||--o{ ITINERARY_VERSIONS : has
  TRIPS ||--o{ GENERATION_JOBS : has
  GENERATION_JOBS ||--o{ LLM_CALLS : logs
  TRIPS ||--o| SHARE_LINKS : shares
  TRIPS ||--o{ FEEDBACK : receives
  AUTH_USERS ||--o{ EVENTS : emits
  PLACES }o--o{ ITINERARY_VERSIONS : "dirujuk di JSON"
```

### trips
| Kolom | Tipe | Catatan |
|---|---|---|
| id | uuid PK | `gen_random_uuid()` |
| owner_id | uuid NOT NULL | FK `auth.users`, on delete cascade |
| title | text NOT NULL | ≤120 karakter, dibuat otomatis ("Jombang → Batu, 3 hari") |
| request | jsonb NOT NULL | TripRequest |
| request_schema_version | text NOT NULL | |
| status | text NOT NULL | `queued`, `generating`, `ready`, `failed` |
| latest_version | int NOT NULL default 0 | |
| is_sample | boolean NOT NULL default false | rencana contoh, bisa dibaca semua orang |
| sample_slug | text UNIQUE | contoh: `jombang-batu-3h` |
| last_opened_at | timestamptz | untuk aturan hapus 90 hari (domain D6) |
| created_at, updated_at | timestamptz | |
Indeks: `(owner_id, created_at desc)`, `(is_sample) where is_sample`.

### itinerary_versions
| Kolom | Tipe | Catatan |
|---|---|---|
| id | uuid PK | |
| trip_id | uuid NOT NULL | FK `trips`, cascade |
| version | int NOT NULL | UNIQUE `(trip_id, version)` |
| schema_version | text NOT NULL | |
| source | text NOT NULL | `generated`, `repaired`, `edited` |
| data | jsonb NOT NULL | Itinerary |
| summary | jsonb NOT NULL | `{slots, pass, fail, unknown, warnings, total_idr, per_person_idr}` |
| created_by | uuid | null = sistem |
| created_at | timestamptz | |

### generation_jobs
| Kolom | Tipe | Catatan |
|---|---|---|
| id | uuid PK | |
| trip_id | uuid NOT NULL | FK `trips`, cascade |
| owner_id | uuid NOT NULL | FK `auth.users` |
| status | text NOT NULL | `queued`, `running`, `succeeded`, `failed` |
| step | text | nama langkah pipeline (lihat `api.md`) |
| progress | smallint | 0–100 |
| error_code, error_message | text | pesan aman untuk pengguna |
| ip_hash | text | sha256(ip + salt), untuk kuota per IP |
| model_id, prompt_version | text | |
| llm_input_tokens, llm_output_tokens | int default 0 | |
| provider_calls | jsonb default `{}` | jumlah panggilan per operasi dan bucket harga |
| est_cost_usd | numeric(10,5) default 0 | dari tabel harga di konfigurasi |
| repaired | boolean default false | |
| queued_at, started_at, finished_at | timestamptz | |
Indeks: `(owner_id, queued_at)`, `(status)`, `(ip_hash, queued_at)`.

### llm_calls
| Kolom | Tipe | Catatan |
|---|---|---|
| id | bigserial PK | |
| job_id | uuid NOT NULL | FK `generation_jobs`, cascade |
| step | text | `select`, `repair` |
| model_id, prompt_version | text | |
| input_tokens, output_tokens, latency_ms | int | |
| status | text | `ok`, `invalid_output`, `error` |
| created_at | timestamptz | |
Teks prompt dan respons **tidak** disimpan (berisi nama kandidat `SingleUse`, domain D2).

### places
| Kolom | Tipe | Catatan |
|---|---|---|
| id | uuid PK | |
| provider | text NOT NULL | `aws`, `fixture`, `osm` |
| provider_place_id | text NOT NULL | UNIQUE `(provider, provider_place_id)` |
| name | text NOT NULL | |
| category | text NOT NULL | kategori internal |
| provider_categories | text[] | |
| location | geography(Point, 4326) NOT NULL | |
| address | text | |
| fetched_at | timestamptz NOT NULL | |
| intended_use | text NOT NULL | `storage` (wajib untuk `aws`) |
| attribution | text NOT NULL | |
Indeks: GIST `(location)`, `(category)`.
Jam buka tidak ada di tabel ini; dipasangkan saat validasi dari `data/opening_hours.json` (§6).

### share_links
| Kolom | Tipe | Catatan |
|---|---|---|
| id | uuid PK | |
| trip_id | uuid NOT NULL UNIQUE | satu link aktif per rencana |
| token | text NOT NULL UNIQUE | 22 karakter base64url (128-bit acak) |
| created_by | uuid NOT NULL | |
| created_at, revoked_at, last_viewed_at | timestamptz | |
| view_count | int default 0 | |
Token disimpan apa adanya agar pemilik bisa menyalin ulang link; tabel hanya bisa dibaca pemilik (trade-off dicatat di `security-config.md`).

### feedback
| Kolom | Tipe | Catatan |
|---|---|---|
| id | uuid PK | |
| trip_id | uuid NOT NULL | FK `trips`, cascade |
| user_id | uuid NOT NULL | UNIQUE `(trip_id, user_id)` |
| rating | smallint NOT NULL | 1–5 |
| comment | text | ≤500 karakter |
| created_at, updated_at | timestamptz | |

### events
| Kolom | Tipe | Catatan |
|---|---|---|
| id | bigserial PK | |
| user_id | uuid | null untuk pengunjung tanpa sesi |
| trip_id | uuid | |
| name | text NOT NULL | daftar tertutup (CHECK): `landing_view`, `sample_open`, `form_start`, `form_submit`, `plan_ready`, `plan_failed`, `slot_edit`, `place_swap`, `cost_edit`, `share_create`, `share_view`, `feedback_submit`, `export_png`, `login_link` |
| props | jsonb default `{}` | tanpa data pribadi |
| created_at | timestamptz | |
Indeks: `(created_at)`, `(name, created_at)`.

### daily_metrics
| Kolom | Tipe |
|---|---|
| day | date PK |
| plans_requested, plans_ready, plans_failed, unique_creators, plans_edited, share_links_created, share_views, ratings_count | int |
| avg_rating | numeric(3,2) |
| p50_latency_ms, p95_latency_ms | int |
| slot_pass_rate, slot_unknown_rate | numeric(5,4) |
| est_cost_usd | numeric(10,4) |
| computed_at | timestamptz |

### app_settings
| Kolom | Tipe | Contoh |
|---|---|---|
| key | text PK | `generation_enabled`, `global_daily_cap`, `guest_daily_quota`, `member_daily_quota`, `ip_daily_quota` |
| value | jsonb | `true`, `60`, `3`, `10`, `5` |
| updated_at | timestamptz | |
Diubah dari dashboard Supabase tanpa deploy ulang (kill switch). Isinya bukan rahasia.

### app_admins
| Kolom | Tipe |
|---|---|
| user_id | uuid PK, FK `auth.users` |
Dipakai fungsi `is_admin()` untuk halaman metrik.

## 4. Fungsi SQL
| Fungsi | Jenis | Isi |
|---|---|---|
| `is_admin()` | `security definer`, stabil | true bila `auth.uid()` ada di `app_admins` |
| `get_shared_trip(p_token text)` | `security definer` | Mengembalikan judul, request ringkas, itinerary versi terakhir, atribusi bila link aktif; menaikkan `view_count`; mencatat event `share_view`. Token tidak ada/dicabut → kosong |
| `plans_today(p_owner uuid)` | `security definer` | Jumlah job milik pengguna sejak 00.00 WIB, untuk kuota |
| `plans_today_by_ip(p_ip_hash text)` | `security definer` | Jumlah job per IP hash sejak 00.00 WIB |
| `plans_today_global()` | `security definer` | Jumlah job semua pengguna sejak 00.00 WIB |
| `rollup_daily_metrics(p_day date)` | dipanggil job harian | Upsert satu baris `daily_metrics` |
| `purge_stale_guest_trips()` | dipanggil job harian | Hapus rencana milik tamu (bukan contoh) yang `last_opened_at` > 90 hari (domain D6) |

## 5. Migrasi
- Lokasi: `supabase/migrations/<timestamp>_<nama>.sql`. Migrasi lama tidak pernah diubah; perbaikan = migrasi baru.
- Setiap tabel baru: `enable row level security` + kebijakan + tes pgTAP di `supabase/tests/`.
- Ekstensi: `postgis` (plus `gen_random_uuid()` bawaan Postgres).
- Urutan migrasi awal: (1) ekstensi, (2) `trips`, `itinerary_versions`, `generation_jobs`, `llm_calls`, (3) `places`, (4) `share_links`, `feedback`, `events`, (5) `daily_metrics`, `app_settings`, `app_admins`, (6) fungsi, (7) kebijakan RLS.

## 6. Data statis di repo
| File | Isi | Diperbarui |
|---|---|---|
| `data/fuel_prices.json` | Harga BBM per jenis, tanggal berlaku, sumber | Bulanan |
| `data/toll_presets.json` | Tarif tol rute populer (golongan I) + sumber + tanggal | Saat tarif berubah |
| `data/holidays_2027.json` | Libur nasional + cuti bersama 2027 + sumber | Tahunan |
| `data/opening_hours.json` | Jam buka kurasi tempat populer + sumber + tanggal cek | Sebelum entri berumur 180 hari |
| `services/planner/tests/fixtures/` | Dunia fiktif untuk tes: tempat, jam buka, tabel waktu tempuh | Saat golden set bertambah |

**Format `data/opening_hours.json`** (contoh fiktif; dunia fiktif di tes memakai format yang sama):
```json
{
  "schema_version": "1.0",
  "regions": { "kota-uji": { "lat": -7.0, "lng": 112.0 } },
  "places": [
    {
      "region": "kota-uji",
      "names": ["Museum Uji", "Museum Uji Kota"],
      "hours": { "mon": [], "tue": [["08:00", "16:00"]] },
      "source_url": "https://example.com/jam-buka",
      "checked_at": "2026-12-29"
    }
  ]
}
```
- `hours`: array kosong = tutup; hari yang tidak ditulis = belum diketahui.
- Cocok bila nama tempat (huruf kecil, tanpa tanda baca, spasi dirapikan) sama persis dengan salah satu `names`, dan tempat ≤30 km dari pusat `region`.
- `names` ditulis dari sumber resmi atau nama umum, bukan disalin dari respons penyedia.

**Rencana contoh** tidak disimpan sebagai file repo (berisi nama tempat dari penyedia). Rencana dibuat lewat pipeline asli dengan skrip admin, lalu ditandai `trips.is_sample = true` di database.
