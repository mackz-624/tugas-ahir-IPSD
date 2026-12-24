# Time-Windowed Earthquake Data Platform (Final Project IPDS — Group X)

Platform data engineering *end-to-end* berbasis cloud gratis untuk mengolah data aktivitas seismik dari **USGS Earthquake API** menggunakan **time window UTC terparameterisasi**, *data quality gate* & karantina anomali di **PySpark (Google Colab)**, gudang data multidimensi & *run audit* di **Supabase PostgreSQL**, serta dashboard analitik interaktif di **Streamlit Community Cloud**.

## Live Deployment & Tautan
- **Dashboard Streamlit Cloud:** https://tugas-ahir-ipsd-6xex9rhvfnyfunzps6frzp.streamlit.app/
- **Repository GitHub:** https://github.com/mackz-624/tugas-ahir-IPSD

## Tim & Pembagian Peran
| Nama | NIM | Role Utama |
| :--- | :--- | :--- |
| Mada Kumba Avicenna | L200240057 | Role 1: Ingestion & Time-Window Engineer (+ Role 4 bersama) |
| Satria Maulana Hidayat | L200240042 | Role 2: Spark & Warehouse Engineer (+ Role 4 bersama) |
| Faqih Indra Budiman | L200240024 | Role 3: Dashboard & Cloud Deployment Engineer & laporan (+ Role 4 bersama) |

## Arsitektur Singkat
`USGS FDSNWS REST API (HTTPS)` → `PySpark ETL di Google Colab (Chunking 24h UTC, Quality Gates, Feature Engineering)` → `Supabase PostgreSQL (IPv4 Session Pooler, Idempotent UPSERT ON CONFLICT)` → `Streamlit Community Cloud (st.secrets + Cache TTL 300s)`

## Struktur Repository
- `app.py` — Aplikasi dashboard Streamlit multi-tab dan multi-filter interaktif.
- `requirements.txt` — Dependensi Python untuk Streamlit Community Cloud.
- `schema.sql` — DDL PostgreSQL lengkap untuk 7 tabel warehouse & indeks.
- `README.md` — Dokumentasi proyek dan panduan menjalankan ulang.

## Skema Tabel Database (`schema.sql`)
1. `pipeline_run_audit` — Metadata dan status tiap eksekusi pipeline.
2. `fact_earthquakes` — Clean fact table level kejadian gempa (PK: `event_id`).
3. `fact_earthquakes_quarantine` — Record anomali/ditolak beserta aturan gagal dan `raw_payload` JSONB.
4. `agg_by_magnitude` — Agregasi berdasarkan tier magnitudo (`Minor`, `Light`, `Moderate`, `Strong`).
5. `agg_by_depth` — Agregasi berdasarkan zona kedalaman (`Shallow`, `Intermediate`, `Deep`).
6. `agg_daily_hourly_utc` — Tren jumlah & statistik gempa per tanggal dan jam UTC (`12 × 24 = 288` bucket).
7. `agg_by_region` — Ringkasan metrik gempa lintas 96 negara/wilayah hasil ekstraksi.

## Menjalankan Ulang secara Lokal / Cloud
1. Eksekusi `schema.sql` pada SQL Editor Supabase untuk menyiapkan 7 tabel dan indeks.
2. Simpan URI **Session Pooler (IPv4)** Supabase pada **Colab Secrets** dengan key `DB_URI`, lalu jalankan notebook ETL (`FinalProject_IPSD_GroupX.ipynb`) dari Cell 1 hingga Cell 6.
3. Untuk dashboard, deploy `app.py` melalui Streamlit Community Cloud dan tambahkan `DB_URI = "postgresql://..."` di **Settings → Secrets**.

## Ringkasan Hasil Dataset (Window `2026-12-01T00:00:00Z` s/d `2026-12-12T23:59:59Z`)
- **Total raw:** 4.777 event (12 chunk harian, 0 overlap batas chunk)
- **Clean (`fact_earthquakes`):** 4.559 event (95,44%), 0 duplikat `event_id` setelah re-run
- **Quarantined (`fact_earthquakes_quarantine`):** 218 event/run (`NEGATIVE_OR_NULL_MAGNITUDE`: 141; `NEGATIVE_OR_NULL_DEPTH`: 77)
- **Run audit:** 2 eksekusi berstatus `SUCCESS` (`241,56 s` dan `36,0 s`)

penutup
Wasallamualaikum wr.wb
