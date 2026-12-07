# sinergi_devan_dashboard

## Database lokal (PostgreSQL + PostGIS)

PostgreSQL 16 + PostGIS 3.5 portabel di `E:	ools\pgsql16` (data: `E:\pgdata\sawahku`, port 5432, hanya localhost). Tanpa service; jalankan manual:

```powershell
powershell -File scripts\pg-start.ps1   # start (aman jika sudah berjalan)
powershell -File scripts\pg-stop.ps1    # stop
```

Kredensial ada di `backend/.env` (lihat `backend/.env.example`).
