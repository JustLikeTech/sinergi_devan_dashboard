from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import AuditLog, Field, HealthClassScheme, Image, NdviAnalysis, User
from app.security import hash_password
from app.services.sessions import create_session_token

PW = "Rahasia#123"


def _user(db, **kw):
    u = User(
        **{
            "username": "budi",
            "full_name": "Budi",
            "password_hash": hash_password(PW),
            "user_type": "petani",
            "status": "active",
            "age_confirmed_at": datetime.now(UTC),
            **kw,
        }
    )
    db.add(u)
    db.flush()
    return u


def _h(user):
    return {"Authorization": f"Bearer {create_session_token(user)}"}


@pytest.fixture
def admin(db):
    return _user(db, username="admin1", full_name="Admin", role="admin")


@pytest.fixture
def farmer(db):
    return _user(db)


def _actions(db, action):
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_admin_list_users_no_hashes(client, db, admin, farmer):
    _user(db, username="siti", full_name="Siti", status="suspended")
    r = client.get("/api/admin/users", headers=_h(admin))
    body = r.json()
    assert r.status_code == 200 and body["total"] == 3 and (body["page"], body["limit"]) == (1, 20)
    assert "password_hash" not in r.text and "hash" not in " ".join(body["items"][0])
    assert [
        u["username"] for u in client.get("/api/admin/users?status=suspended", headers=_h(admin)).json()["items"]
    ] == ["siti"]
    assert client.get("/api/admin/users?q=BUD", headers=_h(admin)).json()["total"] == 1
    assert client.get("/api/admin/users?limit=2&page=2", headers=_h(admin)).json()["items"].__len__() == 1
    assert client.get("/api/admin/users?limit=101", headers=_h(admin)).status_code == 422


def test_admin_suspend_user_blocks_token(client, db, admin, farmer):
    h = _h(farmer)
    assert client.get("/api/auth/me", headers=h).status_code == 200
    r = client.patch(f"/api/admin/users/{farmer.id}", json={"status": "suspended"}, headers=_h(admin))
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert client.get("/api/auth/me", headers=h).status_code == 401
    assert _actions(db, "status_change")[0].entity_id == farmer.id


def test_role_change_revokes_target_tokens(client, db, admin):
    other = _user(db, username="admin2", role="admin")
    h = _h(other)
    assert client.get("/api/admin/users", headers=h).status_code == 200
    r = client.patch(f"/api/admin/users/{other.id}", json={"role": "user"}, headers=_h(admin))
    assert r.status_code == 200 and _actions(db, "role_change")
    assert client.get("/api/admin/users", headers=h).status_code == 401


def test_admin_cannot_change_self(client, admin):
    r = client.patch(f"/api/admin/users/{admin.id}", json={"status": "suspended"}, headers=_h(admin))
    assert r.status_code == 400 and r.json()["code"] == "self_change"
    assert client.patch("/api/admin/users/999999", json={"role": "user"}, headers=_h(admin)).status_code == 404
    assert client.patch(f"/api/admin/users/{admin.id}", json={"role": "boss"}, headers=_h(admin)).status_code == 422


def test_admin_view_fields_audited(client, db, admin, farmer):
    db.add_all(
        [
            Field(owner_id=farmer.id, name="Sawah A"),
            Field(owner_id=farmer.id, name="Lama", deleted_at=datetime.now(UTC)),
        ]
    )
    db.flush()
    r = client.get(f"/api/admin/users/{farmer.id}/fields", headers=_h(admin))
    assert r.status_code == 200 and [f["name"] for f in r.json()["items"]] == ["Sawah A"]
    (row,) = _actions(db, "admin_view")
    assert (row.actor_id, row.entity, row.entity_id) == (admin.id, "user", farmer.id)
    assert client.get("/api/admin/users/999999/fields", headers=_h(admin)).status_code == 404


def test_audit_log_list(client, db, admin, farmer):
    client.get(f"/api/admin/users/{farmer.id}/fields", headers=_h(admin))
    r = client.get(f"/api/admin/audit-logs?action=admin_view&actor_id={admin.id}", headers=_h(admin))
    assert r.status_code == 200 and r.json()["total"] == 1 and r.json()["items"][0]["action"] == "admin_view"
    assert client.get("/api/admin/audit-logs?action=nope", headers=_h(admin)).json()["total"] == 0


