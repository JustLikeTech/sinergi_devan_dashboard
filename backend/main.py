"""
main.py — Entry point FastAPI untuk Sawah/Edamame Monitoring System

Jalankan dengan:
    cd backend
    python -m uvicorn main:app --reload

Lalu buka:
    http://localhost:8000/api/health    → cek status server
    http://localhost:8000/docs          → dokumentasi API otomatis (Swagger UI)
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import Base, engine

# Import models EXPLICITLY supaya SQLAlchemy tahu tabel apa saja yang perlu dibuat.
# Tanpa import ini, Base.metadata kosong dan create_all() tidak membuat tabel apapun.
from models import User, Field, Image  # noqa: F401

from routers import auth as auth_router
from routers import fields as fields_router
from routers import images as images_router

# ---- Buat semua tabel di database (jika belum ada) ----
# Ini akan membuat file data.db dan tabel 'users' di dalamnya.
print("[startup] Creating database tables...")
print("[startup] Known tables:", list(Base.metadata.tables.keys()))
Base.metadata.create_all(bind=engine)
print("[startup] Done. Tables created successfully.")

# ---- Inisialisasi FastAPI ----
app = FastAPI(
    title="Sawah Monitoring API",
    description="Backend untuk sistem monitoring lahan sawah & edamame",
    version="0.4.0"
)

# ---- CORS: izinkan frontend (file:// dan localhost) ----
# Untuk development lokal. Di production, ganti dengan domain yang spesifik.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost",
        "http://localhost:3000",
        "http://localhost:5500",
        "http://127.0.0.1",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5500",
        "null",  # untuk file:// origin (buka index.html langsung)
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---- Router ----
app.include_router(auth_router.router)
app.include_router(fields_router.router)
app.include_router(images_router.router)


# ---- Health check endpoint ----
@app.get("/api/health")
def health_check():
    """
    Endpoint sederhana untuk memastikan server berjalan.
    Response: {"status": "ok", "version": "0.2.0"}
    """
    return {"status": "ok", "version": "0.4.0"}