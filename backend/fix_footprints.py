"""
fix_footprints.py — one-shot repair.

Recompute each field's polygon footprint from its linked image metadata using
the corrected focal-length logic (CalibratedFocalLength bug fix). Existing
fields created before the fix have ~0.2 m footprints; this rebuilds them.

Run once, from backend/:
    venv\\Scripts\\python fix_footprints.py     (Windows)
    venv/bin/python fix_footprints.py           (Linux/Mac)

Note: CalibratedFocalLength isn't stored in the DB, so this uses the camera
spec focal (e.g. M3M = 12.29 mm). That yields the correct ~tens-of-metres
footprint. Re-uploading would give the same result.
"""

from __future__ import annotations

import json

from database import SessionLocal
from models import Field, Image
from routers.images import calc_footprint


def main():
    db = SessionLocal()
    fixed = 0
    skipped = 0
    try:
        for f in db.query(Field).all():
            img = (
                db.query(Image)
                .filter(
                    Image.field_id == f.id,
                    Image.latitude.isnot(None),
                    Image.longitude.isnot(None),
                )
                .first()
            )
            if not img:
                print(f"[skip] field {f.id} ({f.name}) — no linked image with GPS")
                skipped += 1
                continue

            exif = {
                "latitude": img.latitude,
                "longitude": img.longitude,
                "altitude": img.altitude,
                "flight_altitude": img.flight_altitude,
                "camera_model": img.camera_model,
                "gimbal_yaw": img.gimbal_yaw,
                "image_width": img.image_width,
                # calibrated_focal not persisted → calc_footprint falls back to spec focal
            }
            fp = calc_footprint(exif)
            if not fp:
                print(f"[skip] field {f.id} ({f.name}) — cannot calc footprint (alt/camera?)")
                skipped += 1
                continue

            f.coords_json = json.dumps(fp["coords"])
            fixed += 1
            print(f"[fix]  field {f.id} ({f.name}) -> "
                  f"{fp['ground_w']:.0f}m x {fp['ground_h']:.0f}m")

        db.commit()
        print(f"\nDone. Fixed {fixed} field(s), skipped {skipped}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
