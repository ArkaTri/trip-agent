# Arsitektur

Versi 1.1 · 29 Des 2026 · Status: disetujui
Alasan setiap keputusan besar ada di `adr.md` (dirujuk sebagai ADR-xxx).
Label: FAKTA = ada sumber atau hasil pengukuran di `spike-results.md`; ASUMSI = perkiraan, diukur saat berjalan.

---

## 1. Gambaran sistem
```mermaid
flowchart LR
  U[Browser pengguna] -->|HTTPS| W[Next.js di Vercel<br/>UI + API route]
  U -->|tile peta, API key terbatas| ML[Amazon Location Maps<br/>GrabMaps]
  W -->|Auth + SQL, JWT pengguna| S[(Supabase<br/>Postgres + PostGIS + Auth)]
  W -->|OIDC → IAM role<br/>Invoke async / sync| LG[Lambda planner-generate]
  W --> LS[Lambda planner-sync]
  LG --> AL[Amazon Location<br/>Places + Routes]
  LS --> AL
  LG --> B[Amazon Bedrock]
  LG -->|secret key dari SSM| S
  LS --> S
  EB[EventBridge Scheduler] --> LD[Lambda planner-daily]
  EB --> LW[Lambda planner-weekly]
  LD --> S
  LW --> AL
  LW --> S
  GH[GitHub Actions] -->|OIDC → deploy role| CF[AWS SAM / CloudFormation]
  GH -->|migrasi| S
```
- **Region AWS:** `ap-southeast-1` (Singapura) untuk Lambda dan Amazon Location, karena GrabMaps hanya tersedia di `ap-southeast-1` dan `ap-southeast-5` (FAKTA). Bedrock dipanggil di `us-east-1`, karena ketiga model kandidat ADR-012 hanya tersedia on-demand di sana (FAKTA). Panggilan langsung ke endpoint `us-east-1`, tanpa inference profile.
- **AWS hanya untuk komputasi stateless** (Lambda, Location, Bedrock). Semua data di Supabase (ADR-005), supaya pindah penyedia murah.

## 2. Komponen
| Komponen | Teknologi | Tanggung jawab | Gap stack yang dibuktikan |
|---|---|---|---|
| Web | Next.js (App Router) + TypeScript + Tailwind, MapLibre GL JS | UI, API route `/api/v1/*`, validasi request (Ajv), kuota, memanggil Lambda | Frontend JS/TS |
| Auth | Supabase Auth: anonymous sign-in + Google (link identity) | Sesi tamu dan member | — |
| Database | Supabase Postgres + PostGIS | Semua data aplikasi, RLS, fungsi SQL | SQL |
| planner-generate | Python 3.12 di AWS Lambda (async) | Pipeline pembuatan rencana | Integrasi API, AI engineering |
| planner-sync | Lambda yang sama paketnya, handler lain (sync) | `validate`, `search_places`, `resolve_place` untuk editor | Integrasi API |
| planner-daily | Lambda terjadwal (EventBridge Scheduler, 00.30 WIB) | Rollup metrik, hapus rencana tamu basi, jaga Supabase aktif, ringkasan ke Telegram (opsional) | SQL + job terjadwal, webhook |
| planner-weekly | Lambda terjadwal (Senin 02.00 WIB) | Refresh tempat yang dipakai 30 hari terakhir dan `fetched_at` > 30 hari; maksimal 100 panggilan per run | ETL terjadwal |
| IaC | AWS SAM (`infra/template.yaml`) | Lambda, jadwal, IAM role, API key peta, OIDC provider | Deploy |
| CI/CD | GitHub Actions + integrasi Git Vercel | Lint, test, tes RLS, gerbang eval, deploy | CI/CD + eval gate |
| Monitoring | CloudWatch Logs (JSON), Sentry (web + Lambda), tabel `generation_jobs`/`llm_calls`/`daily_metrics`, halaman `/admin/metrics` | Error, latensi, biaya, funnel | Monitoring |

