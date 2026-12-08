from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import AuditLog, Field, HealthClassScheme, User
from app.security import hash_password
from app.services.sessions import create_session_token

PW = "Rahasia#123"


def _user(db, **kw):
    u = User(**{"username": "budi", "full_name": "Budi", "password_hash": hash_password(PW),
                "user_type": "petani", "status": "active", "age_confirmed_at": datetime.now(timezone.utc), **kw})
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
    assert [u["username"] for u in client.get("/api/admin/users?status=suspended", headers=_h(admin)).json()["items"]] == ["siti"]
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
    db.add_all([Field(owner_id=farmer.id, name="Sawah A"),
                Field(owner_id=farmer.id, name="Lama", deleted_at=datetime.now(timezone.utc))])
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


@pytest.mark.parametrize("key,value,ok", [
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
    ("trusted_device_days", 90, True), ("trusted_device_days", 91, False),
    ("dashboard_alert_rules", {"damaged_pct_above": 20, "damaged_pct_increase": 10}, True),
    ("dashboard_alert_rules", {"damaged_pct_above": 20, "x": 1}, False),
    ("max_upload_mb", 30, True), ("max_upload_mb", 31, False), ("max_upload_mb", 0, False),
    ("max_upload_mb", True, False),
    ("max_batch_files", 50, True), ("max_batch_files", 51, False),
    ("max_avatar_mb", 2, True), ("max_avatar_mb", 3, False),
    ("default_tile_overlap_px", 0, True), ("default_tile_overlap_px", 129, False),
    ("maintenance_message", None, True), ("maintenance_message", "Sedang perawatan", True),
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
])
def test_setting_validation(client, db, admin, key, value, ok):
    r = client.put(f"/api/admin/settings/{key}", json={"value": value}, headers=_h(admin))
    if ok:
        assert r.status_code == 200 and r.json()["value"] == value
        assert client.get(f"/api/admin/settings/{key}", headers=_h(admin)).json()["value"] == value
        assert _actions(db, "setting_change")
    else:
        assert r.status_code == 422 and r.json()["code"] == "setting_invalid"
        assert not _actions(db, "setting_change")


@pytest.mark.parametrize("raw", ['{"damaged_pct_above": NaN, "damaged_pct_increase": 1}',
                                 '{"damaged_pct_above": Infinity, "damaged_pct_increase": 1}'])
def test_setting_rejects_nan_infinity(client, admin, raw):
    r = client.put("/api/admin/settings/dashboard_alert_rules", content='{"value": ' + raw + "}",
                   headers={**_h(admin), "Content-Type": "application/json"})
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


ROUTES = [("get", "/api/admin/users"), ("patch", "/api/admin/users/1"), ("get", "/api/admin/users/1/fields"),
          ("post", "/api/admin/users/1/password-reset"), ("get", "/api/admin/audit-logs"),
          ("get", "/api/admin/settings/max_upload_mb"), ("put", "/api/admin/settings/max_upload_mb"),
          ("put", "/api/admin/health-class-schemes/1/activate")]


@pytest.mark.parametrize("method,path", ROUTES)
def test_non_admin_forbidden(client, farmer, method, path):
    r = getattr(client, method)(path, headers=_h(farmer), **({"json": {"value": 1}} if method in ("put", "patch") else {}))
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    assert getattr(client, method)(path).status_code == 401


def test_restore_suspended_unverified_mitra_goes_pending(client, db, admin):
    m = _user(db, username="mitra1", user_type="mitra_industri", status="suspended", company_name="PT A",
              email="a@pt.id", phone="+6281111111111")
    r = client.patch(f"/api/admin/users/{m.id}", json={"status": "active"}, headers=_h(admin))
    assert r.status_code == 200 and db.get(User, m.id).status == "pending"
    v = _user(db, username="mitra2", user_type="mitra_industri", status="suspended", company_name="PT B",
              email="b@pt.id", phone="+6282222222222", phone_verified_at=datetime.now(timezone.utc))
    client.patch(f"/api/admin/users/{v.id}", json={"status": "active"}, headers=_h(admin))
    assert db.get(User, v.id).status == "active"