@pytest.mark.parametrize(
    "key,value,ok",
    [
        ("dashboard_alert_rules", {"damaged_pct_above": 20}, False),
        ("dashboard_alert_rules", {"damaged_pct_above": 101}, False),
        ("dashboard_alert_rules", {"damaged_pct_above": "x"}, False),
        ("lockout", {"max_failures": 3, "window_minutes": 10, "lock_minutes": 2}, True),
        ("lockout", {"max_failures": 0, "window_minutes": 10, "lock_minutes": 2}, False),
        ("lockout", {"max_failures": 10**30, "window_minutes": 10, "lock_minutes": 2}, False),
        ("lockout", {"max_failures": 3, "window_minutes": 10}, False),
        ("lockout", {"max_failures": 3, "window_minutes": 10, "lock_minutes": 2, "typo_key": 1}, False),
        ("otp", {"ttl_seconds": 300, "resend_seconds": 60, "max_sends_per_hour": 5}, True),
        ("otp", {"ttl_seconds": 1.5, "resend_seconds": 60, "max_sends_per_hour": 5}, False),
        ("otp", {"ttl_seconds": 30, "resend_seconds": 60, "max_sends_per_hour": 5}, False),
        ("trusted_device_days", 90, True),
        ("trusted_device_days", 91, False),
        ("dashboard_alert_rules", {"damaged_pct_above": 20, "damaged_pct_increase": 10}, True),
        ("dashboard_alert_rules", {"damaged_pct_above": 20, "x": 1}, False),
        ("max_upload_mb", 30, True),
        ("max_upload_mb", 31, False),
        ("max_upload_mb", 0, False),
        ("max_upload_mb", True, False),
        ("max_batch_files", 50, True),
        ("max_batch_files", 51, False),
        ("max_avatar_mb", 2, True),
        ("max_avatar_mb", 3, False),
        ("default_tile_overlap_px", 0, True),
        ("default_tile_overlap_px", 129, False),
        ("maintenance_message", None, True),
        ("maintenance_message", "Sedang perawatan", True),
        ("maintenance_message", 5, False),
        ("map_tile_url", {"url": "https://x.id/{z}/{x}/{y}.png"}, True),
        ("map_tile_url", {"a": {"url": "https://x.id/{z}/{x}/{y}.png"}}, True),
        ("map_tile_url", {"url": "http://x.id/t"}, False),
        ("map_tile_url", {"a": {"name": "x"}}, False),
        ("legal_versions", {"privacy_notice": "2027-01-01", "terms_of_use": "a", "cookie_policy": "b"}, True),
        ("legal_versions", {"privacy_notice": "2027-01-01"}, False),
        ("legal_versions", {"privacy_notice": 1, "terms_of_use": "a", "cookie_policy": "b"}, False),
        ("legal_versions", {"privacy_notice": "x" * 33, "terms_of_use": "a", "cookie_policy": "b"}, False),
        ("legal_versions", {"privacy_notice": "", "terms_of_use": "a", "cookie_policy": "b"}, False),
        ("map_tile_url", {"url": "javascript:alert(1)"}, False),
        ("map_tile_url", {"url": "ftp://x.id/t"}, False),
    ],
)
def test_setting_validation(client, db, admin, key, value, ok):
    r = client.put(f"/api/admin/settings/{key}", json={"value": value}, headers=_h(admin))
    if ok:
        assert r.status_code == 200 and r.json()["value"] == value
        assert client.get(f"/api/admin/settings/{key}", headers=_h(admin)).json()["value"] == value
        assert _actions(db, "setting_change")
    else:
        assert r.status_code == 422 and r.json()["code"] == "setting_invalid"
        assert not _actions(db, "setting_change")


@pytest.mark.parametrize(
    "raw",
    [
        '{"damaged_pct_above": NaN, "damaged_pct_increase": 1}',
        '{"damaged_pct_above": Infinity, "damaged_pct_increase": 1}',
    ],
)
def test_setting_rejects_nan_infinity(client, admin, raw):
    r = client.put(
        "/api/admin/settings/dashboard_alert_rules",
        content='{"value": ' + raw + "}",
        headers={**_h(admin), "Content-Type": "application/json"},
    )
    assert r.status_code == 422 and r.json()["code"] == "setting_invalid"


def test_setting_change_audit_has_from_to(client, db, admin):
    client.put("/api/admin/settings/max_upload_mb", json={"value": 10}, headers=_h(admin))
    d = _actions(db, "setting_change")[0].details
    assert (d["key"], d["from"], d["to"]) == ("max_upload_mb", 30, 10)


def test_list_users_q_escapes_wildcards_and_page_bound(client, db, admin, farmer):
    _user(db, username="a_b", full_name="Ab")
    assert client.get("/api/admin/users?q=%25", headers=_h(admin)).json()["total"] == 0
    assert client.get("/api/admin/users?q=a_b", headers=_h(admin)).json()["total"] == 1
    assert client.get("/api/admin/users?q=a%5Cb", headers=_h(admin)).json()["total"] == 0
    assert client.get("/api/admin/users?page=10001", headers=_h(admin)).status_code == 422
    assert client.get("/api/admin/audit-logs?page=10001", headers=_h(admin)).status_code == 422


