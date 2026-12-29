# Kontrak API

Versi 1.1 · 29 Des 2026 · Status: disetujui
Bagian A = API HTTP di Vercel (`/api/v1`). Bagian B = kontrak internal Lambda planner.
Bentuk body memakai kontrak di `data-schema.md` (TripRequest, Itinerary, CostBreakdown).

---

## Aturan umum
- **Format:** JSON UTF-8. Waktu slot `HH:MM` WIB; timestamp ISO 8601 UTC.
- **Auth:** cookie sesi Supabase (`@supabase/ssr`). Endpoint bertanda 🔒 butuh sesi (tamu anonim atau member). Akses data lewat klien Supabase dengan JWT pengguna, sehingga RLS yang menentukan kepemilikan.
- **CSRF:** endpoint yang mengubah data memeriksa header `Origin` = domain aplikasi.
- **Validasi request:** Ajv dengan `schemas/*.schema.json`.
- **Error:**
```json
{ "error": { "code": "QUOTA_EXCEEDED", "message": "Kuota 3 rencana per hari sudah habis.", "details": {} } }
```
| HTTP | `code` | Kapan |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Body tidak sesuai skema / batas input |
| 400 | `UNSUPPORTED_REGION` | Tujuan di luar Pulau Jawa |
| 401 | `UNAUTHENTICATED` | Tidak ada sesi |
| 403 | `FORBIDDEN` | Bukan admin (endpoint admin) |
| 404 | `NOT_FOUND` | Tidak ada / bukan milik pengguna / link dicabut |
| 409 | `VERSION_CONFLICT` | `base_version` bukan versi terbaru |
| 429 | `QUOTA_EXCEEDED` | Kuota per pengguna/IP habis |
| 429 | `GLOBAL_CAP_REACHED` | Batas global harian tercapai |
| 429 | `RATE_LIMITED` | Terlalu sering (per menit) |
| 503 | `GENERATION_DISABLED` | Kill switch aktif |
| 503 | `PROVIDER_UNAVAILABLE` | Lambda/AWS gagal setelah retry |
| 500 | `INTERNAL` | Lainnya (pesan umum, detail hanya di log) |

---

## A. Endpoint HTTP

### A1. `POST /api/v1/trips` 🔒 — buat rencana
Request: `TripRequest`. Langkah server: validasi → cek `generation_enabled` → cek kuota (pengguna, IP hash, global) → insert `trips` + `generation_jobs` → invoke `planner-generate` async.
```json
// 202
{ "trip_id": "uuid", "job_id": "uuid" }
```
Error: 400, 401, 429, 503.

### A2. `GET /api/v1/jobs/{job_id}` 🔒 — status pembuatan
```json
// 200
{ "job_id": "uuid", "trip_id": "uuid", "status": "running", "step": "select", "progress": 50, "error": null }
```
- `status`: `queued`, `running`, `succeeded`, `failed`.
- `running` lebih dari 180 dtk → dikembalikan sebagai `failed` dengan `error.code = "TIMEOUT"` dan baris job diperbarui.
- Klien polling tiap 2 dtk, berhenti di status akhir atau setelah 90 dtk.

| `step` | `progress` |
|---|---|
| `load` | 5 |
| `geocode` | 10 |
| `skeleton` | 15 |
| `search_candidates` | 30 |
| `select` | 50 |
| `resolve_places` | 60 |
| `routes` | 70 |
| `schedule` | 75 |
| `validate` | 80 |
| `repair` | 90 |
| `costs` | 95 |
| `persist` | 100 |

Kode error job: `DESTINATION_NOT_FOUND`, `UNSUPPORTED_REGION`, `NOT_ENOUGH_CANDIDATES`, `LLM_INVALID_OUTPUT`, `PROVIDER_UNAVAILABLE`, `TIMEOUT`, `INTERNAL`.

### A3. `GET /api/v1/trips` 🔒 — daftar rencana saya
Query: `cursor` (opsional), `limit` (default 20, maks 50).
```json
// 200
{ "items": [ { "trip_id": "uuid", "title": "Jombang → Batu, 3 hari", "status": "ready", "created_at": "...", "summary": { "pass": 12, "fail": 0, "unknown": 3, "per_person_idr": 709000 } } ], "next_cursor": null }
```

