# Architecture Decision Records (ADR)

Format ringkas (Nygard): Status · Konteks · Keputusan · Alternatif ditolak · Konsekuensi.
Aturan: keputusan yang sudah `Diterima` tidak diedit isinya. Kalau berubah, tulis ADR baru dengan status `Menggantikan ADR-xxx`, lalu ubah status ADR lama menjadi `Digantikan oleh ADR-yyy`.

| No | Judul | Status |
|---|---|---|
| 001 | Catat keputusan dengan ADR | Diterima |
| 002 | Data tempat & rute: Amazon Location (GrabMaps) lewat adapter | Diterima |
| 003 | Planner = workflow deterministik + 2 panggilan LLM | Diterima |
| 004 | Planner Python di Lambda, dipanggil async dari Vercel via OIDC | Diterima |
| 005 | Satu penyimpanan data: Supabase Postgres + PostGIS | Diterima |
| 006 | Validator dan kalkulator biaya hanya di Python | Diterima |
| 007 | Tamu = anonymous user Supabase; login = tautkan Google | Diterima |
| 008 | Kontrak data: Pydantic → JSON Schema → TypeScript + Ajv | Diterima |
| 009 | Data tempat: kandidat `SingleUse`, tempat terpilih `Stored` | Diterima |
| 010 | IaC dengan AWS SAM, deploy dari GitHub Actions via OIDC | Diterima |
| 011 | Itinerary JSONB berversi (append-only) | Diterima |
| 012 | Model LLM dipilih lewat spike dengan kriteria tertulis | Diterima |

Semua ADR di atas diterima pada 21 Des 2026.

---

## ADR-001 — Catat keputusan dengan ADR
- **Konteks:** Project dikerjakan satu orang dalam waktu singkat. Alasan keputusan mudah hilang bila tidak ditulis.
- **Keputusan:** Semua keputusan arsitektur dicatat di file ini.
- **Alternatif ditolak:** Catatan kerja lepas (sulit dilacak); satu file per ADR (lebih rapi, tapi berlebihan untuk ±12 keputusan).
- **Konsekuensi:** File ini dibaca sebelum mengubah arsitektur; keputusan baru = ADR baru.

## ADR-002 — Data tempat & rute: Amazon Location (GrabMaps) lewat adapter
- **Konteks:** Tidak ada billing Google Cloud. Akun AWS yang ada (Free plan, kredit US$100, berakhir 7 Mar 2027) bisa memakai Amazon Location. GrabMaps mencakup Indonesia, data tempat termasuk jam operasional, tersedia di `ap-southeast-1`/`ap-southeast-5`.
- **Keputusan:** Penyedia utama = Amazon Location (GrabMaps) di `ap-southeast-1`. Akses lewat interface `PlacesProvider`/`RoutesProvider`, dengan implementasi `fixture` untuk tes.
- **Alternatif ditolak:** Google Maps Platform (butuh billing); OSM/Overpass + openrouteservice sebagai utama (tanpa biaya, tapi kualitas data dan jam buka lebih lemah, perlu ETL lebih banyak) — disimpan sebagai jalur migrasi.
- **Konsekuensi:** Biaya bucket Stored/Advanced memakai kredit → wajib batas biaya. Kualitas jam buka diukur di spike awal. Migrasi ke OSM cukup menambah adapter.

## ADR-003 — Planner = workflow deterministik + 2 panggilan LLM
- **Konteks:** Urutan kerja sudah diketahui (cari → pilih → jadwal → cek → perbaiki). Biaya dan latensi harus bisa diprediksi. Prinsip: yang sederhana tetap sederhana.
- **Keputusan:** Pipeline Python biasa dengan 12 langkah. LLM hanya di 2 titik: memilih/mengurutkan kandidat, dan memperbaiki slot gagal (maks 1x). Penjadwalan, validasi, biaya = kode.
- **Alternatif ditolak:** Agent loop bebas dengan tool calling berulang (latensi dan biaya tidak terprediksi, sulit dites); framework orkestrasi agent (lapisan tambahan tanpa kebutuhan nyata untuk alur linear).
- **Konsekuensi:** Mudah dites dengan fixture dan rekaman LLM. Kalau nanti butuh percabangan kompleks (misal "Cari tujuan"), evaluasi ulang lewat ADR baru.