## 3. Alur pembuatan rencana
```mermaid
sequenceDiagram
  participant B as Browser
  participant W as API route (Vercel)
  participant S as Supabase
  participant L as planner-generate
  B->>W: POST /api/v1/trips (TripRequest)
  W->>S: cek kuota + generation_enabled (JWT pengguna)
  W->>S: insert trips + generation_jobs (status queued)
  W->>L: Invoke async {job_id} (kredensial OIDC)
  W-->>B: 202 {trip_id, job_id}
  loop setiap 2 detik, maks 90 detik
    B->>W: GET /api/v1/jobs/{job_id}
    W->>S: baca status (RLS)
    W-->>B: {status, step, progress}
  end
  L->>S: update step/progress, simpan itinerary v1, status succeeded
  B->>W: GET /api/v1/trips/{trip_id}
```
Kenapa async + polling: Lambda butuh 20–60 detik; route Vercel tidak perlu menunggu; polling lebih sederhana dari Realtime untuk MVP (ADR-004).

## 4. Pipeline planner (workflow, ADR-003)
| # | Langkah (`step`) | Progress | Jenis | Isi |
|---|---|---|---|---|
| 1 | `load` | 5 | kode | Baca job + TripRequest |
| 2 | `geocode` | 10 | penyedia | Asal, tujuan, mampir, area penginapan → koordinat lewat `SearchText` + `IntendedUse=Storage` (operasi `Geocode` ditolak di region ini, ADR-014); tolak jika di luar Jawa/WIB |
| 3 | `skeleton` | 15 | kode | Kerangka hari: jam aktif, blok perjalanan hari 1 dan pulang, jendela makan, jumlah slot kegiatan per mode (domain T2–T12) |
| 4 | `search_candidates` | 30 | penyedia | `SearchNearby` + filter kategori di radius 30 km (hanya di memori); saring duplikat; maks 60 (domain R2) |
| 5 | `select` | 50 | **LLM #1** | Pilih dan urutkan kandidat per hari + durasi + perkiraan tiket. Output dipaksa skema lewat tool use Converse API. Hanya ID kandidat yang diterima (R1) |
| 6 | `resolve_places` | 60 | penyedia | `SearchText` + `IntendedUse=Storage` untuk tempat terpilih yang belum ada/`fetched_at` > 30 hari; hanya `PlaceId` yang sama → upsert `places`; tidak ditemukan → kandidat berikutnya (ADR-014). Lalu pasangkan jam buka dari `data/opening_hours.json` (ADR-013) |
| 7 | `routes` | 70 | penyedia | `CalculateRoutes` per pasangan slot berurutan (mobil = Car, motor = Scooter); gagal → perkiraan garis lurus. Hasil hanya di memori (ADR-015) |
| 8 | `schedule` | 75 | kode | Isi jam mulai/selesai secara berurutan: waktu tempuh + buffer 15 mnt, dibulatkan ke atas ke 5 mnt, jendela makan, istirahat menyetir; buang kegiatan prioritas terendah bila lewat jam aktif (R8) |
| 9 | `validate` | 80 | kode | Jalankan aturan V1–V11 → status per slot |
| 10 | `repair` | 90 | **LLM #2** (maks 1x) | Bila ada slot `fail`: kirim cek yang gagal + sisa kandidat → pengganti → ulangi langkah 6–9 untuk slot yang berubah |
| 11 | `costs` | 95 | kode | Domain C1–C8 |
| 12 | `persist` | 100 | kode | Simpan itinerary v1 tanpa menit dan km rute, ringkasan, metrik job, status `succeeded` |

**Staycation:** langkah 5 juga membuat `lodging_activity` tanpa tempat (R7).
**Batas waktu:** Lambda timeout 120 dtk. Status `running` > 180 dtk dianggap `failed` (`TIMEOUT`) oleh endpoint status.
**Paralel:** panggilan penyedia di langkah 4, 6, 7 dijalankan bersamaan (thread pool, maks 8) untuk menekan latensi.

## 5. Adapter penyedia (ADR-002)
```text
PlacesProvider
  geocode(text) -> GeoPoint | None
  search_candidates(center, categories, radius_km, limit) -> list[Candidate]
  resolve(candidates) -> list[Place]          # butuh ID, nama, dan posisi kandidat
RoutesProvider
  leg(origin, destination, vehicle_type) -> Leg | None
LLMClient
  select(context) -> Selection
  repair(context, failed_checks) -> Selection
```
| Implementasi | Kapan dipakai |
|---|---|
| `AwsLocationPlaces`, `AwsLocationRoutes` | Produksi (`PLANNER_PROVIDER=aws`) |
| `FixturePlaces`, `FixtureRoutes` | Tes, CI, pengembangan lokal (`PLANNER_PROVIDER=fixture`) |
| `BedrockLLM` | Produksi dan live eval |
| `CassetteLLM` | CI: memutar ulang respons LLM yang direkam dari dunia fiktif |
| `OsmPlaces`, `OrsRoutes` | Belum dibangun; jalur migrasi |

