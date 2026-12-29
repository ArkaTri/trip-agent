# Akses, keamanan, konfigurasi

Versi 1.2 · 29 Des 2026 · Status: disetujui
Label: FAKTA = ada sumber; ASUMSI = dicek saat build.

---

## 1. Peran
| Peran | Siapa | Cara dikenali |
|---|---|---|
| Pengunjung | Tanpa sesi | Tidak ada JWT |
| Tamu | Sesi anonim Supabase | JWT `role = authenticated`, klaim `is_anonymous = true` (FAKTA) |
| Member | Sudah menautkan Google | JWT `authenticated`, `is_anonymous = false` |
| Pemegang link | Siapa pun yang punya token bagikan | Token di URL, dicek oleh fungsi `get_shared_trip` |
| Admin | Pemilik aplikasi | `auth.uid()` ada di `app_admins` |
| Sistem | Lambda planner | Kunci rahasia Supabase (melewati RLS), hanya di sisi server |

## 2. Matriks akses (peran × aksi)
| Aksi | Pengunjung | Tamu | Member | Pemegang link | Admin | Sistem |
|---|---|---|---|---|---|---|
| Lihat landing & rencana contoh | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Buat rencana | ✗ (jadi tamu dulu) | ✓ 3/hari | ✓ 10/hari | ✗ | ✓ | — |
| Lihat/edit rencana sendiri | — | ✓ | ✓ | ✗ | hanya miliknya | ✓ |
| Lihat rencana orang lain | ✗ | ✗ | ✗ | ✓ baca-saja via token | ✗ | ✓ |
| Buat/cabut link bagikan | — | ✓ miliknya | ✓ miliknya | ✗ | miliknya | — |
| Cari/ambil tempat (editor) | ✗ | ✓ | ✓ | ✗ | ✓ | ✓ |
| Rating | ✗ | ✓ rencana sendiri | ✓ rencana sendiri | ✗ | ✓ | — |
| Kirim event | ✓ (tanpa user_id) | ✓ | ✓ | ✓ | ✓ | ✓ |
| Lihat metrik | ✗ | ✗ | ✗ | ✗ | ✓ | ✓ |
| Ubah `app_settings` | ✗ | ✗ | ✗ | ✗ | via dashboard Supabase | ✓ (kill switch) |
| Tulis `places`, `generation_jobs` (status), `itinerary_versions` hasil generate | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ |

## 3. Kebijakan RLS per tabel
Semua tabel: `alter table ... enable row level security`. Peran `anon` = pengunjung tanpa sesi.

| Tabel | SELECT | INSERT | UPDATE | DELETE |
|---|---|---|---|---|
| trips | `owner_id = auth.uid()` **atau** `is_sample` (anon + authenticated) | authenticated, `owner_id = auth.uid()` | pemilik (judul, `last_opened_at`) | pemilik |
| itinerary_versions | pemilik trip **atau** trip `is_sample` | pemilik trip, `source = 'edited'` (lewat route setelah validasi) | ✗ | ✗ (ikut cascade) |
| generation_jobs | pemilik | authenticated, `owner_id = auth.uid()`, `status = 'queued'` | ✗ (hanya sistem) | ✗ |
| llm_calls | ✗ (hanya sistem/admin via `is_admin()`) | ✗ | ✗ | ✗ |
| places | authenticated + anon (data publik yang diambil dengan `Storage`) | ✗ (hanya sistem) | ✗ | ✗ |
| share_links | pemilik trip | pemilik trip | pemilik trip (`revoked_at`) | ✗ |
| feedback | pemilik baris | `user_id = auth.uid()` dan trip miliknya | pemilik baris | ✗ |
| events | ✗ | anon + authenticated; `user_id` null atau = `auth.uid()`; `name` di daftar tertutup | ✗ | ✗ |
| daily_metrics | `is_admin()` | ✗ | ✗ | ✗ |
| app_settings | anon + authenticated (isi bukan rahasia) | ✗ | ✗ | ✗ |
| app_admins | ✗ | ✗ | ✗ | ✗ |

Fungsi `security definer` (`get_shared_trip`, `plans_today*`, `is_admin`) memakai `set search_path = ''` dan nama tabel lengkap, serta hanya mengembalikan kolom yang perlu.
Setiap kebijakan punya tes pgTAP di `supabase/tests/` (contoh wajib: tamu A tidak bisa membaca rencana tamu B; anon tidak bisa membaca `share_links`; pengguna biasa tidak bisa membaca `daily_metrics`).

