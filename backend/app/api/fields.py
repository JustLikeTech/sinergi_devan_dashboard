"""
app/api/fields.py — CRUD endpoints untuk petak lahan (PostgreSQL/PostGIS)

Endpoints:
    GET    /api/fields         → list fields (milik user yang login)
    GET    /api/fields/{id}    → get satu field
    POST   /api/fields         → buat field baru
    PUT    /api/fields/{id}    → update field
    DELETE /api/fields/{id}    → hapus field (soft delete)

Semua endpoint membutuhkan autentikasi (Bearer token).
User hanya bisa mengakses field miliknya sendiri; admin hanya bisa membaca.

Respons memakai bentuk JSON lama yang dibaca frontend/app.js. Kolom NDVI lama
(avg_ndvi, damage_percent, ndvi_class_json, ...) tidak lagi disimpan di fields:
nilainya diambil dari analisis NDVI terakhir (fields.latest_analysis_id).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request, Response, status
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, Polygon, box
from shapely.ops import split as shp_split
from sqlalchemy import RowMapping, select
from sqlalchemy.orm import Session

from app.services.sessions import get_current_user
from app.db import get_db
from app.errors import ApiError
from app.models import (FarmerGroupMember, Field, HealthClassScheme, Image, ModelVersion, NdviAnalysis, OrthoMosaic,
                        User)
from app.processing.classify import scheme_classes
from app.schemas.field import FieldCreate, FieldOut, FieldUpdate, LatestOut, SplitIn
from app.services.audit import audit
from app.services.insight import aggregate, descendant_ids, dominant_class, latest_rows, pct_sehat

router = APIRouter(prefix="/api/fields", tags=["Fields"])

# The old inline classifier uses the thesis thresholds (0 / 0.33 / 0.66), i.e. scheme thesis_4.
# Analyses store class_breakdown by thesis_4 class code; responses keep the old keys.
CLASSIFIER_SCHEME = "thesis_4"
OLD_CLASS_KEYS = {"non_veg": "rusak", "sparse": "kurang_sehat", "moderate": "sehat",
                  "dense": "sangat_sehat"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WIB = timezone(timedelta(hours=7))
CROP_RE = r"^(rice|edamame)$"
PHASE_RE = r"^(vegetative|generative|ripening|other)$"

# Old JSON key -> fields column, where the name changed.
RENAMED = {"farmer": "farmer_name", "location": "location_label", "provinsi": "province",
           "kabupaten": "regency", "kecamatan": "district", "yield_per_ha": "yield_t_per_ha"}


# ============================================================
# Helper functions
# ============================================================

def coords_to_geom(coords: list[list[float]]):
    """[[lat, lng], ...] (frontend order) -> PostGIS POLYGON SRID 4326."""
    return from_shape(Polygon([(c[1], c[0]) for c in coords]), srid=4326)


def geom_to_coords(geom) -> list[list[float]]:
    if geom is None:
        return []
    return [[lat, lng] for lng, lat in to_shape(geom).exterior.coords[:-1]]


def bounds_to_geom(b: dict):
    return from_shape(box(b["west"], b["south"], b["east"], b["north"]), srid=4326)


def geom_to_bounds(geom) -> dict | None:
    if geom is None:
        return None
    west, south, east, north = to_shape(geom).bounds
    return {"west": west, "south": south, "east": east, "north": north}


def parse_date_id(s: str | None) -> date | None:
    """Old frontend date format "10 Jan 2025" -> date."""
    if not s:
        return None
    try:
        d, m, y = s.split()
        return date(int(y), MONTHS.index(m) + 1, int(d))
    except ValueError:
        raise ApiError(422, "Format tanggal tidak dikenali (contoh: 10 Jan 2025)", "invalid_date")


def format_date_id(d: date | None) -> str | None:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}" if d else None


def _num(v) -> float | None:
    return None if v is None else float(v)


def derive_health(ndvi: float | None) -> str:
    """Derive health category using standard NDVI index:
    very_healthy >=0.66 | healthy 0.33-0.66 | less_healthy 0.0-0.33 | broken <0.0
    ndvi=None (e.g. a pure geometry/area-only Pen Tool mask with no NDVI
    source) must NOT silently default to a fake health reading - return a
    distinct "no_data" instead of coercing to 0.0's "less_healthy" bucket.
    """
    if ndvi is None:
        return "no_data"
    if ndvi >= 0.66:
        return "very_healthy"
    if ndvi >= 0.33:
        return "healthy"
    if ndvi >= 0.0:
        return "less_healthy"
    return "broken"


def old_classification(breakdown: list | dict | None) -> dict | None:
    """class_breakdown (pipeline list of rows, or the inline {code: {pct, ha}} dict) ->
    old {non_veg: {pct, ha}, ...}."""
    if not breakdown:
        return None
    if isinstance(breakdown, list):
        breakdown = {r["class"]: {"pct": r.get("pct"), "ha": r.get("ha")} for r in breakdown}
    return {old: breakdown[code] for old, code in OLD_CLASS_KEYS.items() if code in breakdown}


def save_analysis(db: Session, *, user_id: int, field: Field | None, ndvi_source: str,
                  stats: dict, model_name: str | None = None, image_id: int | None = None,
                  orthomosaic_id: int | None = None, area_ha: float | None = None,
                  area_source: str = "none", **paths) -> NdviAnalysis:
    """Record a finished inline NDVI run (old 4-class stats dict) as an ndvi_analyses row and
    make it the field's latest. `paths`: overlay_png_path, ndvi_geotiff_path, ndvi_raster_path,
    overlay_bounds. Inline until M3 moves inference into the worker."""
    scheme_id = db.scalar(select(HealthClassScheme.id)
                          .where(HealthClassScheme.code == CLASSIFIER_SCHEME))
    model_id = model_name and db.scalar(select(ModelVersion.id).where(ModelVersion.name == model_name))
    if scheme_id is None or (model_name and model_id is None):
        raise ApiError(503, "Data referensi belum diisi, jalankan: python -m app.cli seed", "reference_missing")
    now = datetime.now(timezone.utc)
    analysis = NdviAnalysis(
        requested_by=user_id, field_id=field.id if field else None, image_id=image_id,
        orthomosaic_id=orthomosaic_id, ndvi_source=ndvi_source, model_version_id=model_id or None,
        scheme_id=scheme_id, status="completed" if area_ha else "completed_pct_only",
        ndvi_mean=stats.get("avg_ndvi", stats.get("mean")),
        ndvi_min=stats.get("min_ndvi", stats.get("min")),
        ndvi_max=stats.get("max_ndvi", stats.get("max")),
        ndvi_std=stats.get("std"), valid_pixels=stats.get("total_px"),
        total_area_ha=area_ha or None, area_source=area_source,
        class_breakdown={code: {"pct": stats.get(old), "ha": stats.get(old + "_ha")}
                         for old, code in OLD_CLASS_KEYS.items()},
        damaged_pct=stats.get("non_veg"), damaged_ha=stats.get("non_veg_ha"),
        hotspots=stats.get("damage_hotspots"), started_at=now, finished_at=now, **paths)
    db.add(analysis)
    db.flush()
    if field is not None:
        field.latest_analysis_id = analysis.id
    return analysis


def _latest_out(row: RowMapping) -> LatestOut | None:
    if row["analysis_id"] is None:
        return None
    dom = dominant_class(row["class_breakdown"])
    return LatestOut(
        analysis_id=row["analysis_id"], ndvi_source=row["ndvi_source"], ndvi_mean=_num(row["ndvi_mean"]),
        ndvi_std=_num(row["ndvi_std"]), pct_sehat=pct_sehat(row["class_breakdown"]),
        dominant_class=dom and dom["class"], dominant_label=dom and dom.get("label"),
        dominant_color=dom and dom.get("color"), damaged_pct=_num(row["damaged_pct"]),
        damaged_ha=_num(row["damaged_ha"]), area_source=row["area_source"], photo_date=row["photo_date"])


def field_to_out(f: Field, db: Session, latest: RowMapping | None = None,
                 summary: dict | None = None) -> FieldOut:
    """Field row + its latest analysis (v_field_latest row) -> FieldOut. Without `latest` the row
    is read here, and the hotspots too; the list passes rows and skips the hotspots."""
    hotspots = None
    if latest is None:
        latest = (latest_rows(db, field_ids=[f.id]) or [None])[0]
        a = db.get(NdviAnalysis, f.latest_analysis_id) if latest and latest["analysis_id"] else None
        hotspots = a.hotspots if a else None
    has_a = latest is not None and latest["analysis_id"] is not None
    coords = geom_to_coords(f.boundary)

    # avg_ndvi stays None when there's genuinely no NDVI source (e.g. a pure
    # geometry/area-only Pen Tool mask on the base map) - coercing to 0.0
    # would misrepresent "no data" as a real (and alarmingly low) reading.
    avg_ndvi = _num(latest["ndvi_mean"]) if has_a else None
    damage_percent = _num(latest["damaged_pct"]) if has_a else None
    yield_per_ha = _num(f.yield_t_per_ha) or 0.0
    area_ha = _num(f.manual_area_ha) or _num(f.area_ha_polygon) or 0.0
    damage_pct = damage_percent or 0.0
    damaged_area_ha = round(area_ha * damage_pct / 100, 6)
    finished = latest["finished_at"] if has_a else None

    return FieldOut(
        id=f.id,
        user_id=f.owner_id,
        name=f.name,
        color=f.color or "#1D9E75",
        farmer=f.farmer_name,
        crop_type=f.crop_type,
        variety=f.variety,
        status=f.status or "growing",
        location=f.location_label,
        provinsi=f.province,
        kabupaten=f.regency,
        kecamatan=f.district,
        special_note=None,  # no column in BSD v0.4; dropped
        planted=format_date_id(f.planting_date),
        harvest=format_date_id(f.expected_harvest_date),
        yield_per_ha=yield_per_ha,
        avg_ndvi=avg_ndvi,
        damage_percent=damage_percent,
        last_monitoring=format_date_id(finished.astimezone(WIB).date()) if finished else None,
        damage_causes=f.damage_causes or [],
        coords=coords,
        weather=f.weather,
        area_ha=area_ha,
        total_yield=round(area_ha * yield_per_ha, 2),
        health_category=derive_health(avg_ndvi),
        damaged_area_ha=damaged_area_ha,
        effective_area_ha=round(area_ha - damaged_area_ha, 6),
        ndvi_classification=old_classification(latest["class_breakdown"]) if has_a else None,
        damage_hotspots=hotspots,
        parent_field_id=f.parent_field_id,
        farmer_group_id=f.farmer_group_id,
        growth_phase=f.growth_phase,
        village=f.village,
        manual_area_ha=_num(f.manual_area_ha),
        import_source=f.import_source,
        is_lahan=f.parent_field_id is None,
        days_after_planting=(datetime.now(WIB).date() - f.planting_date).days if f.planting_date else None,
        latest=_latest_out(latest) if has_a else None,
        summary=summary,
        created_at=f.created_at,
        updated_at=f.updated_at,
    )


def get_owned_field(db: Session, field_id: int, user: User, write: bool = False,
                    request: Request | None = None) -> Field:
    """Live field the user may see (admin: read-only on other people's fields, each read audited)."""
    f = db.get(Field, field_id)
    if not f or f.deleted_at is not None:
        raise ApiError(404, "Lahan tidak ditemukan", "not_found")
    if f.owner_id != user.id:
        if write or user.role != "admin":
            raise ApiError(403, "Akses ditolak", "forbidden")
        audit(db, "admin_view", actor_id=user.id, entity="field", entity_id=f.id, request=request)
        db.commit()
    return f


def _check_links(db: Session, user: User, data: dict, field: Field | None = None) -> None:
    """parent_field_id must be the user's own live field (and no cycle); farmer_group_id a group
    the user belongs to."""
    parent_id = data.get("parent_field_id")
    if parent_id is not None:
        node = get_owned_field(db, parent_id, user, write=True)
        seen = set()
        while field is not None and node is not None and node.id not in seen:
            if node.id == field.id:
                raise ApiError(422, "Induk lahan tidak boleh petak itu sendiri atau turunannya.",
                               "parent_cycle")
            seen.add(node.id)
            node = db.get(Field, node.parent_field_id) if node.parent_field_id else None
    group_id = data.get("farmer_group_id")
    if group_id is not None and db.get(FarmerGroupMember, (group_id, user.id)) is None:
        raise ApiError(403, "Anda bukan anggota kelompok tani ini.", "not_group_member")


# ============================================================
# Endpoints
# ============================================================

def filtered_fields(db: Session, user: User, crop_type=None, growth_phase=None, parent_field_id=None,
                    q=None, health_class=None) -> tuple[list[Field], dict]:
    """The user's own live fields after the list filters, plus their v_field_latest rows by field id.
    Shared by the list and the export."""
    stmt = select(Field).where(Field.owner_id == user.id, Field.deleted_at.is_(None)).order_by(Field.id)
    if crop_type:
        stmt = stmt.where(Field.crop_type == crop_type)
    if growth_phase:
        stmt = stmt.where(Field.growth_phase == growth_phase)
    if parent_field_id == 0:
        stmt = stmt.where(Field.parent_field_id.is_(None))
    elif parent_field_id:
        stmt = stmt.where(Field.parent_field_id == parent_field_id)
    if q:
        stmt = stmt.where(Field.name.icontains(q, autoescape=True) | Field.variety.icontains(q, autoescape=True)
                          | Field.location_label.icontains(q, autoescape=True))
    latest = {r["field_id"]: r for r in latest_rows(db, owner_id=user.id)}
    # shortcut: filters health_class and pages in Python; fine below ~1000 fields per user, move dominant class into SQL when larger
    fields = db.scalars(stmt).all()
    if health_class:
        fields = [f for f in fields if (d := dominant_class(latest[f.id]["class_breakdown"])) and d["class"] == health_class]
    return fields, latest


@router.get("", response_model=list[FieldOut])
def list_fields(
    response: Response,
    crop_type: str | None = Query(None, pattern=CROP_RE),
    growth_phase: str | None = Query(None, pattern=PHASE_RE),
    parent_field_id: int | None = Query(None, ge=0, description="0 = hanya lahan induk"),
    q: str | None = Query(None, max_length=100),
    health_class: str | None = Query(None, max_length=30),
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(100, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Daftar petak milik user yang login (admin juga hanya miliknya; milik petani lewat /api/admin)."""
    fields, latest = filtered_fields(db, current_user, crop_type, growth_phase, parent_field_id, q, health_class)
    response.headers["X-Total-Count"] = str(len(fields))
    return [field_to_out(f, db, latest[f.id]) for f in fields[(page - 1) * limit:page * limit]]


@router.get("/{field_id}", response_model=FieldOut)
def get_field(
    field_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ambil satu petak; untuk lahan induk juga ringkasan seluruh petaknya."""
    f = get_owned_field(db, field_id, current_user, request=request)
    summary = None
    if ids := descendant_ids(db, f.id):
        scheme_id = db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.is_active))
        summary = aggregate(latest_rows(db, field_ids=ids), scheme_classes(db, scheme_id)) if scheme_id else None
    return field_to_out(f, db, summary=summary)


@router.post("", response_model=FieldOut, status_code=status.HTTP_201_CREATED)
def create_field(
    body: FieldCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Buat petak baru. Otomatis dikaitkan dengan user yang login.
    avg_ndvi / damage_percent / last_monitoring / special_note dari body diabaikan:
    nilai NDVI hanya berasal dari analisis."""
    _check_links(db, current_user, body.model_dump(include={"parent_field_id", "farmer_group_id"}))
    f = Field(
        owner_id=current_user.id,
        parent_field_id=body.parent_field_id,
        farmer_group_id=body.farmer_group_id,
        growth_phase=body.growth_phase,
        village=body.village,
        manual_area_ha=body.manual_area_ha,
        name=body.name,
        color=body.color,
        farmer_name=body.farmer,
        crop_type=body.crop_type,
        variety=body.variety,
        status=body.status,
        location_label=body.location,
        province=body.provinsi,
        regency=body.kabupaten,
        district=body.kecamatan,
        planting_date=parse_date_id(body.planted),
        expected_harvest_date=parse_date_id(body.harvest),
        yield_t_per_ha=body.yield_per_ha,
        boundary=coords_to_geom(body.coords),
        damage_causes=body.damage_causes,
        weather=body.weather.model_dump() if body.weather else None,
        import_source="manual",
    )
    db.add(f)
    db.commit()
    db.refresh(f)
    return field_to_out(f, db)


@router.put("/{field_id}", response_model=FieldOut)
def update_field(
    field_id: int,
    body: FieldUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update petak. Hanya field yang dikirim yang akan diubah."""
    f = get_owned_field(db, field_id, current_user, write=True)
    update_data = body.model_dump(exclude_unset=True)
    _check_links(db, current_user, update_data, f)

    # Handle converted fields specially
    if "coords" in update_data:
        f.boundary = coords_to_geom(update_data.pop("coords"))
    if "planted" in update_data:
        f.planting_date = parse_date_id(update_data.pop("planted"))
    if "harvest" in update_data:
        f.expected_harvest_date = parse_date_id(update_data.pop("harvest"))

    # Apply remaining simple fields (NDVI keys and special_note have no column and are ignored)
    for key, value in update_data.items():
        column = RENAMED.get(key, key)
        if column in ("name", "color", "crop_type", "variety", "status", "damage_causes",
                      "weather", "parent_field_id", "farmer_group_id", "growth_phase", "village",
                      "manual_area_ha", *RENAMED.values()):
            setattr(f, column, value)

    db.commit()
    db.refresh(f)
    return field_to_out(f, db)


def cascade_delete_field(field: Field, db: Session) -> None:
    """Soft-delete a field with its images, orthomosaics and (recursively) the plots
    derived from it by Pen Tool masking; subplot rows are removed. Files stay on disk
    (analyses still point at them). Does not commit — the caller does."""
    now = datetime.now(timezone.utc)
    field.deleted_at = now
    for model in (Image, OrthoMosaic):
        for row in db.scalars(select(model).where(model.field_id == field.id,
                                                  model.deleted_at.is_(None))):
            row.deleted_at = now
    for sp in list(field.subplots):
        db.delete(sp)
    for child in db.scalars(select(Field).where(Field.parent_field_id == field.id,
                                                Field.deleted_at.is_(None))).all():
        cascade_delete_field(child, db)


@router.delete("/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_field(
    field_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hapus petak."""
    f = get_owned_field(db, field_id, current_user, write=True)
    children = len(descendant_ids(db, f.id))
    cascade_delete_field(f, db)
    audit(db, "field_delete", actor_id=current_user.id, entity="field", entity_id=f.id,
          details={"children": children}, request=request)
    db.commit()
    return None


@router.post("/{field_id}/split", response_model=list[FieldOut], status_code=status.HTTP_201_CREATED)
def split_field(
    field_id: int,
    body: SplitIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Potong petak dengan garis menjadi dua petak anak (A = bagian barat); petak asal tetap ada."""
    f = get_owned_field(db, field_id, current_user, write=True)
    if f.boundary is None:
        raise ApiError(422, "Petak ini belum punya batas.", "no_boundary")
    bad = ApiError(422, "Garis harus memotong petak menjadi tepat dua bagian.", "split_invalid")
    try:
        parts = list(shp_split(to_shape(f.boundary), LineString(body.line.coordinates)).geoms)
    except Exception:  # degenerate line (e.g. identical points)
        raise bad
    if len(parts) != 2 or not all(isinstance(p, Polygon) for p in parts):
        raise bad
    parts.sort(key=lambda p: (p.centroid.x, p.centroid.y))
    kids = []
    for suffix, part in zip("AB", parts):
        kid = Field(
            owner_id=f.owner_id, parent_field_id=f.id, farmer_group_id=f.farmer_group_id,
            name=f"{f.name[:98]} {suffix}", color=f.color, farmer_name=f.farmer_name, crop_type=f.crop_type,
            variety=f.variety, status=f.status, growth_phase=f.growth_phase, village=f.village,
            location_label=f.location_label, province=f.province, regency=f.regency, district=f.district,
            planting_date=f.planting_date, expected_harvest_date=f.expected_harvest_date,
            yield_t_per_ha=f.yield_t_per_ha, boundary=from_shape(part, srid=4326), import_source="manual",
        )
        db.add(kid)
        kids.append(kid)
    db.flush()
    audit(db, "field_split", actor_id=current_user.id, entity="field", entity_id=f.id,
          details={"children": [k.id for k in kids]}, request=request)
    db.commit()
    return [field_to_out(k, db) for k in kids]
