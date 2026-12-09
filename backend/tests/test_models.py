from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Field, HealthClassScheme, Image, NdviAnalysis, OrthoMosaic, User


def now():
    return datetime.now(UTC)


def test_mitra_requires_company_email_phone(db):
    db.add(
        User(username="pt.maju", user_type="mitra_industri", full_name="A", password_hash="x", age_confirmed_at=now())
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_field_area_computed_from_boundary(db, user):
    f = Field(
        owner_id=user.id,
        name="Petak A",
        boundary="SRID=4326;POLYGON((113.6 -8.3,113.601 -8.3,113.601 -8.301,113.6 -8.301,113.6 -8.3))",
    )
    db.add(f)
    db.flush()
    db.refresh(f)
    assert 1.20 < float(f.area_ha_polygon) < 1.25  # ~110 m x 110 m at -8.3 deg


def _image(db, user, sha="a" * 64):
    img = Image(
        uploader_id=user.id,
        storage_path="u/1.jpg",
        original_filename="1.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        sha256=sha,
        metadata_status="complete",
    )
    db.add(img)
    db.flush()
    return img


def test_analysis_needs_exactly_one_source(db, user, scheme):
    img = _image(db, user)
    ortho = OrthoMosaic(
        owner_id=user.id,
        kind="ndvi_real",
        storage_path="o/1.tif",
        original_filename="1.tif",
        size_bytes=10,
        sha256="b" * 64,
    )
    db.add(ortho)
    db.flush()
    db.add(
        NdviAnalysis(
            requested_by=user.id,
            image_id=img.id,
            orthomosaic_id=ortho.id,
            ndvi_source="real_multispectral",
            scheme_id=scheme.id,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_only_one_active_scheme(db):
    db.add(HealthClassScheme(code="a", name="A", is_active=True))
    db.flush()
    db.add(HealthClassScheme(code="b", name="B", is_active=True))
    with pytest.raises(IntegrityError):
        db.flush()


def test_username_rule(db):
    db.add(User(username="Budi!", full_name="B", password_hash="x", age_confirmed_at=now()))
    with pytest.raises(IntegrityError):
        db.flush()


def test_duplicate_image_sha_per_uploader_rejected(db, user):
    _image(db, user, sha="c" * 64)
    with pytest.raises(IntegrityError):
        _image(db, user, sha="c" * 64)
