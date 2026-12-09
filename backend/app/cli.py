"""Operator commands: python -m app.cli {seed,create-admin,load-samples} [--db test]."""

import argparse
import hashlib
import os
import re
import sys
from datetime import UTC, datetime
from decimal import Decimal

from dotenv import dotenv_values
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR, get_settings
from app.models import AppSetting, CameraProfile, HealthClass, HealthClassScheme, ModelVersion, NdviAnalysis, User

SCHEMES = {
    "model_v4_5": (
        "Model V4.5 (5 kelas)",
        "Pix2Pix V4 training config",
        True,
        [
            ("sangat_sehat", "Sangat Sehat", "0.60", "1.00", "#1a9850", False),
            ("sehat", "Sehat", "0.40", "0.60", "#91cf60", False),
            ("kurang_sehat", "Kurang Sehat", "0.20", "0.40", "#fee08b", False),
            ("rusak", "Rusak", "0.00", "0.20", "#d73027", True),
            ("non_vegetasi", "Non Vegetasi", "-1.00", "0.00", "#8c8c8c", False),
        ],
    ),
    "thesis_4": (
        "Skripsi (4 kelas)",
        "PA files Batasan Masalah",
        False,
        [
            ("sangat_sehat", "Sangat Sehat", "0.66", "1.00", "#1a9850", False),
            ("sehat", "Sehat", "0.33", "0.66", "#91cf60", False),
            ("kurang_sehat", "Kurang Sehat", "0.00", "0.33", "#fee08b", False),
            ("rusak", "Rusak", "-1.00", "0.00", "#d73027", True),
        ],
    ),
}

# Mapping confirmed by checkpoint inspection (InstanceNorm d1..d8 = best_G.pth = V4;
# BatchNorm e1..out = best_model.pth = V3). There is no display-name column: V3's goes in notes.
MODELS = [
    dict(
        name="pix2pix_v4",
        family="pix2pix",
        checkpoint_path="checkpoints/best_G.pth",
        input_size_px=256,
        tile_overlap_px=32,
        ndvi_range="-1..1",
        is_default=True,
        is_selectable=True,
        scheme="model_v4_5",
        supported_tile_sizes=[256],
        notes="best epoch 125",
    ),
    dict(
        name="pix2pix_v3",
        family="pix2pix",
        checkpoint_path="checkpoints/best_model.pth",
        input_size_px=256,
        tile_overlap_px=32,
        ndvi_range="-1..1",
        is_default=False,
        is_selectable=True,
        scheme="thesis_4",
        supported_tile_sizes=[256],
        notes="Pix2Pix V3 · 4 kelas",
    ),
    dict(
        name="cyclegan_v2_2",
        family="cyclegan",
        checkpoint_path="checkpoints/cyclegan/latest_net_G_A.pth",
        input_size_px=256,
        tile_overlap_px=32,
        ndvi_range="-1..1",
        is_default=False,
        is_selectable=False,
        scheme="model_v4_5",
        supported_tile_sizes=[256],
        notes="comparison only",
    ),
]

CAMERAS = [
    dict(
        model="DJI Phantom 3 Standard",
        sensor_width_mm=Decimal("6.17"),
        sensor_height_mm=Decimal("4.55"),
        focal_length_mm=Decimal("3.61"),
        image_width_px=4000,
        image_height_px=3000,
        notes='1/2.3" sensor',
    ),
    dict(
        model="DJI Mavic 3M RGB",
        sensor_width_mm=Decimal("17.3"),
        sensor_height_mm=Decimal("13.0"),
        focal_length_mm=Decimal("12.29"),
        image_width_px=5280,
        image_height_px=3956,
        notes='4/3" sensor',
    ),
]

SETTINGS = {
    "max_upload_mb": 30,
    "max_batch_files": 50,
    "max_avatar_mb": 2,
    "default_tile_overlap_px": 32,
    "maintenance_message": None,
    "dashboard_alert_rules": {"damaged_pct_above": 20, "damaged_pct_increase": 10},
    "legal_versions": {"privacy_notice": "2026-12-07", "terms_of_use": "2026-12-07", "cookie_policy": "2026-12-07"},
    "otp": {"ttl_seconds": 300, "resend_seconds": 60, "max_sends_per_hour": 5},
    "trusted_device_days": 30,
    "lockout": {"max_failures": 5, "window_minutes": 15, "lock_minutes": 5},
    "map_tile_url": {
        "default": {
            "name": "Esri World Imagery",
            "maxZoom": 19,
            "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            "attribution": "Tiles © Esri",
        },
        "osm": {
            "name": "OpenStreetMap",
            "maxZoom": 19,
            "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "attribution": "© OpenStreetMap contributors",
        },
    },
}


def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _upsert(db: Session, model, where: dict, values: dict, keep: tuple = ()):
    """Insert or update; columns in `keep` are only set on insert (operator edits survive)."""
    row = db.scalar(select(model).filter_by(**where))
    if row is None:
        row = model(**where)
        db.add(row)
    else:
        values = {k: v for k, v in values.items() if k not in keep}
    for k, v in values.items():
        setattr(row, k, v)
    db.flush()
    return row