def test_pending_user_cannot_be_activated(client, db, admin):
    p = _user(db, username="tunda", status="pending")
    r = client.patch(f"/api/admin/users/{p.id}", json={"status": "active"}, headers=_h(admin))
    assert r.status_code == 400 and r.json()["code"] == "status_invalid"
    assert db.get(User, p.id).status == "pending"


def test_setting_unknown_key_404(client, admin):
    assert client.get("/api/admin/settings/nope", headers=_h(admin)).status_code == 404
    assert client.put("/api/admin/settings/nope", json={"value": 1}, headers=_h(admin)).status_code == 404


def test_activate_scheme_single_active(client, db, admin):
    other = db.scalar(select(HealthClassScheme).where(HealthClassScheme.code == "thesis_4"))
    r = client.put(f"/api/admin/health-class-schemes/{other.id}/activate", headers=_h(admin))
    assert r.status_code == 200
    active = list(db.scalars(select(HealthClassScheme.code).where(HealthClassScheme.is_active)))
    assert active == ["thesis_4"] and _actions(db, "scheme_change")
    assert client.put(f"/api/admin/health-class-schemes/{other.id}/activate", headers=_h(admin)).status_code == 200
    assert client.put("/api/admin/health-class-schemes/999999/activate", headers=_h(admin)).status_code == 404


ROUTES = [
    ("get", "/api/admin/users"),
    ("get", "/api/admin/users/1"),
    ("get", "/api/admin/users/1/analyses"),
    ("get", "/api/admin/health-class-schemes"),
    ("get", "/api/admin/reports/summary"),
    ("patch", "/api/admin/users/1"),
    ("get", "/api/admin/users/1/fields"),
    ("post", "/api/admin/users/1/password-reset"),
    ("get", "/api/admin/audit-logs"),
    ("get", "/api/admin/settings/max_upload_mb"),
    ("put", "/api/admin/settings/max_upload_mb"),
    ("put", "/api/admin/health-class-schemes/1/activate"),
]


@pytest.mark.parametrize("method,path", ROUTES)
def test_non_admin_forbidden(client, farmer, method, path):
    r = getattr(client, method)(
        path, headers=_h(farmer), **({"json": {"value": 1}} if method in ("put", "patch") else {})
    )
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    assert getattr(client, method)(path).status_code == 401


def test_restore_suspended_unverified_mitra_goes_pending(client, db, admin):
    m = _user(
        db,
        username="mitra1",
        user_type="mitra_industri",
        status="suspended",
        company_name="PT A",
        email="a@pt.id",
        phone="+6281111111111",
    )
    r = client.patch(f"/api/admin/users/{m.id}", json={"status": "active"}, headers=_h(admin))
    assert r.status_code == 200 and db.get(User, m.id).status == "pending"
    v = _user(
        db,
        username="mitra2",
        user_type="mitra_industri",
        status="suspended",
        company_name="PT B",
        email="b@pt.id",
        phone="+6282222222222",
        phone_verified_at=datetime.now(UTC),
    )
    client.patch(f"/api/admin/users/{v.id}", json={"status": "active"}, headers=_h(admin))
    assert db.get(User, v.id).status == "active"


def _analysis(db, user, queued_at, status="completed", n=[0]):  # noqa: B006 - deliberate call counter shared across calls
    n[0] += 1
    img = Image(
        uploader_id=user.id,
        storage_path=f"u/{n[0]}.jpg",
        original_filename=f"{n[0]}.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        sha256=f"{n[0]:064x}",
        metadata_status="complete",
    )
    db.add(img)
    db.flush()
    scheme = db.scalar(select(HealthClassScheme).where(HealthClassScheme.is_active))
    a = NdviAnalysis(
        requested_by=user.id,
        image_id=img.id,
        ndvi_source="real_multispectral",
        scheme_id=scheme.id,
        status=status,
        queued_at=queued_at,
    )
    db.add(a)
    db.flush()
    return a


def test_list_users_role_filter(client, db, admin, farmer):
    h = _h(admin)
    items = client.get("/api/admin/users?role=admin", headers=h).json()["items"]
    assert items and all(u["role"] == "admin" for u in items) and "admin1" in [u["username"] for u in items]
    assert all(u["role"] != "admin" for u in client.get("/api/admin/users?role=user", headers=h).json()["items"])
    assert client.get("/api/admin/users?role=boss", headers=h).status_code == 422


