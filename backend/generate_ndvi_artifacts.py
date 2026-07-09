"""
generate_ndvi_artifacts.py
Retroactively generate _ndvi.png colormap and _ndvi_stats.json for all images
that have matching MS_NIR and MS_R band files in citra_database/.

Run once:
    cd backend
    venv\Scripts\activate
    python generate_ndvi_artifacts.py
"""
import sys, os, re, glob, json

sys.path.insert(0, os.path.dirname(__file__))
from database import SessionLocal
from models import Image

UPLOAD_DIR   = os.path.join(os.path.dirname(__file__), "uploads")
CITRA_DB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "citra_database")


def find_band(base_name, band_folder, band_suffix, max_seconds=60):
    from datetime import datetime
    band_dir = os.path.join(CITRA_DB_DIR, band_folder)
    if not os.path.isdir(band_dir):
        return None

    # Exact match
    pattern = os.path.join(band_dir, f"{base_name}_{band_suffix}.*")
    matches = glob.glob(pattern)
    if matches:
        return matches[0]

    # Fuzzy timestamp match
    ts = re.search(r'(\d{14})', base_name)
    if not ts:
        return None
    try:
        target_dt = datetime.strptime(ts.group(1), '%Y%m%d%H%M%S')
    except ValueError:
        return None

    best_path, best_delta = None, float('inf')
    for fname in os.listdir(band_dir):
        if f'_{band_suffix}' not in fname.upper():
            continue
        fm = re.search(r'(\d{14})', fname)
        if not fm:
            continue
        try:
            file_dt = datetime.strptime(fm.group(1), '%Y%m%d%H%M%S')
            delta = abs((file_dt - target_dt).total_seconds())
            if delta < best_delta:
                best_delta, best_path = delta, os.path.join(band_dir, fname)
        except ValueError:
            continue

    if best_path and best_delta <= max_seconds:
        print(f"  [fuzzy] {band_suffix}: {os.path.basename(best_path)} (delta {best_delta:.0f}s)")
        return best_path
    return None


def generate_colormap_and_stats(nir_path, red_path, output_path):
    import numpy as np
    from PIL import Image as PILImage

    nir = np.array(PILImage.open(nir_path), dtype=np.float32)
    red = np.array(PILImage.open(red_path), dtype=np.float32)
    if nir.ndim == 3: nir = nir[:, :, 0]
    if red.ndim == 3: red = red[:, :, 0]

    denom = nir + red
    with np.errstate(invalid='ignore', divide='ignore'):
        ndvi = np.where(denom > 0, (nir - red) / denom, np.nan)

    # RdYlGn colormap
    stops = np.array([
        [215, 25,  28 ],
        [253, 174, 97 ],
        [255, 255, 191],
        [166, 217, 106],
        [26,  150, 65 ],
    ], dtype=np.float32)

    t = np.clip((ndvi + 1.0) / 2.0, 0, 1)
    t4 = t * 4
    idx = np.clip(np.floor(t4).astype(int), 0, 3)
    frac = (t4 - idx)[..., np.newaxis]
    rgb = (stops[idx] + frac * (stops[np.minimum(idx + 1, 4)] - stops[idx])).astype(np.uint8)
    alpha = np.where(np.isnan(ndvi) | (denom <= 0), 0, 210).astype(np.uint8)
    rgba = np.concatenate([rgb, alpha[..., np.newaxis]], axis=2)

    img_pil = PILImage.fromarray(rgba, 'RGBA')
    w, h = img_pil.size
    if max(w, h) > 2048:
        scale = 2048 / max(w, h)
        img_pil = img_pil.resize((int(w * scale), int(h * scale)), PILImage.LANCZOS)

    img_pil.save(output_path, 'PNG')
    print(f"  [colormap] saved {img_pil.size[0]}x{img_pil.size[1]}px")

    # Compute NDVI class percentages
    valid_mask = np.isfinite(ndvi) & (denom > 0)
    valid_px = ndvi[valid_mask]
    total = valid_px.size
    if total > 0:
        def pct(mask): return round(float(np.sum(mask) / total * 100), 2)
        stats = {
            "non_veg":  pct(valid_px < 0.0),
            "sparse":   pct((valid_px >= 0.0) & (valid_px < 0.33)),
            "moderate": pct((valid_px >= 0.33) & (valid_px < 0.66)),
            "dense":    pct(valid_px >= 0.66),
            "total_px": int(total),
        }
        stats_path = output_path.replace('_ndvi.png', '_ndvi_stats.json')
        with open(stats_path, 'w') as f:
            json.dump(stats, f)
        print(f"  [stats]   {stats}")
        return stats
    return None


