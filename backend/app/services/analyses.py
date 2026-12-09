"""Queue an NDVI analysis after validating its inputs (shared by /api/analyses, batches, aliases, clip)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import Field, HealthClassScheme, Image, ModelVersion, NdviAnalysis, OrthoMosaic, User
from app.processing.classify import scheme_classes, validate_lower_bounds
from app.processing.raster import find_band_files

SOURCES = ("synthetic_pix2pix", "synthetic_cyclegan", "real_multispectral")
MAX_MANUAL_HA = 10000
REFERENCE_MISSING = "Data referensi belum diisi, jalankan: python -m app.cli seed"


def _owned(row, owner_id: int | None, user: User, what: str):
    if row is None or row.deleted_at is not None:
        raise ApiError(404, f"{what} tidak ditemukan", "not_found")
    if owner_id != user.id:  # admins may read, never queue on others' data; others get the missing-row answer
        if user.role != "admin":
            raise ApiError(404, f"{what} tidak ditemukan", "not_found")
        raise ApiError(403, f"Anda tidak memiliki akses ke {what.lower()} ini", "forbidden")
    return row


def _model(db: Session, ndvi_source: str, model_version_id: int | None) -> ModelVersion | None:
    if ndvi_source == "real_multispectral":
        if model_version_id is not None:
            raise ApiError(422, "NDVI multispektral asli tidak memakai model", "invalid_model")
        return None
    family = "pix2pix" if ndvi_source == "synthetic_pix2pix" else "cyclegan"
    if model_version_id is not None:
        model = db.get(ModelVersion, model_version_id)
    else:
        model = db.scalars(
            select(ModelVersion)
            .where(ModelVersion.family == family)
            .order_by(ModelVersion.is_default.desc(), ModelVersion.id)
        ).first()
        if model is None:
            raise ApiError(503, REFERENCE_MISSING, "reference_missing")
    # CycleGAN is comparison-only: allowed here without being selectable
    if model is None or model.family != family or (family == "pix2pix" and not model.is_selectable):
        raise ApiError(422, "Model tidak tersedia", "invalid_model")
    return model


def check_tile_and_thresholds(
    db: Session, model: ModelVersion | None, scheme_id: int, tile_size_px: int | None, user_thresholds: dict | None
) -> int:
    """Validate tile size and class thresholds against the model/scheme; returns the tile size to use."""
    tile = 256 if tile_size_px is None else tile_size_px
    if tile not in (model.supported_tile_sizes if model else [256]):
        raise ApiError(422, "Ukuran tile tidak didukung model ini", "invalid_tile_size")
    if user_thresholds is not None:
        if not isinstance(user_thresholds, dict):
            raise ApiError(422, "Format batas kelas tidak valid", "invalid_thresholds")
        validate_lower_bounds(scheme_classes(db, scheme_id), user_thresholds)
    return tile


def queue_analysis(
    db: Session,
    user: User,
    *,
    image: Image | None = None,
    ortho: OrthoMosaic | None = None,
    ndvi_source: str = "synthetic_pix2pix",
    model_version_id: int | None = None,
    field_id: int | None = None,
    manual_area_ha: float | None = None,
    tile_size_px: int | None = None,
    user_thresholds: dict | None = None,
    batch_id: int | None = None,
) -> NdviAnalysis:
    """Validate and add a `queued` row (flushed; the caller commits)."""
    if (image is None) == (ortho is None):
        raise ApiError(422, "Pilih tepat satu sumber: foto atau ortomosaik", "one_source")
    if ndvi_source not in SOURCES:
        raise ApiError(422, "Sumber NDVI tidak dikenal", "invalid_source")
    source = (
        _owned(image, image.uploader_id, user, "Foto")
        if image is not None
        else _owned(ortho, ortho.owner_id, user, "Ortomosaik")
    )
    if ortho is not None and ortho.kind == "ndvi_real" and ndvi_source != "real_multispectral":
        raise ApiError(422, "Ortomosaik NDVI asli hanya dapat dianalisis sebagai NDVI multispektral", "invalid_source")
    model = _model(db, ndvi_source, model_version_id)
    if ndvi_source == "real_multispectral":
        has_bands = (
            find_band_files(image.original_filename) is not None if image is not None else ortho.kind == "ndvi_real"
        )
        if not has_bands:
            raise ApiError(422, "Band NIR dan Red tidak ditemukan untuk foto ini.", "bands_missing")
        scheme_id = db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.is_active))
    else:
        scheme_id = model.scheme_id
    if scheme_id is None:
        raise ApiError(503, REFERENCE_MISSING, "reference_missing")

    explicit = field_id is not None
    field_id = field_id if explicit else source.field_id
    if field_id is not None:
        field = db.get(Field, field_id)
        if explicit:
            _owned(field, field and field.owner_id, user, "Lahan")
        elif field is None or field.deleted_at is not None or field.owner_id != user.id:
            field_id = None  # the source's own field is gone: analyse without one

    if manual_area_ha is not None and (isinstance(manual_area_ha, bool) or not 0 < manual_area_ha <= MAX_MANUAL_HA):
        raise ApiError(422, f"Luas manual harus lebih dari 0 dan paling besar {MAX_MANUAL_HA} ha", "invalid_area")
    tile = check_tile_and_thresholds(db, model, scheme_id, tile_size_px, user_thresholds)

    analysis = NdviAnalysis(
        requested_by=user.id,
        field_id=field_id,
        image_id=image.id if image is not None else None,
        orthomosaic_id=ortho.id if ortho is not None else None,
        ndvi_source=ndvi_source,
        model_version_id=model.id if model else None,
        scheme_id=scheme_id,
        batch_id=batch_id,
        tile_size_px=tile,
        status="queued",
        user_thresholds=user_thresholds or None,
        # ruling R9: no manual-area column; the pipeline's choose_area reads this preset
        total_area_ha=manual_area_ha,
        area_source="manual" if manual_area_ha is not None else None,
    )
    db.add(analysis)
    db.flush()
    return analysis
