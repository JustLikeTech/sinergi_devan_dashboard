# Sawah Monitoring System — Backend

Backend API untuk sistem monitoring lahan sawah dan edamame.
Dibangun dengan **FastAPI** + **SQLite**.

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
python -m uvicorn main:app --reload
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
python -m uvicorn main:app --reload
```

---

## Struktur File

```
backend/
├── main.py              ← Entry point FastAPI
├── database.py          ← Koneksi SQLite
├── requirements.txt     ← Daftar dependencies
├── README.md            ← File ini
├── .gitignore
├── data.db              ← Database SQLite (otomatis dibuat)
├── routers/             ← Endpoint API (akan diisi di tahap B2+)
│   └── __init__.py
└── uploads/             ← Penyimpanan gambar (akan diisi di tahap B5)
    └── .gitkeep
```

---

## Catatan

- File `data.db` dan isi folder `uploads/` tidak di-commit ke git
  (sudah di-gitignore).
- Flag `--reload` pada uvicorn artinya server otomatis restart
  saat ada perubahan kode. Jangan pakai di production.
- Frontend (`index.html`) untuk saat ini masih berdiri sendiri
  (belum terhubung ke backend). Integrasi dilakukan di tahap B3+.

### 6. Backend Config

## Setting SwaggerUI (BE)

- POST/api/auth/register

{
  "username": "pak_suwito",
  "email": "suwito@sawah.id",
  "password": "rahasia123",
  "full_name": "Pak Suwito",
  "role": "admin"
}

- POST /api/auth/login (Login)
{
  "username": "pak_suwito",
  "password": "rahasia123"
}

- Click the green "Authorize" button (with lock icon), 
- You should see a simple text box labeled "Value",
- Paste this exact token
  (e.g 
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJwYWtfc3V3aXRvIiwicm9sZSI6ImFkbWluIiwiZXhwIjoxNzc5OTU5NTUyfQ.4nQe1CnSzlseFGKPxloA9O4qrErofKcbWv2i_hHMDVQ")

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


