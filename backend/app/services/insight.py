"""Read side shared by field lists, insight, dashboard and groups: one definition of "latest"."""
from sqlalchemy import RowMapping, select, text
from sqlalchemy.orm import Session

from app.models import HealthClass, HealthClassScheme
from app.services.appsettings import get_setting
from app.processing.classify import ClassDef


def latest_rows(db: Session, *, owner_id: int | None = None, group_id: int | None = None,
                field_ids: list[int] | None = None) -> list[RowMapping]:
    where, params = [], {}
    if owner_id is not None:
        where.append("owner_id = :owner_id")
        params["owner_id"] = owner_id
    if group_id is not None:
        where.append("farmer_group_id = :group_id")
        params["group_id"] = group_id
    if field_ids is not None:
        where.append("field_id = ANY(:field_ids)")
        params["field_ids"] = field_ids
    sql = "SELECT * FROM v_field_latest" + (" WHERE " + " AND ".join(where) if where else "")
    rows = [dict(r) for r in db.execute(text(sql + " ORDER BY field_id"), params).mappings()]
    legacy = [r for r in rows if isinstance(r["class_breakdown"], dict)]
    if legacy:  # inline analyses store {code: {pct, ha}}; the pipeline stores rows with label and color
        look = {c.code: c for c in db.scalars(select(HealthClass).join(HealthClassScheme).where(
            HealthClassScheme.is_active).order_by(HealthClass.sort_order))}
        for r in legacy:
            r["class_breakdown"] = [{"class": k, "label": look[k].label_id if k in look else None,
                                     "color": look[k].color_hex if k in look else None, **v}
                                    for k, v in r["class_breakdown"].items()]
    return rows


def dominant_class(breakdown: list[dict] | None) -> dict | None:
    # max() keeps the first of equal values, and breakdown rows are in sort_order.
    return max(breakdown, key=lambda r: r["pct"]) if breakdown else None


def pct_sehat(breakdown: list[dict] | None) -> float | None:
    if not breakdown:
        return None
    return round(sum(r["pct"] for r in breakdown if r["class"] in ("sangat_sehat", "sehat")), 2)


def aggregate(rows: list[RowMapping], classes: list[ClassDef]) -> dict:
    leaves = [r for r in rows if r["is_leaf"]]
    ha = {c.code: 0.0 for c in classes}
    pct_only = 0
    for r in leaves:
        got = [b for b in (r["class_breakdown"] or []) if b.get("ha") is not None]
        pct_only += r["analysis_id"] is not None and not got
        for b in got:
            if b["class"] in ha:  # a code outside the scheme would skew total
                ha[b["class"]] += b["ha"]
    total = sum(ha.values())
    return {
        "field_count": len(leaves),
        "total_ha": round(sum(float(r["field_area_ha"] or 0) for r in leaves), 4),
        "damaged_ha": round(sum(float(r["damaged_ha"] or 0) for r in leaves), 4),
        "pct_only_count": pct_only,
        "classes": [{"class": c.code, "label": c.label, "color": c.color,
                     "ha": round(ha[c.code], 4) if total else None,
                     "pct": round(ha[c.code] / total * 100, 2) if total else None}
                    for c in classes],
    }


def descendant_ids(db: Session, field_id: int) -> list[int]:
    return list(db.scalars(text("""
        WITH RECURSIVE d AS (
            SELECT id FROM fields WHERE parent_field_id = :id AND deleted_at IS NULL
            UNION
            SELECT f.id FROM fields f JOIN d ON f.parent_field_id = d.id WHERE f.deleted_at IS NULL)
        SELECT id FROM d"""), {"id": field_id}))


def alerts(db: Session, rows: list[RowMapping]) -> list[dict]:
    """R29: damaged_high and damaged_increase over leaf rows with a latest analysis, worst first."""
    rule = {"damaged_pct_above": 20, "damaged_pct_increase": 10}
    rule.update(get_setting(db, "dashboard_alert_rules", rule))
    above, rise = float(rule["damaged_pct_above"]), float(rule["damaged_pct_increase"])
    leaves = [r for r in rows if r["is_leaf"] and r["analysis_id"] is not None and r["damaged_pct"] is not None]
    history: dict[int, list] = {}
    for h in db.execute(text(
            "SELECT field_id, analysis_id, photo_date, damaged_pct FROM v_field_timeseries"
            " WHERE field_id = ANY(:ids) AND ndvi_source <> 'synthetic_cyclegan' AND damaged_pct IS NOT NULL"
            " ORDER BY photo_date, analysis_id"), {"ids": [r["field_id"] for r in leaves]}).mappings():
        history.setdefault(h["field_id"], []).append(h)
    out = []
    for r in leaves:
        pct = float(r["damaged_pct"])
        base = {"field_id": r["field_id"], "field_name": r["name"], "analysis_id": r["analysis_id"],
                "damaged_pct": pct, "link": {"field_id": r["field_id"], "analysis_id": r["analysis_id"]}}
        if pct > above:
            out.append({"kind": "damaged_high", **base,
                        "message": f"Rusak {f'{pct:.1f}'.replace('.', ',')}% dari luas tanam: periksa petak {r['name']}"})
        ids = [h["analysis_id"] for h in history.get(r["field_id"], [])]
        if r["analysis_id"] in ids and ids.index(r["analysis_id"]) > 0:
            prev = history[r["field_id"]][ids.index(r["analysis_id"]) - 1]
            if pct - float(prev["damaged_pct"]) > rise:
                out.append({"kind": "damaged_increase", **base,
                            "message": f"Rusak naik lebih dari {rise:g}% sejak foto terakhir: periksa petak {r['name']}"})
    return sorted(out, key=lambda a: -a["damaged_pct"])