def test_admin_user_detail_not_audited(client, db, admin, farmer):
    before = len(_actions(db, "admin_view"))
    r = client.get(f"/api/admin/users/{farmer.id}", headers=_h(admin))
    assert r.status_code == 200 and "password_hash" not in r.text
    assert set(r.json()) == set(client.get("/api/admin/users", headers=_h(admin)).json()["items"][0])
    assert len(_actions(db, "admin_view")) == before
    r = client.get("/api/admin/users/999999", headers=_h(admin))
    assert (r.status_code, r.json()["code"]) == (404, "not_found")


def test_admin_user_analyses_audited(client, db, admin, farmer):
    from app.api.analyses import _list_item

    other = _user(db, username="siti")
    t0 = datetime.now(UTC) - timedelta(days=1)
    a0, a1, a2 = (_analysis(db, farmer, t0 + timedelta(hours=i)) for i in range(3))
    _analysis(db, other, t0)
    h = _h(admin)
    r = client.get(f"/api/admin/users/{farmer.id}/analyses?limit=2", headers=h)
    body = r.json()
    assert r.status_code == 200 and body["total"] == 3 and [i["id"] for i in body["items"]] == [a2.id, a1.id]
    assert set(body["items"][0]) == set(_list_item(a2))
    assert [
        i["id"] for i in client.get(f"/api/admin/users/{farmer.id}/analyses?limit=2&page=2", headers=h).json()["items"]
    ] == [a0.id]
    rows = [a for a in _actions(db, "admin_view") if a.entity == "user"]
    assert [(a.entity_id, a.details) for a in sorted(rows, key=lambda a: a.id)] == [
        (farmer.id, {"view": "analyses", "page": 1}),
        (farmer.id, {"view": "analyses", "page": 2}),
    ]
    assert client.get(f"/api/admin/users/{farmer.id}/analyses?limit=101", headers=h).status_code == 422
    assert client.get("/api/admin/users/999999/analyses", headers=h).status_code == 404


def test_admin_health_class_schemes(client, admin):
    r = client.get("/api/admin/health-class-schemes", headers=_h(admin))
    by = {s["code"]: s for s in r.json()}
    assert r.status_code == 200 and len(by) == 2
    v45, th = by["model_v4_5"], by["thesis_4"]
    assert v45["is_active"] is True and len(v45["classes"]) == 5 and not th["is_active"] and len(th["classes"]) == 4
    assert [c["sort_order"] for c in v45["classes"]] == sorted(c["sort_order"] for c in v45["classes"])
    assert v45["classes"][0] == client.get("/api/health-classes").json()["classes"][0]


def test_reports_summary_aggregates_only(client, db, admin, farmer):
    now = datetime.now(UTC)
    s = _user(db, username="siti", status="suspended")
    _user(
        db,
        username="mitra1",
        user_type="mitra_industri",
        status="pending",
        company_name="PT A",
        email="a@pt.id",
        phone="+6281111111111",
    )
    _user(db, username="gone", deleted_at=now)
    db.add_all([Field(owner_id=farmer.id, name="A"), Field(owner_id=farmer.id, name="B", deleted_at=now)])
    _analysis(db, farmer, now)
    _analysis(db, farmer, now - timedelta(days=8))
    _analysis(db, s, now, status="failed")
    db.add_all(
        [AuditLog(actor_id=farmer.id, action="delete_request", entity="user", entity_id=farmer.id) for _ in range(2)]
    )
    db.flush()
    before = db.scalar(select(func.count()).select_from(AuditLog))
    r = client.get("/api/admin/reports/summary", headers=_h(admin))
    assert r.status_code == 200
    b = r.json()
    assert b["users"] == {
        "total": 4,
        "admins": 1,
        "by_status": {"pending": 1, "active": 2, "suspended": 1},
        "by_type": {"petani": 3, "kelompok_tani": 0, "mitra_industri": 1},
    }
    assert b["fields"] == 1 and b["delete_requests"] == 1
    assert b["analyses"] == {
        "by_status": {"queued": 0, "running": 0, "completed": 2, "completed_pct_only": 0, "failed": 1},
        "last_7_days": 2,
    }
    assert db.scalar(select(func.count()).select_from(AuditLog)) == before
    assert "budi" not in r.text and "siti" not in r.text


def test_audit_log_actor_username(client, db, admin, farmer):
    client.patch(f"/api/admin/users/{farmer.id}", json={"status": "suspended"}, headers=_h(admin))
    db.add(AuditLog(actor_id=None, action="login_failed"))
    db.flush()
    items = client.get("/api/admin/audit-logs?limit=100", headers=_h(admin)).json()["items"]
    assert next(i for i in items if i["action"] == "status_change")["actor_username"] == "admin1"
    assert next(i for i in items if i["action"] == "login_failed")["actor_username"] is None