### A4. `GET /api/v1/trips/{trip_id}` 🔒 — detail rencana
Query: `version` (opsional, default terbaru). Memperbarui `last_opened_at`.
```json
// 200
{ "trip_id": "uuid", "title": "...", "status": "ready", "request": { "...": "TripRequest" }, "version": 3, "itinerary": { "...": "Itinerary" }, "summary": { "...": "..." } }
```

### A5. `PUT /api/v1/trips/{trip_id}/itinerary` 🔒 — simpan hasil edit
```json
// request
{ "base_version": 3, "itinerary": { "...": "Itinerary hasil edit" }, "cost_assumptions": { "...": "opsional, CostBreakdown.assumptions" } }
```
Server: cek kepemilikan → cek `base_version` = versi terbaru → panggil `planner-sync` action `validate` (menghitung ulang semua leg rute, status, dan biaya; menit dan km rute tidak dikembalikan maupun disimpan, ADR-015) → simpan versi baru `source = edited`.
```json
// 200
{ "version": 4, "itinerary": { "...": "..." }, "summary": { "...": "..." } }
```
Error: 400, 401, 404, 409, 503. Slot berstatus `fail` tetap boleh disimpan (ditampilkan merah).

### A6. `POST /api/v1/places/search` 🔒 — cari tempat pengganti
Batas: 20/menit/pengguna.
```json
// request
{ "trip_id": "uuid", "near": { "lat": -7.87, "lng": 112.52 }, "query": "kuliner", "category": "culinary" }
// 200 — hasil SingleUse, hanya untuk ditampilkan, tidak disimpan. distance_km = garis lurus
{ "candidates": [ { "provider_place_id": "...", "name": "...", "category": "culinary", "lat": -7.88, "lng": 112.53, "distance_km": 2.4 } ] }
```

### A7. `POST /api/v1/places/resolve` 🔒 — ambil tempat terpilih
```json
// request
{ "provider_place_id": "...", "name": "...", "lat": -7.88, "lng": 112.53 }
// 200 — diambil dengan SearchText + Storage dan disimpan di places
{ "place": { "place_id": "uuid", "provider": "aws", "provider_place_id": "...", "name": "...", "category": "culinary", "lat": 0, "lng": 0, "opening_hours": null } }
```
`name`, `lat`, dan `lng` hanya dipakai untuk mencari ulang. Tempat disimpan bila penyedia mengembalikan `provider_place_id` yang sama; selain itu 404 `NOT_FOUND`. `opening_hours` berasal dari data kurasi (ADR-013), `null` bila tidak ada.

### A8. `POST /api/v1/trips/{trip_id}/share` 🔒 — buat link baca-saja
Kalau link aktif sudah ada, dikembalikan link yang sama (200); kalau belum, dibuat baru (201).
```json
{ "url": "https://<domain>/s/<token>", "token": "<22 karakter>", "created_at": "..." }
```

### A9. `DELETE /api/v1/trips/{trip_id}/share` 🔒 — cabut link
204. Link lama langsung 404.

### A10. `GET /api/v1/share/{token}` — lihat rencana bersama (publik)
Memanggil fungsi SQL `get_shared_trip`. Tanpa cache (agar pencabutan langsung berlaku).
```json
// 200
{ "title": "...", "request_summary": { "people": 6, "days": 3, "origin": "Jombang", "destination": "Batu, Malang" }, "itinerary": { "...": "..." }, "attribution": [ "..." ] }
```
Error: 404 bila token tidak ada atau dicabut.

### A11. `PUT /api/v1/trips/{trip_id}/feedback` 🔒 — rating
```json
// request
{ "rating": 4, "comment": "Jadwal hari 2 terlalu padat" }
// 200
{ "rating": 4, "comment": "...", "updated_at": "..." }
```

### A12. `POST /api/v1/events` — catat event funnel
Sesi opsional. Nama event harus ada di daftar tertutup (`data-schema.md` → events). Batas 60/menit per sesi/IP.
```json
{ "name": "slot_edit", "trip_id": "uuid", "props": { "kind": "activity" } }
```
204.

