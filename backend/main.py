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
from models import User, Field, Image, OrthoMosaic, SubPlot  # noqa: F401

from routers import auth as auth_router
from routers import fields as fields_router
from routers import images as images_router
from routers import orthomosaic as orthomosaic_router
from routers import subplots as subplots_router
from routers.synthetic_ndvi import router as synthetic_ndvi_router
from routers.cyclegan_ndvi import router as cyclegan_ndvi_router

# ---- Buat semua tabel di database (jika belum ada) ----
# Ini akan membuat file data.db dan tabel 'users' di dalamnya.
print("[startup] Creating database tables...")
print("[startup] Known tables:", list(Base.metadata.tables.keys()))
Base.metadata.create_all(bind=engine)
print("[startup] Done. Tables created successfully.")

# ---- Lightweight migration: tambah kolom baru ke tabel lama tanpa Alembic ----
with engine.connect() as _conn:
    _cols = [r[1] for r in _conn.exec_driver_sql("PRAGMA table_info(fields)").fetchall()]
    if "ndvi_class_json" not in _cols:
        print("[startup] Migrating: adding fields.ndvi_class_json")
        _conn.exec_driver_sql("ALTER TABLE fields ADD COLUMN ndvi_class_json TEXT")
        _conn.commit()

    if "damage_hotspots_json" not in _cols:
        print("[startup] Migrating: adding fields.damage_hotspots_json")
        _conn.exec_driver_sql("ALTER TABLE fields ADD COLUMN damage_hotspots_json TEXT")
        _conn.commit()

    _ortho_cols = [r[1] for r in _conn.exec_driver_sql("PRAGMA table_info(orthomosaics)").fetchall()]
    if "field_id" not in _ortho_cols:
        print("[startup] Migrating: adding orthomosaics.field_id")
        _conn.exec_driver_sql("ALTER TABLE orthomosaics ADD COLUMN field_id INTEGER")
        _conn.commit()

    _subplot_cols = [r[1] for r in _conn.exec_driver_sql("PRAGMA table_info(subplots)").fetchall()]
    if _subplot_cols and "derived_field_id" not in _subplot_cols:
        print("[startup] Migrating: adding subplots.derived_field_id")
        _conn.exec_driver_sql("ALTER TABLE subplots ADD COLUMN derived_field_id INTEGER")
        _conn.commit()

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
app.include_router(orthomosaic_router.router)
app.include_router(subplots_router.router)
app.include_router(synthetic_ndvi_router)
app.include_router(cyclegan_ndvi_router)


# ---- Health check endpoint ----
@app.get("/api/health")
def health_check():
    """
    Endpoint sederhana untuk memastikan server berjalan.
    Response: {"status": "ok", "version": "0.2.0"}
    """
    return {"status": "ok", "version": "0.4.0"}