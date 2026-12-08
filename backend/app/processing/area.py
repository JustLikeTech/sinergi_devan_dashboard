"""Total area of the analysed region: the first source that applies wins."""

import logging

from pyproj import Transformer

from app.processing.metadata import gsd_from_numbers

log = logging.getLogger(__name__)

WARNING_NO_AREA = "Luas tidak dapat dihitung: metadata foto tidak lengkap. Ditampilkan persentase saja."


def pixel_area_m2(transform, crs, width: int, height: int) -> float:
    """Area of the pixel at the raster centre, measured in EPSG:32749 (shoelace on its 4 corners)."""
    cx, cy = width // 2, height // 2
    pts = [transform @ p for p in ((cx, cy), (cx + 1, cy), (cx + 1, cy + 1), (cx, cy + 1))]
    t = Transformer.from_crs(crs, "EPSG:32749", always_xy=True)
    (x0, y0), *rest = [t.transform(x, y) for x, y in pts]
    xy = [(0.0, 0.0)] + [(x - x0, y - y0) for x, y in rest]  # relative: UTM magnitudes would cancel away a 10 cm pixel
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]))) / 2


def choose_area(analysis, image, ortho_raster, field, profile, valid_pixels: int) -> tuple[float | None, str]:
    # manual: queue time stores the user's figure as total_area_ha with area_source "manual"
    manual = getattr(analysis, "total_area_ha", None)
    if getattr(analysis, "area_source", None) == "manual" and manual and float(manual) > 0:
        return float(manual), "manual"
    if ortho_raster is not None and ortho_raster.crs is not None:
        h, w = ortho_raster.valid.shape
        return valid_pixels * pixel_area_m2(ortho_raster.transform, ortho_raster.crs, w, h) / 10000, "geotiff_crs"
    if image is not None and image.gps_point is not None:
        num = lambda v: None if v is None else float(v)  # noqa: E731  Decimal columns
        gsd = gsd_from_numbers(profile, image.width_px, num(image.altitude_rel_m),
                               num(image.gimbal_pitch_deg), num(image.focal_length_mm))
        if gsd:
            return valid_pixels * gsd ** 2 / 10000, "exif_estimated"
    if field is not None and field.boundary is not None and field.area_ha_polygon is not None:
        return float(field.area_ha_polygon), "field_polygon"
    return None, "none"