## ADR-004 — Planner Python di Lambda, dipanggil async dari Vercel via OIDC
- **Konteks:** Pembuatan rencana 20–60 detik. Bahasa utama AI engineering = Python. Frontend di Vercel.
- **Keputusan:** Lambda Python 3.12 di `ap-southeast-1`. API route Vercel memanggil `lambda:InvokeFunction` (async untuk generate, sync untuk validate/search/resolve) dengan kredensial sementara dari OIDC federation Vercel → IAM role. Status lewat polling tabel `generation_jobs`.
- **Alternatif ditolak:** Fungsi Python di Vercel (batas durasi dan ukuran paket perlu dicek, memisahkan komputasi dari kredit AWS); Lambda Function URL publik (permukaan serangan lebih besar); access key IAM permanen di env Vercel (risiko bocor); Supabase Realtime (lebih rumit untuk MVP).
- **Konsekuensi:** Tidak ada access key AWS permanen di Vercel. Ketergantungan pada akun AWS → handler dibuat tipis agar bisa dipindah.

## ADR-005 — Satu penyimpanan data: Supabase Postgres + PostGIS
- **Konteks:** Akun AWS bisa berhenti setelah 7 Mar 2027. Data pengguna tidak boleh ikut hilang. Free plan AWS tidak untuk data sensitif.
- **Keputusan:** Semua data (rencana, versi, job, tempat, event, metrik) di Supabase. AWS stateless.
- **Alternatif ditolak:** DynamoDB/RDS di AWS (terikat akun yang bisa berhenti); dua database (sinkronisasi rumit).
- **Konsekuensi:** Lambda butuh kunci rahasia Supabase (disimpan di SSM). Supabase Free dijeda bila tidak aktif 7 hari → job harian menjaga aktivitas. Tidak ada backup harian di paket gratis → ekspor manual mingguan.

## ADR-006 — Validator dan kalkulator biaya hanya di Python
- **Konteks:** Aturan validasi dan rumus biaya harus sama persis di generate dan di editor.
- **Keputusan:** Satu implementasi di `services/planner`. Editor memanggil `planner-sync` action `validate` setiap simpan.
- **Alternatif ditolak:** Port ke TypeScript untuk validasi instan di browser (dua sumber kebenaran, rawan beda hasil).
- **Konsekuensi:** Validasi ulang butuh 1 panggilan jaringan (target ≤5 dtk termasuk cold start). Browser hanya melakukan cek bentuk input (Ajv).

## ADR-007 — Tamu = anonymous user Supabase; login = tautkan Google
- **Konteks:** Pengguna harus bisa mencoba tanpa daftar. Login dan "rencana saya" prioritas terakhir.
- **Keputusan:** Sesi tamu = anonymous sign-in Supabase (peran `authenticated` dengan klaim `is_anonymous`). RLS berbasis `auth.uid()` berlaku sama untuk tamu dan member. Login = menautkan identitas Google ke user anonim (manual linking aktif), sehingga rencana tamu tetap milik user yang sama.
- **Alternatif ditolak:** Tamu tanpa sesi dengan ID di localStorage (RLS sulit, rawan diakses orang lain); login wajib (menghambat percobaan).
- **Konsekuensi:** Wajib CAPTCHA (Turnstile) dan batas IP untuk sign-in anonim. Kuota dibedakan dengan klaim `is_anonymous`.

## ADR-008 — Kontrak data: Pydantic → JSON Schema → TypeScript + Ajv
- **Konteks:** Dua bahasa (Python, TypeScript) memakai bentuk data yang sama.
- **Keputusan:** Model Pydantic = sumber. Ekspor ke `schemas/*.schema.json`. Web menghasilkan tipe TS dari JSON Schema dan memvalidasi request dengan Ajv memakai file yang sama.
- **Alternatif ditolak:** Menulis tipe dua kali (Pydantic + zod) — rawan tidak sinkron.
- **Konsekuensi:** Ada langkah generate; CI memeriksa hasil generate sudah di-commit.