Aturan: kode di luar `providers/` dan `llm/` tidak boleh memanggil boto3 atau HTTP penyedia langsung.

## 6. Validator & biaya
- Validator = daftar aturan. Setiap aturan adalah fungsi `rule(itinerary, ctx) -> list[Check]` yang terdaftar di registry. Tambah aturan = tambah fungsi + tes, tanpa mengubah aturan lain.
- `ctx` berisi: data tempat, jam buka kurasi, waktu tempuh (dihitung di proses yang sama), kalender libur, asumsi biaya.
- Validator dan kalkulator biaya **hanya ada di Python** (ADR-006). Editor di web memanggil `planner-sync` action `validate` untuk validasi ulang.

## 7. Struktur repo
```text
trip-agent/
  README.md  .env.example
  docs/      prd.md domain.md data-schema.md architecture.md adr.md api.md
             flows.md security-config.md eval-plan.md
  apps/web/
    src/app/                       halaman dan route handler /api/v1
    src/features/trip-form/        form + validasi
    src/features/itinerary/        tabel, editor, status slot
    src/features/map/              MapLibre
    src/features/costs/            ringkasan biaya
    src/features/share/            link bagikan + halaman baca-saja
    src/features/feedback/
    src/features/admin-metrics/
    src/lib/                       supabase, aws (invoke), ajv, events, quota
    src/types/generated/           hasil generate dari JSON Schema
  services/planner/
    src/planner/handlers/          generate.py sync.py daily.py weekly.py (tipis)
    src/planner/pipeline/          langkah 1–12
    src/planner/providers/         base.py aws_location.py fixture.py
    src/planner/llm/               bedrock.py cassette.py prompts/*.md
    src/planner/validator/         registry.py rules/*.py
    src/planner/costs/
    src/planner/schemas/           model Pydantic + export.py
    src/planner/db/                akses Supabase
    src/planner/eval/              runner golden set + live eval
    tests/  tests/fixtures/  tests/cassettes/
  schemas/                         *.schema.json hasil ekspor
  supabase/  migrations/  tests/  config.toml
  data/      fuel_prices.json toll_presets.json holidays_2027.json
             opening_hours.json
  infra/     template.yaml samconfig.toml
  .github/workflows/  ci.yml deploy.yml eval-live.yml
```
Handler Lambda dibuat tipis: logika inti tidak bergantung pada Lambda, sehingga bisa dipindah ke host lain dengan handler baru.

## 8. Konfigurasi & feature flag
| Jenis | Tempat | Contoh |
|---|---|---|
| Kill switch & kuota | Tabel `app_settings` (ubah tanpa deploy) | `generation_enabled`, `global_daily_cap` |
| Flag fitur | Env Vercel | `FEATURE_LOGIN`, `FEATURE_EXPORT_PNG` |
| Penyedia & model | Env Lambda (parameter SAM) | `PLANNER_PROVIDER`, `BEDROCK_MODEL_ID`, `BEDROCK_REGION`, `PROMPT_VERSION_SELECT` |
| Rahasia | SSM Parameter Store SecureString | kunci rahasia Supabase, token bot Telegram |
Daftar lengkap di `security-config.md` dan `.env.example`.

## 9. Observability
- **Log:** JSON terstruktur di CloudWatch: `job_id`, `step`, `duration_ms`, `provider_calls`, `error_code`. Tanpa isi catatan pengguna, nama kandidat, serta menit dan km rute.
- **Error:** Sentry di web dan Lambda (paket gratis; kuota = ASUMSI, cek saat daftar).
- **Metrik job:** kolom di `generation_jobs` + `llm_calls`.
- **Metrik produk:** tabel `events` → `daily_metrics` (job harian) → halaman `/admin/metrics`.
- **Alarm:** AWS Budgets (email) + ringkasan harian Telegram: jumlah rencana, error rate, perkiraan biaya kumulatif.

## 10. Biaya & batas
**Rumus per rencana:**
`biaya ≈ (panggilan search × harga Places Core) + ((geocode + resolve tanpa cache) × harga Places Stored) + (leg rute × harga Routes) + (token input × harga input + token output × harga output)`

