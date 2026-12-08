# Sawah Monitoring System — Backend

Backend API untuk sistem monitoring lahan sawah dan edamame.
Dibangun dengan **FastAPI** + **PostgreSQL/PostGIS**.

---

## Prasyarat

- **Python 3.10+** (direkomendasikan 3.12–3.14)
- **pip** (biasanya sudah termasuk bersama Python)

Cek versi Python:

```bash
python --version
# atau
python3 --version
```

---

## Cara Menjalankan (Pertama Kali)

### 1. Buka terminal, masuk ke folder backend

```bash
cd /d E:\Devan\TA\Program\sinergi_devan\backend
```

### 2. Buat virtual environment (disarankan)

```bash
python -m venv venv
```

Aktifkan virtual environment:

- **Windows (PowerShell):**
  ```
  .\venv\Scripts\Activate.ps1
  ```
- **Windows (Command Prompt):**
  ```
  venv\Scripts\activate.bat
  ```
- **Mac/Linux:**
  ```
  source venv/bin/activate
  ```

Setelah aktif, prompt terminal akan berubah menjadi `(venv)`.

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Jalankan server

```bash
python -m uvicorn app.main:app --reload
```


Server akan berjalan di: **http://localhost:8000**

### 5. Cek apakah server berjalan

Buka browser, akses:

- **http://localhost:8000/api/health**
  Harus menampilkan: `{"status":"ok","version":"0.1.0"}`

- **http://localhost:8000/docs**
  Harus menampilkan halaman dokumentasi API otomatis (Swagger UI).

---

## Cara Menjalankan (Selanjutnya)

Setelah pertama kali setup selesai, cukup:

```bash
cd testluasan/backend
# Aktifkan venv (lihat langkah 2 di atas)
python -m uvicorn app.main:app --reload
```

---

## Struktur File

```
backend/
├── main.py              ← Entry point FastAPI
├── database.py          ← Koneksi PostgreSQL
├── requirements.txt     ← Daftar dependencies
├── README.md            ← File ini
├── .gitignore
├── routers/             ← Endpoint API (akan diisi di tahap B2+)
│   └── __init__.py
└── uploads/             ← Penyimpanan gambar (akan diisi di tahap B5)
    └── .gitkeep
```

---

## Catatan

- Isi folder `uploads/` tidak di-commit ke git
  (sudah di-gitignore).
- Flag `--reload` pada uvicorn artinya server otomatis restart
  saat ada perubahan kode. Jangan pakai di production.
- Frontend (`index.html`) untuk saat ini masih berdiri sendiri
  (belum terhubung ke backend). Integrasi dilakukan di tahap B3+.

### 6. Backend Config

Konfigurasi dibaca dari `backend/.env` (salin dari `backend/.env.example`
dan isi nilai sebenarnya). Jangan commit `.env`.

## Setting SwaggerUI (BE)

- POST/api/auth/register

{
  "username": "pak_suwito",
  "email": "suwito@sawah.id",
  "password": "<your-password>",
  "full_name": "Pak Suwito"
}

- POST /api/auth/login (Login)
{
  "username": "pak_suwito",
  "password": "<your-password>"
}

- Click the green "Authorize" button (with lock icon), 
- You should see a simple text box labeled "Value",
- Paste the `access_token` value returned by login

- POST /api/fields, Try it out

{
  "name": "Petak Sumber Agung A",
  "color": "#1D9E75",
  "farmer": "Pak Suwito",
  "crop_type": "rice",
  "variety": "IR64",
  "status": "growing",
  "location": "Sumber Agung Utara",
  "provinsi": "Jawa Timur",
  "kabupaten": "Sidoarjo",
  "kecamatan": "Wonoayu",
  "special_note": "Dekat saluran irigasi utama",
  "planted": "10 Jan 2025",
  "harvest": "10 Apr 2025",
  "yield_per_ha": 6.2,
  "avg_ndvi": 0.78,
  "damage_percent": 5,
  "damage_causes": [],
  "coords": [[-7.2510, 112.7080], [-7.2510, 112.7120], [-7.2540, 112.7120], [-7.2540, 112.7080]]
}



---

## API, Worker, dan Data Contoh (PostgreSQL)

Jalankan dari folder `backend` dengan Python di `venv`. Proses terpisah:

```bash
# 1. Skema + data referensi (sekali, atau setelah ada migrasi baru)
venv/Scripts/python -m alembic upgrade head
venv/Scripts/python -m app.cli seed

# 2. API
venv/Scripts/python -m uvicorn app.main:app --reload

# 3. Worker (proses terpisah; mengerjakan antrean analisis NDVI)
venv/Scripts/python -m app.worker           # berjalan terus sampai Ctrl+C
venv/Scripts/python -m app.worker --once    # kosongkan antrean lalu berhenti
```

API tidak menjalankan inferensi; analisis hanya berjalan di worker. Jalankan tepat satu
proses worker (retry dengan beberapa worker dapat menjalankan satu analisis dua kali; ditunda ke M6).
Mulai uvicorn dan worker dengan `TMP` dan `TEMP` diarahkan ke folder di drive E: (Starlette menampung
unggahan besar di folder temp sistem, yang bisa penuh), misalnya `set TMP=E:/tmp` dan `set TEMP=E:/tmp`. Analisis berstatus
`running` tanpa detak selama 15 menit ditandai `failed` dan bisa diulang lewat `POST /retry`.

### Memuat foto contoh

```bash
venv/Scripts/python -m app.cli load-samples <folder> --user <username> [--analyze]
```

Menyimpan setiap `*.JPG` di folder lewat layanan unggah yang sama dengan API. Dijalankan
ulang aman: foto yang sama (sha256) tidak digandakan dan tidak diantre analisis kedua.
`--analyze` mengantre satu analisis per foto; jalankan worker untuk memprosesnya.

### Variabel lingkungan (`backend/.env`, nama saja)

Salin `backend/.env.example`. Wajib: `DATABASE_URL`, `JWT_SECRET`, `OTP_HMAC_KEY`.
Unggahan: `UPLOAD_DIR`, `MAX_UPLOAD_MB`, `MAX_GEOTIFF_MB`. Model: `PIX2PIX_V4_CHECKPOINT`,
`PIX2PIX_V3_CHECKPOINT`, `CYCLEGAN_CHECKPOINT`. Operator (seed/admin/tes): `OWNER_DATABASE_URL`,
`TEST_DATABASE_URL`, `OWNER_TEST_DATABASE_URL`, `ENV`, `ADMIN_USERNAME`, `ADMIN_EMAIL`,
`ADMIN_PHONE`, `ADMIN_PASSWORD`. Lainnya: `JWT_TTL_HOURS`, `ALLOWED_ORIGINS`, `PUBLIC_BASE_URL`,
`SMTP_*`, `WHATSAPP_*`, `OTP_*`, `TRUSTED_DEVICE_DAYS`. Jumlah thread torch worker: `TORCH_THREADS`.
