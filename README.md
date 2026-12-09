# sinergi_devan_dashboard

Panduan langkah demi langkah untuk menjalankan dan memeriksa situs serta database di PC ini: [docs/RUNNING-LOCALLY.md](docs/RUNNING-LOCALLY.md).

## Database lokal (PostgreSQL + PostGIS)

PostgreSQL 16 + PostGIS 3.5 portabel di `E:\tools\pgsql16` (data: `E:\pgdata\sawahku`, port 5432, hanya localhost). Tanpa service; jalankan manual:

```powershell
powershell -File scripts\pg-start.ps1   # start (aman jika sudah berjalan)
powershell -File scripts\pg-stop.ps1    # stop
```

Kredensial ada di `backend/.env` (lihat `backend/.env.example`).

## Menjalankan aplikasi (backend + frontend lama, satu origin)

Dari folder `backend/` (PowerShell atau Git Bash), dengan PostgreSQL sudah berjalan:

```bash
cp .env.example .env                                    # sekali saja, lalu isi nilai CHANGE_ME
venv/Scripts/python.exe -m alembic upgrade head         # buat/upgrade skema database
venv/Scripts/python.exe -m app.cli seed                 # data referensi (skema kelas, model, kamera)
venv/Scripts/python.exe -m app.cli create-admin         # akun admin dari ADMIN_* di .env
venv/Scripts/python.exe -m uvicorn app.main:app         # server di http://localhost:8000
```

Buka **http://localhost:8000/** (frontend), **http://localhost:8000/api/health**
(`{"status":"ok","db":"ok",...}`) atau **http://localhost:8000/docs** (Swagger UI).

Foto dan hasil olahan disimpan di `UPLOAD_DIR` (default `backend/storage/`, tidak di-commit).
`backend/uploads/` dan `backend/data.db` adalah arsip prototipe SQLite lama dan tidak dipakai lagi.

Tes: `venv/Scripts/python.exe -m pytest` (butuh database `sawahku_test`, lihat `OWNER_TEST_DATABASE_URL`).
