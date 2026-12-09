from datetime import UTC, datetime

from app.models import Field, Image, NdviAnalysis
from app.processing.classify import ClassDef
from app.services.insight import aggregate, descendant_ids, dominant_class, latest_rows, pct_sehat

CLASSES = [
    ClassDef(c, c.replace("_", " ").title(), col, 0, 0, dmg, i)
    for i, (c, col, dmg) in enumerate(
        [
            ("sangat_sehat", "#0a0", False),
            ("sehat", "#4c4", False),
            ("kurang_sehat", "#cc4", False),
            ("rusak", "#c44", True),
        ]
    )
]


def row(code, pct, ha=None):
    return {"class": code, "pct": pct, **({"ha": ha} if ha is not None else {})}


def test_dominant_and_pct_sehat():
    rows = [row("sangat_sehat", 30), row("sehat", 30), row("kurang_sehat", 40)]
    assert dominant_class(rows)["class"] == "kurang_sehat"
    assert pct_sehat(rows) == 60.00
    assert dominant_class([row("sehat", 50), row("rusak", 50)])["class"] == "sehat"
    assert dominant_class(None) is None and pct_sehat(None) is None


def _analyse(db, user, scheme, f, rows):
    img = Image(
        uploader_id=user.id,
        field_id=f.id,
        storage_path="u/1.jpg",
        original_filename="1.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        sha256=f"{f.id:064x}",
        metadata_status="complete",
    )
    db.add(img)
    db.flush()
    a = NdviAnalysis(
        requested_by=user.id,
        field_id=f.id,
        image_id=img.id,
        ndvi_source="real_multispectral",
        scheme_id=scheme.id,
        status="completed",
        finished_at=datetime.now(UTC),
        class_breakdown=rows,
        damaged_ha=0,
    )
    db.add(a)
    db.flush()
    f.latest_analysis_id = a.id
    db.flush()


def _leaf(db, user, scheme, name, rows, parent):
    f = Field(owner_id=user.id, name=name, parent_field_id=parent.id)
    db.add(f)
    db.flush()
    _analyse(db, user, scheme, f, rows)


def test_aggregate_leaf_only(db, user, scheme):
    lahan = Field(owner_id=user.id, name="Lahan")
    db.add(lahan)
    db.flush()
    _leaf(db, user, scheme, "P1", [row("sehat", 66.67, 1.0), row("rusak", 33.33, 0.5)], lahan)
    _leaf(db, user, scheme, "P2", [row("sehat", 100, 0.5)], lahan)
    _leaf(db, user, scheme, "P3", [row("sehat", 100)], lahan)  # no ha: pct only
    _analyse(db, user, scheme, lahan, [row("rusak", 100, 9.0)])  # Lahan's own numbers: ignored
    db.add(Field(owner_id=user.id, name="P4", parent_field_id=lahan.id))  # leaf, never analysed
    db.flush()
    rows = latest_rows(db, owner_id=user.id)
    out = aggregate(rows, CLASSES)
    assert (out["field_count"], out["pct_only_count"]) == (4, 1)
    by = {c["class"]: c for c in out["classes"]}
    assert (by["sehat"]["ha"], by["sehat"]["pct"]) == (1.5, 75.00)
    assert (by["rusak"]["ha"], by["rusak"]["pct"]) == (0.5, 25.00)


def test_descendant_ids(db, user):
    lahan = Field(owner_id=user.id, name="L")
    db.add(lahan)
    db.flush()
    petak = Field(owner_id=user.id, name="P", parent_field_id=lahan.id)
    db.add(petak)
    db.flush()
    sub = Field(owner_id=user.id, name="S", parent_field_id=petak.id)
    gone = Field(owner_id=user.id, name="X", parent_field_id=lahan.id, deleted_at=datetime.now(UTC))
    db.add_all([sub, gone])
    db.flush()
    assert sorted(descendant_ids(db, lahan.id)) == sorted([petak.id, sub.id])


def test_descendant_ids_survives_cycle(db, user):
    a = Field(owner_id=user.id, name="A")
    db.add(a)
    db.flush()
    b = Field(owner_id=user.id, name="B", parent_field_id=a.id)
    db.add(b)
    db.flush()
    a.parent_field_id = b.id  # bad data: a cycle
    db.flush()
    assert sorted(descendant_ids(db, a.id)) == sorted([a.id, b.id])


def test_aggregate_skips_unknown_class(db, user, scheme):
    lahan = Field(owner_id=user.id, name="Lahan")
    db.add(lahan)
    db.flush()
    _leaf(db, user, scheme, "P1", [row("sehat", 50, 1.0), row("alien", 50, 1.0)], lahan)
    out = aggregate(latest_rows(db, owner_id=user.id), CLASSES)
    assert {c["class"]: c["pct"] for c in out["classes"]}["sehat"] == 100.0


def test_list_breakdown_queries_once_per_session(client, db):
    from sqlalchemy import event

    from app.services.insight import list_breakdown

    seen = []

    def count(conn, cursor, statement, *a):
        if "health_classes" in statement:
            seen.append(statement)

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", count)
    try:
        for _ in range(5):
            out = list_breakdown(db, {"sehat": {"pct": 100}})
    finally:
        event.remove(bind, "before_cursor_execute", count)
    assert out[0]["label"] == "Sehat"
    assert len(seen) == 1