def seed(db: Session) -> None:
    """Idempotent reference data; the caller commits."""
    scheme_ids = {}
    for code, (name, source, active, classes) in SCHEMES.items():
        scheme = _upsert(
            db,
            HealthClassScheme,
            {"code": code},
            {"name": name, "source_citation": source, "is_active": active},
            keep=("is_active",),
        )
        scheme_ids[code] = scheme.id
        for order, (ccode, label, lo, hi, color, damaged) in enumerate(classes, start=1):
            _upsert(
                db,
                HealthClass,
                {"scheme_id": scheme.id, "code": ccode},
                {
                    "label_id": label,
                    "ndvi_min": Decimal(lo),
                    "ndvi_max": Decimal(hi),
                    "color_hex": color,
                    "is_damaged": damaged,
                    "sort_order": order,
                },
            )
    for m in MODELS:
        m = dict(m)
        m["scheme_id"] = scheme_ids[m.pop("scheme")]
        ckpt = BACKEND_DIR / m["checkpoint_path"]
        if ckpt.is_file():  # a missing checkpoint never wipes a stored hash
            m["checkpoint_sha256"] = _sha256(ckpt)
        _upsert(db, ModelVersion, {"name": m.pop("name")}, {"metrics": {}, **m}, keep=("metrics",))
    for c in CAMERAS:
        _upsert(db, CameraProfile, {"model": c["model"]}, c)
    for key, value in SETTINGS.items():
        _upsert(db, AppSetting, {"key": key}, {"value": value}, keep=("value",))


PHONE_RE = re.compile(r"^\+62[0-9]{8,13}$")


def _check_password(pw: str) -> None:
    rules = [
        (len(pw) >= 8, "minimal 8 karakter"),
        (re.search(r"[A-Z]", pw), "huruf besar"),
        (re.search(r"[a-z]", pw), "huruf kecil"),
        (re.search(r"[0-9]", pw), "angka"),
        (re.search(r"[^A-Za-z0-9]", pw), "simbol"),
    ]
    missing = [msg for ok, msg in rules if not ok]
    if missing:
        raise ValueError(
            "Password harus mengandung: "
            + ", ".join(missing)
            + " (min 8 karakter, huruf besar, huruf kecil, angka, simbol)"
        )


def create_admin(db: Session, username: str, email: str, phone: str, password: str) -> User:
    if not PHONE_RE.match(phone or ""):
        raise ValueError("Nomor telepon harus format E.164 Indonesia: +62 diikuti 8-13 digit")
    _check_password(password)
    if db.scalar(select(User).where(User.username == username)):
        raise SystemExit("Admin sudah ada")
    from app.security import hash_password

    now = datetime.now(UTC)
    user = User(
        username=username,
        email=email,
        phone=phone,
        full_name="Administrator",
        password_hash=hash_password(password),
        user_type="petani",
        role="admin",
        status="active",
        email_verified_at=now,
        phone_verified_at=now,
        age_confirmed_at=now,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # message only: str(exc) would carry SQL parameters (password hash)
        raise SystemExit("Admin gagal dibuat: username, email, atau nomor telepon sudah dipakai") from None
    return user


def load_samples(db: Session, folder, username: str, analyze: bool = False) -> tuple[int, int, int]:
    """Store every *.JPG in `folder` for `username` via the upload service; returns
    (stored, duplicates, queued). Re-runs add nothing; an image that has an analysis gets no second."""
    import asyncio
    from pathlib import Path

    from fastapi import UploadFile

    from app.api.images import store_jpeg
    from app.services.analyses import queue_analysis

    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        raise SystemExit(f"Pengguna '{username}' tidak ditemukan")
    stored = dupes = queued = 0
    for path in sorted(p for p in Path(folder).iterdir() if p.suffix.lower() == ".jpg"):
        with open(path, "rb") as f:
            img, created = asyncio.run(store_jpeg(db, user, UploadFile(file=f, filename=path.name)))
        stored, dupes = stored + created, dupes + (not created)
        if analyze and not db.scalar(select(NdviAnalysis.id).where(NdviAnalysis.image_id == img.id).limit(1)):
            queue_analysis(db, user, image=img)
            db.commit()
            queued += 1
    return stored, dupes, queued


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("seed", "create-admin"):
        sub.add_parser(name).add_argument("--db", choices=["dev", "test"], default="dev")
    ls = sub.add_parser("load-samples")
    ls.add_argument("folder")
    ls.add_argument("--user", required=True, help="username pemilik foto")
    ls.add_argument("--analyze", action="store_true", help="antrekan analisis untuk tiap foto")
    args = ap.parse_args(argv)

    if args.cmd == "load-samples":
        from app.db import SessionLocal

        with SessionLocal() as db:
            print(
                "Tersimpan {}, duplikat {}, analisis diantre {}".format(
                    *load_samples(db, args.folder, args.user, args.analyze)
                )
            )
        return 0
    s = get_settings()
    url = s.owner_test_database_url if args.db == "test" else s.owner_database_url
    if not url:
        sys.exit("OWNER_DATABASE_URL / OWNER_TEST_DATABASE_URL belum diatur")
    engine = create_engine(url)
    with Session(engine) as db:
        try:
            if args.cmd == "seed":
                seed(db)
                print("Seed selesai")
            else:
                env = {**dotenv_values(BACKEND_DIR / ".env"), **os.environ}
                keys = ("ADMIN_USERNAME", "ADMIN_EMAIL", "ADMIN_PHONE", "ADMIN_PASSWORD")
                missing = [k for k in keys if not env.get(k)]
                if missing:
                    sys.exit("Variabel belum diatur: " + ", ".join(missing))
                create_admin(db, *(env[k] for k in keys))
                print("Admin dibuat")
            db.commit()
        except ValueError as e:
            sys.exit(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