Perkiraan volume per rencana 3 hari (ASUMSI): geocode 3–5, search 8–12, resolve 8–14 (turun dengan cache), leg rute 12–18, perbaikan menambah ±3 resolve dan ±6 leg, token ±20 ribu input dan ±4 ribu output (2 panggilan LLM).

| Skenario (tanpa cache, tanpa uji coba gratis) | Mobil | Motor |
|---|---|---|
| Ringan, tanpa perbaikan, Ministral 14B | US$0,059 | US$0,071 |
| Berat, dengan perbaikan, Qwen3 Next 80B | US$0,114 | US$0,138 |
| Tambahan setiap simpan edit (18 leg) | US$0,009 | US$0,027 |

Target: ≤ US$0,15 per pembuatan rencana.

| Bagian | Data harga | Status |
|---|---|---|
| LLM | Contoh harga Bedrock per 1 juta token (us-east-1): Ministral 14B US$0,20 input / US$0,20 output; Qwen3 Next 80B A3B US$0,15 / US$1,20 (FAKTA). Dengan volume di atas: ±US$0,005–0,008 per rencana | Kecil |
| Amazon Location | Uji coba gratis 3 bulan: 500.000 tile peta, 20.000 permintaan Places Core, 10.000 rute Core per bulan (FAKTA). Bucket Advanced/Premium/Stored tetap dibayar (FAKTA). Harga per 1.000 di `ap-southeast-1` (FAKTA): Places Core US$0,50, Advanced US$1,50, Stored US$4,00; Routes Core (mobil) US$0,50, Advanced (motor) US$1,50; tile peta US$0,04 | Komponen terbesar: bucket Stored |
| Lambda, EventBridge Scheduler, SSM standar | Dalam batas gratis pada volume MVP | ASUMSI |

**Batas keras (semua bisa diubah di `app_settings`):**
- Tamu 3 rencana/hari, member 10/hari, per IP hash 5/hari, global 60/hari.
- AWS Budgets: alarm US$10, US$25, US$50, US$75 dari kredit US$100.
- Kill switch: perkiraan biaya kumulatif ≥ US$70 → `generation_enabled = false`; aplikasi hanya menampilkan rencana contoh dan rencana yang sudah ada. Alasan: kredit habis = akun Free plan berhenti (FAKTA).

## 11. Skala & jalur migrasi
- **Skala MVP:** ratusan rencana/hari cukup untuk Lambda dan Supabase Free. Batas nyata = kredit dan kuota, bukan komputasi.
- **Sebelum kredit berakhir (7 Mar 2027):** keputusan paling lambat 21 Feb 2027 → (a) upgrade akun ke Paid bila ada kartu (tanpa ubah kode), atau (b) aktifkan adapter OSM/ORS + host backend lain + LLM lain. Data aman karena di Supabase.
- **Skala lanjut:** cache tempat per wilayah (PostGIS), antrean SQS bila job bertambah, Realtime menggantikan polling.

## 12. Pemetaan stack ke gap CV
| Gap | Bukti di project |
|---|---|
| Deploy + monitoring | Vercel + Lambda via SAM, Sentry, CloudWatch, halaman metrik, Budgets |
| Webhook/integrasi | Amazon Location, Bedrock, Supabase, OIDC Vercel→AWS dan GitHub→AWS, notifikasi Telegram |
| SQL + ETL terjadwal | Migrasi + RLS + pgTAP, PostGIS, fungsi rollup, job harian/mingguan |
| Frontend JS/TS | Next.js + TypeScript: form, tabel editable, peta, halaman admin |
| CI/CD + eval gate | GitHub Actions: lint, typecheck, test, tes RLS, golden set; deploy otomatis |

## Sumber
- GrabMaps: region dan operasi yang didukung: https://aws.amazon.com/location/grabmaps
- Harga dan uji coba gratis Amazon Location: https://aws.amazon.com/location/pricing/
- Bucket harga Places: https://docs.aws.amazon.com/location/latest/developerguide/places-pricing.html
- Bucket harga Routes: https://docs.aws.amazon.com/location/latest/developerguide/routes-pricing.html
- Harga Bedrock: https://aws.amazon.com/bedrock/pricing/
- Free plan berakhir saat kredit habis/masa berlaku selesai: https://aws.amazon.com/free/faqs/
- OIDC Vercel → AWS: https://vercel.com/docs/oidc/aws
