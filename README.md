# Sawahku (sinergi_devan_dashboard)

## Ringkasan

Sawahku adalah aplikasi web untuk memantau kesehatan sawah dari foto drone. Pengguna mengunggah foto JPEG atau GeoTIFF, model Pix2Pix membuat NDVI sintetis, lalu aplikasi menampilkan persentase tiap kelas kesehatan, luas lahan dan peta. Backend FastAPI dengan PostgreSQL + PostGIS dan worker terpisah; frontend berupa halaman statis berbahasa Indonesia tanpa langkah build. Proyek ini adalah bagian dari tugas akhir; NDVI yang ditampilkan bukan reflektansi multispektral terkalibrasi.

## Menjalankan secara lokal

Panduan langkah demi langkah (PostgreSQL portabel, backend, worker, pemeriksaan database): [docs/RUNNING-LOCALLY.md](docs/RUNNING-LOCALLY.md).

Singkatnya, dari folder `backend/` dengan PostgreSQL sudah berjalan:

```bash
cp .env.example .env                                    # sekali saja, lalu isi nilai CHANGE_ME
venv/Scripts/python.exe -m alembic upgrade head
venv/Scripts/python.exe -m app.cli seed
venv/Scripts/python.exe -m app.cli create-admin
venv/Scripts/python.exe -m uvicorn app.main:app         # http://localhost:8000
```

Jangan commit `backend/.env` atau menempelkan isinya di mana pun.

## Tes dan lint

```bash
cd backend && venv/Scripts/python.exe -m pytest -q      # butuh database sawahku_test
cd frontend && node --test && node_modules/.bin/eslint .
backend/venv/Scripts/ruff check backend/app backend/tests scripts
backend/venv/Scripts/ruff format --check backend/app backend/tests scripts
```

## Deploy

Langkah deploy pertama, deploy rutin, rollback, backup dan restore ada di [docs/runbook.md](docs/runbook.md). File deploy ada di folder `deploy/`.

## Dokumen

- [Traceability](docs/traceability.md): kebutuhan, endpoint, tes, bagian skripsi.
- [Runbook](docs/runbook.md)
- [Catatan keputusan arsitektur (ADR)](docs/adr/): 0001 sampai 0012.
- [Changelog](CHANGELOG.md)