## ADR-009 — Data tempat: kandidat `SingleUse`, tempat terpilih `Stored`
- **Konteks:** Hasil Places hanya boleh disimpan jangka panjang bila diminta dengan `intendedUse = Stored`, dengan harga lebih tinggi.
- **Keputusan:** Pencarian kandidat memakai `SingleUse`, hasilnya hanya di memori job. Tempat yang masuk itinerary diambil ulang dengan `GetPlace` + `Stored`, lalu disimpan di `places` dan dipakai ulang lintas rencana (cache).
- **Alternatif ditolak:** Semua panggilan `Stored` (mahal); tidak menyimpan sama sekali dan memanggil ulang setiap kali rencana dibuka (mahal dan lambat untuk link bagikan).
- **Konsekuensi:** Prompt/respons LLM tidak disimpan (berisi data `SingleUse`). Cache tempat menurunkan biaya seiring waktu.

## ADR-010 — IaC dengan AWS SAM, deploy dari GitHub Actions via OIDC
- **Konteks:** Resource AWS harus bisa dibuat ulang cepat (pindah akun/region). Tidak boleh ada access key permanen di GitHub.
- **Keputusan:** `infra/template.yaml` (SAM) berisi Lambda, jadwal, IAM role, API key peta. Deploy dari GitHub Actions dengan OIDC → IAM role deploy.
- **Alternatif ditolak:** Klik manual di konsol (tidak bisa diulang); CDK (lebih fleksibel, tapi kurva belajar dan dependensi Node tambahan); Terraform (state management tambahan).
- **Konsekuensi:** Satu perintah deploy ulang. OIDC provider + role deploy dibuat manual sekali (bootstrap).

## ADR-011 — Itinerary JSONB berversi (append-only)
- **Konteks:** Itinerary bentuknya bersarang dan akan berevolusi; editor butuh riwayat dan deteksi konflik.
- **Keputusan:** Simpan sebagai JSONB per versi di `itinerary_versions`; `schema_version` di setiap dokumen; edit = versi baru; konflik dicek dengan `base_version`.
- **Alternatif ditolak:** Tabel relasional per slot (join dan migrasi lebih berat untuk MVP); satu baris yang di-update (riwayat hilang).
- **Konsekuensi:** Query analitik per slot memakai fungsi JSONB. Riwayat versi jadi data error analysis.

## ADR-012 — Model LLM dipilih lewat spike dengan kriteria tertulis
- **Konteks:** Free plan tidak mendukung cross-Region inference profile. Ketersediaan model per region dan dukungan tool use perlu dicek di akun.
- **Keputusan:** Pilih di spike awal dengan kriteria berurutan: (1) bisa dipanggil on-demand tanpa inference profile di `ap-southeast-1` atau `us-east-1`; (2) mendukung tool use di Converse API; (3) lolos golden set di live eval; (4) termurah per rencana. Kandidat awal: Amazon Nova Lite / Nova 2 Lite, Ministral 14B, Qwen3 Next 80B A3B. ID model disimpan di env `BEDROCK_MODEL_ID`.
- **Alternatif ditolak:** Memilih dari reputasi saja tanpa uji.
- **Konsekuensi:** Ganti model = ubah env + jalankan live eval + catat hasil.

## Sumber
- GrabMaps: https://aws.amazon.com/location/grabmaps
- `intendedUse = Stored`: https://docs.aws.amazon.com/location/latest/developerguide/places-pricing.html
- Anonymous sign-in Supabase: https://supabase.com/docs/guides/auth/auth-anonymous
- OIDC Vercel → AWS: https://vercel.com/docs/oidc/aws
- Layanan dalam Free plan AWS: https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.md
- Jeda project Supabase Free: https://supabase.com/docs/guides/platform/project-pausing