def main():
    db = SessionLocal()
    try:
        images = db.query(Image).all()
        print(f"Found {len(images)} image(s) in DB.\n")

        processed = 0
        skipped   = 0

        for img in images:
            orig = img.original_filename or ""
            stem = os.path.splitext(orig)[0]
            base_name = re.sub(r'[_-][Dd]$', '', stem)

            nir_path = find_band(base_name, 'MS_NIR', 'MS_NIR')
            red_path = find_band(base_name, 'MS_R',   'MS_R')

            if not (nir_path and red_path):
                print(f"[{img.id}] {orig} -> no bands, skip")
                skipped += 1
                continue

            stored_stem  = os.path.splitext(img.stored_filename)[0]
            ndvi_png     = os.path.join(UPLOAD_DIR, stored_stem + '_ndvi.png')
            ndvi_stats   = os.path.join(UPLOAD_DIR, stored_stem + '_ndvi_stats.json')

            if os.path.exists(ndvi_stats):
                # Stats already generated — still patch damage_percent if needed
                if img.field_id is not None:
                    from models import Field as _Field
                    _field = db.query(_Field).filter(_Field.id == img.field_id).first()
                    if _field and _field.damage_percent == 0.0:
                        with open(ndvi_stats) as _f:
                            _s = json.load(_f)
                        _field.damage_percent = _s.get('non_veg', 0.0)
                        db.commit()
                        print(f"[{img.id}] {orig} -> stats exist, patched damage_percent={_field.damage_percent}%")
                    else:
                        print(f"[{img.id}] {orig} -> stats already exist, skip")
                skipped += 1
                continue

            print(f"[{img.id}] {orig}")
            print(f"  NIR: {nir_path}")
            print(f"  RED: {red_path}")
            try:
                stats = generate_colormap_and_stats(nir_path, red_path, ndvi_png)

                # Patch field's damage_percent and enrich stats with ha per class
                if stats and img.field_id is not None:
                    from models import Field
                    import math as _math
                    field = db.query(Field).filter(Field.id == img.field_id).first()
                    if field:
                        old_dmg = field.damage_percent
                        field.damage_percent = stats['non_veg']
                        db.commit()
                        print(f"  [field {field.id}] damage_percent: {old_dmg} -> {stats['non_veg']}%")

                        # Compute field area from coords and add ha per class to stats JSON
                        if field.coords_json:
                            coords = json.loads(field.coords_json)
                            n = len(coords)
                            if n >= 3:
                                R = 6371000
                                area = 0.0
                                for i in range(n):
                                    j = (i + 1) % n
                                    lat1 = coords[i][0] * _math.pi / 180
                                    lat2 = coords[j][0] * _math.pi / 180
                                    dLng = (coords[j][1] - coords[i][1]) * _math.pi / 180
                                    area += dLng * (2 + _math.sin(lat1) + _math.sin(lat2))
                                field_area_ha = round(abs(area * R * R / 2) / 10000, 6)
                                stats_path = ndvi_png.replace('_ndvi.png', '_ndvi_stats.json')
                                if os.path.exists(stats_path):
                                    stats['field_area_ha'] = field_area_ha
                                    for key in ('non_veg', 'sparse', 'moderate', 'dense'):
                                        if key in stats:
                                            stats[key + '_ha'] = round(stats[key] / 100 * field_area_ha, 6)
                                    with open(stats_path, 'w') as _f:
                                        json.dump(stats, _f)
                                    print(f"  [field {field.id}] stats enriched: area={field_area_ha:.4f} ha")
                processed += 1
            except Exception as e:
                print(f"  ERROR: {e}")

        print(f"\nDone. Processed: {processed}, Skipped: {skipped}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
