# Omni-Invest Sentinel

Backend Python: pipeline **Scavenger → Analyst → Messenger** + Flask API untuk
dashboard. Referensi lengkap: `BACKEND_CONTEXT.md`.

## REST API

Semua respons pakai envelope `{ "status": "ok", "data": ... }`.

| Method | Endpoint               | Deskripsi |
|--------|------------------------|-----------|
| GET    | `/api/portfolio`       | Portfolio (local JSON primary, fallback Firestore) |
| POST   | `/api/portfolio`       | Simpan portfolio + auto-trigger pipeline |
| GET    | `/api/market`          | Harga pasar terbaru (Firestore `market_data/latest`) |
| GET    | `/api/report`          | Analyst report + sinyal (Firestore `analyst_report/latest`) |
| GET    | `/api/transactions`    | Riwayat transaksi (50 terakhir) |
| POST   | `/api/transactions`    | Tambah transaksi + update avg cost + auto-trigger pipeline |
| POST   | `/api/run`             | Trigger pipeline manual (async, background) |
| GET    | `/api/run/status`      | Status pipeline manual (dipolling frontend) |
| GET    | `/api/portfolio-history` | **Snapshot harian nilai portofolio** (lihat bawah) |
| GET    | `/api/gold-history`    | Historis harga emas harian (`data/gold_history.json`) |
| GET    | `/api/watchlist`       | Daftar saham & reksa dipantau |
| POST   | `/api/watchlist`       | Update watchlist |
| POST   | `/api/validate-ticker` | Validasi ticker saham Yahoo Finance |

### `GET /api/portfolio-history?days=30`

Snapshot harian nilai portofolio untuk UI kiosk 1080p (kontrak:
`docs/handoff/kiosk-data-api.md` di repo `omni-invest-dashboard`).

- `days`: default 30, maks 365 (di-clamp, bukan error).
- Respons: `{ "status": "ok", "data": [...] }`, urut tanggal **naik**,
  maks `days` entri terakhir. Tanggal tanpa snapshot tidak diisi buatan.
- Bentuk tiap entri: `{ date, total_nilai, total_modal, total_pl, total_pl_pct,
  per_kelas: { emas, saham, reksa, valas: { nilai, pl_pct } } }` — angka dari
  hasil analyst yang sama dengan `/api/report`.
- Penyimpanan: `data/portfolio_history.json` (local-first, tulis atomik).
- Snapshot ditulis otomatis oleh `analyst/history.py → save_daily_snapshot()`
  setiap kali `main.run()` sukses lewat fase Analyst (cron, `/api/run` manual,
  dan auto-trigger pasca transaksi/save portfolio). Upsert per tanggal WIB —
  run terakhir di hari itu yang menang.