### A13. `GET /api/v1/samples` dan `GET /api/v1/samples/{slug}` — rencana contoh
Publik. Membaca `trips` dengan `is_sample = true` (RLS mengizinkan baca untuk semua). Bentuk respons sama dengan A4 tanpa `request` lengkap.

### A14. `GET /api/v1/admin/metrics?from=YYYY-MM-DD&to=YYYY-MM-DD` 🔒 admin
Membaca `daily_metrics` (RLS: `is_admin()`).
```json
{ "days": [ { "day": "2026-12-30", "plans_ready": 12, "unique_creators": 9, "avg_rating": 4.2, "p95_latency_ms": 41000, "est_cost_usd": 0.84 } ] }
```

### A15. `GET /api/v1/health`
```json
{ "status": "ok", "version": "<git sha>", "generation_enabled": true }
```

**Ekspor PNG (stretch):** dibuat di browser dari halaman hasil, tanpa endpoint.

---

## B. Kontrak internal Lambda (tidak publik)
Dipanggil hanya oleh IAM role Vercel (OIDC) atau EventBridge Scheduler. Tidak ada Function URL.

### B1. `planner-generate` (async, `InvocationType=Event`)
```json
// event
{ "job_id": "uuid" }
```
Membaca job + trip dari Supabase, menjalankan pipeline (`architecture.md` §4), memperbarui `step`/`progress`, menyimpan `itinerary_versions` v1, mengisi metrik job. Tidak mengembalikan apa pun ke pemanggil. Timeout 120 dtk; retry otomatis Lambda dimatikan (`MaximumRetryAttempts = 0`) agar tidak membayar dua kali.

### B2. `planner-sync` (sync, `InvocationType=RequestResponse`)
```json
// event
{ "action": "validate", "payload": { "trip_id": "uuid", "request": { "...": "TripRequest" }, "itinerary": { "...": "..." }, "cost_assumptions": { "...": "..." } } }
{ "action": "search_places", "payload": { "near": { "lat": 0, "lng": 0 }, "query": "...", "category": "culinary" } }
{ "action": "resolve_place", "payload": { "provider_place_id": "...", "name": "...", "lat": 0, "lng": 0 } }
// response
{ "ok": true, "data": { "...": "..." } }
{ "ok": false, "error": { "code": "PROVIDER_UNAVAILABLE", "message": "..." } }
```
Timeout 15 dtk. `validate` mengembalikan itinerary dengan status dan biaya yang sudah dihitung ulang.

### B3. `planner-daily` (EventBridge Scheduler, 00.30 WIB)
Urutan: `rollup_daily_metrics(kemarin)` → `purge_stale_guest_trips()` → hitung perkiraan biaya kumulatif → bila ≥ US$70 set `generation_enabled = false` → kirim ringkasan ke Telegram (bila token ada). Panggilan ke Supabase sekaligus menjaga project tetap aktif.

### B4. `planner-weekly` (EventBridge Scheduler, Senin 02.00 WIB)
Ambil tempat yang dirujuk rencana 30 hari terakhir dengan `fetched_at` > 30 hari → `SearchText` + `Storage` dengan nama dan posisi tersimpan → update `places` bila `PlaceId` sama. Maksimal 100 panggilan per run.

---

## C. Batas laju & kuota
| Batas | Nilai awal | Tempat cek |
|---|---|---|
| Sign-in anonim per IP | 30/jam (default Supabase) + Turnstile | Supabase Auth |
| Rencana per tamu | 3/hari | A1, `plans_today` |
| Rencana per member | 10/hari | A1 |
| Rencana per IP hash | 5/hari | A1, `plans_today_by_ip` |
| Rencana global | 60/hari | A1, `plans_today_global` |
| Validasi ulang (A5) | 30/menit/pengguna | A5 |
| Cari tempat (A6) | 20/menit/pengguna | A6 |
| Event (A12) | 60/menit/sesi | A12 |
Nilai harian disimpan di `app_settings`. Batas per menit memakai penghitung di memori instance + tabel bila perlu (ASUMSI cukup untuk MVP).