## 4. Ancaman & mitigasi
| Ancaman | Mitigasi |
|---|---|
| Bot membuat rencana massal → kredit habis | Turnstile pada sign-in anonim (FAKTA: Supabase menyarankan CAPTCHA); batas sign-in anonim 30/jam per IP (FAKTA, default); kuota per pengguna, per IP hash, global; kill switch; AWS Budgets |
| Prompt injection lewat catatan/tujuan | Catatan ≤200 karakter, dibungkus sebagai blok data di prompt; LLM tidak punya tool yang mengubah apa pun; output wajib merujuk ID kandidat; validator deterministik memeriksa semua hasil |
| Pengguna membaca data pengguna lain | RLS di semua tabel + tes pgTAP; ID UUID; data bersama hanya lewat fungsi token |
| Kunci rahasia bocor | Kunci rahasia Supabase hanya di SSM (Lambda); web tidak memegang kunci rahasia; gitleaks di CI; `.env*` di `.gitignore` |
| Access key AWS bocor | Tidak ada access key permanen: Vercel dan GitHub memakai OIDC → IAM role sementara (FAKTA: OIDC Vercel tersedia di semua paket); CLI lokal memakai `aws login` (kredensial sementara) |
| API key peta disalahgunakan | API key Amazon Location dibatasi `AllowActions` (hanya aksi tile/style peta), `AllowReferers` (domain aplikasi + localhost), `AllowResources` (FAKTA: fitur pembatasan tersedia); masa berlaku 90 hari lalu dirotasi |
| Token bagikan ditebak | 128-bit acak (base64url 22 karakter), bisa dicabut. Trade-off: token disimpan apa adanya agar bisa disalin ulang; tabel hanya bisa dibaca pemilik |
| XSS | Render lewat React (escape otomatis); tidak memakai `dangerouslySetInnerHTML`; header CSP dasar |
| CSRF | Cookie `SameSite=Lax` + cek header `Origin` di route yang mengubah data |
| Lambda dipanggil pihak lain | Tidak ada Function URL; hanya IAM role tertentu yang boleh `lambda:InvokeFunction` |
| Akun AWS diambil alih | MFA di root, root tanpa access key, kerja harian lewat IAM user dengan MFA. **Tidak mengaktifkan IAM Identity Center/AWS Organizations**: di akun Free plan, membuat organization mengubah akun ke paket berbayar (FAKTA) |
| Data pribadi di log | Log hanya ID, langkah, durasi, kode error. Catatan pengguna dan nama kandidat tidak dilog |
| Rantai pasok dependensi | Lockfile (`pnpm-lock.yaml`, `uv.lock`), Dependabot, `pnpm audit` dan `pip-audit` di CI |
| Free plan AWS tidak untuk data sensitif (FAKTA) | Tidak ada data pengguna yang disimpan di AWS (ADR-005) |

## 5. Rahasia & konfigurasi — di mana disimpan
| Nilai | Rahasia? | Lokasi |
|---|---|---|
| URL Supabase, publishable key | Tidak | Env Vercel (`NEXT_PUBLIC_*`), `.env.local` |
| Kunci rahasia Supabase | **Ya** | SSM SecureString `/trip-agent/prod/supabase_secret_key` (dibaca Lambda); lokal: `.env.local` planner |
| Secret Turnstile | **Ya** | Pengaturan CAPTCHA di dashboard Supabase Auth |
| Client secret Google OAuth | **Ya** | Pengaturan provider di dashboard Supabase Auth |
| ARN role OIDC Vercel, nama fungsi Lambda, region | Tidak | Env Vercel |
| `IP_HASH_SALT` | **Ya** | Env Vercel (sensitive) |
| API key peta Amazon Location | Publik terbatas | Env Vercel `NEXT_PUBLIC_*` (dibatasi referer + aksi) |
| DSN Sentry | Tidak (publik) | Env Vercel dan Lambda |
| Token bot Telegram | **Ya** | SSM SecureString `/trip-agent/prod/telegram_bot_token` |
| Token akses + password DB Supabase untuk migrasi | **Ya** | GitHub Actions secrets |
| ARN role deploy AWS | Tidak | GitHub Actions variables |
| Kredensial AWS lokal | **Ya** (sementara) | Cache `aws login` di `~/.aws/login/cache`, kedaluwarsa otomatis |
Aturan: file `.env*` tidak pernah di-commit kecuali `.env.example` (hanya nama variabel).

## 6. IAM AWS (least privilege)
| Role | Dipercaya oleh | Izin |
|---|---|---|
| `trip-agent-vercel-invoke` | OIDC Vercel, kondisi: project + environment `production` (dan `preview` untuk role terpisah bila perlu) | `lambda:InvokeFunction` pada ARN `planner-generate` dan `planner-sync` saja |
| `trip-agent-github-deploy` | OIDC GitHub, kondisi: repo `ArkaTri/trip-agent`, branch `main` | Deploy CloudFormation/SAM untuk resource berprefiks `trip-agent-*`, bucket artefak SAM, `iam:PassRole` hanya ke role Lambda project |
| `trip-agent-planner-exec` | Lambda | `geo-places:` SearchText, SearchNearby · `geo-routes:CalculateRoutes` · `bedrock:InvokeModel` hanya pada `arn:aws:bedrock:us-east-1::foundation-model/<BEDROCK_MODEL_ID>` · `ssm:GetParameter` pada `/trip-agent/prod/*` · log CloudWatch |
| IAM user harian (manusia) | Login konsol + MFA | Administrasi akun; dipakai juga untuk `aws login` di laptop |
Bootstrap manual sekali: OIDC provider Vercel dan GitHub di IAM, role deploy. Selebihnya lewat SAM.

