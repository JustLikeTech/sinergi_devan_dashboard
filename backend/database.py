"""
database.py — Koneksi SQLite via SQLAlchemy

File data.db akan dibuat otomatis saat server pertama kali jalan.
Lokasi: backend/data.db (di-gitignore).
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# SQLite file-based — satu file, zero setup.
# check_same_thread=False diperlukan karena FastAPI berjalan async/multi-thread.
SQLALCHEMY_DATABASE_URL = "sqlite:///./data.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """
    Dependency untuk FastAPI: buka session, yield ke endpoint,
    lalu tutup otomatis setelah request selesai.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()