## 7. Kuota & batas biaya
- Kuota dan batas laju: `api.md` bagian C.
- AWS Budgets: 4 alarm (US$10, US$25, US$50, US$75) ke email pemilik akun, dengan charge type **Credits dikecualikan**. Default budget memasukkan kredit (`IncludeCredit` = true), sehingga biaya bersih tampil US$0 dan alarm tidak pernah bunyi (FAKTA).
- Cek mingguan: widget "Cost and Usage" di Console Home (sisa kredit dan sisa hari Free plan).
- Pemicu upgrade otomatis ke paket berbayar yang dihindari (FAKTA, daftar resmi AWS): bergabung/membuat AWS Organizations, AWS Control Tower landing zone, AWS Partner Network, kontrak Professional Services, Enterprise Agreement, langganan AWS Skill Builder Team, menandai akun HIPAA/SEC. Juga jangan klik "Upgrade plan" atau "Activate advanced features".
- Model Bedrock: hanya model serverless (Amazon, Mistral, Qwen, dsb.), bukan model "Bedrock Marketplace" yang berjalan di endpoint berbayar per jam.
- Kill switch otomatis di job harian bila perkiraan biaya kumulatif ≥ US$70 (`architecture.md` §10).
- Rotasi: API key peta tiap 90 hari; cek ulang izin IAM saat menambah fitur.

## 8. Privasi
Halaman `/privasi` memuat:
- Data yang dikumpulkan: isi form rencana, ID sesi anonim/akun, event pemakaian, rating. Tidak meminta nama, nomor HP, alamat rumah.
- Pemroses: Vercel (hosting), Supabase (database & auth), AWS (pemrosesan rencana: Amazon Location, Bedrock). Bedrock tidak menyimpan prompt/hasil dan tidak memakainya untuk melatih model (FAKTA).
- Retensi: rencana tamu yang tidak dibuka 90 hari dihapus otomatis; member bisa menghapus rencananya kapan saja.
- Kontak untuk permintaan hapus data.

## 9. Atribusi & lisensi data
- Peta dan data tempat: atribusi sesuai style/peta penyedia (MapLibre attribution control) dan teks atribusi di halaman hasil & bagikan. Halaman hasil, halaman bagikan, dan `/privasi` memuat tautan ke halaman sumber data Amazon Location (FAKTA: wajib terlihat wajar oleh pengguna). Atribusi bawaan di pojok peta tidak dihapus atau ditutupi.
- Menit, jarak, dan geometri rute tidak disimpan di DB atau log (ADR-015).
- Link "Buka di Google Maps" hanya berupa URL, tanpa API.
- Kode repo: lisensi MIT (ASUMSI, diputuskan saat scaffold).

## 10. Checklist keamanan sebelum rilis
- [ ] MFA root aktif; root tanpa access key; IAM user ber-MFA dipakai harian
- [ ] Tidak ada access key AWS permanen di laptop, GitHub, atau Vercel
- [ ] IAM Identity Center dan AWS Organizations tidak aktif
- [ ] Bucket S3 dan secret lama yang tidak dipakai sudah dihapus
- [ ] AWS Budgets 4 alarm aktif, Credits dikecualikan
- [ ] Console Home masih menunjukkan Free plan (bukan Paid plan)
- [ ] Semua tabel RLS aktif; tes pgTAP lulus
- [ ] Turnstile aktif di sign-in anonim; manual linking aktif
- [ ] Tidak ada kunci rahasia di bundle klien (cek build output + gitleaks)
- [ ] API key peta dibatasi aksi + referer
- [ ] Role OIDC dibatasi project/branch
- [ ] Kill switch diuji (set `generation_enabled = false` → form nonaktif)
- [ ] Halaman privasi dan atribusi tampil

## Sumber
- Anonymous sign-in Supabase (klaim `is_anonymous`, batas IP, CAPTCHA, linking): https://supabase.com/docs/guides/auth/auth-anonymous
- OIDC Vercel → AWS: https://vercel.com/docs/oidc/aws
- Atribusi data Amazon Location: https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html
- AWS Service Terms, Section 82 (Amazon Location): https://aws.amazon.com/service-terms/
- Pembatasan API key Amazon Location: https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-properties-location-apikey-apikeyrestrictions.html
- Perlindungan data Bedrock: https://docs.aws.amazon.com/bedrock/latest/userguide/data-protection.html
- Free plan AWS untuk evaluasi, bukan data sensitif: https://aws.amazon.com/free/faqs/
- Organization di akun free tier → paket berbayar: https://docs.aws.amazon.com/singlesignon/latest/userguide/enable-identity-center.md
- `aws login`: https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html
- Pemicu upgrade otomatis Free plan: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html
- `IncludeCredit` default true di AWS Budgets: https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_budgets_CostTypes.html
