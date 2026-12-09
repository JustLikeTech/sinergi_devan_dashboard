"""M4.10: farmer groups and membership."""

from datetime import UTC

from sqlalchemy import select

from app.models import AuditLog, FarmerGroup, FarmerGroupMember, Field
from tests.test_images import _login, _square, admin, auth, other  # noqa: F401

LAST_LEADER_MSG = "Kelompok harus memiliki minimal satu ketua. Bila semua ingin berhenti, bubarkan kelompok."


def _mk(client, h, name="Tani Maju", **kw):
    r = client.post("/api/groups", json={"name": name, **kw}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _add(client, h, gid, username, **kw):
    return client.post(f"/api/groups/{gid}/members", json={"username": username, **kw}, headers=h)


def test_create_makes_leader(client, auth):
    g = _mk(client, auth, regency="Jember")
    assert g["name"] == "Tani Maju" and g["regency"] == "Jember"
    [m] = client.get("/api/groups/mine", headers=auth).json()
    assert m["id"] == g["id"] and m["my_role"] == "leader"
    assert [x["username"] for x in m["members"]] == ["petani1"]
    assert client.post("/api/groups", json={"name": ""}, headers=auth).status_code == 422


def test_add_member_leader_only(client, auth, other):
    g = _mk(client, auth)
    r = _add(client, auth, g["id"], "petani2")
    assert r.status_code == 201 and r.json()["group_role"] == "member" and r.json()["username"] == "petani2"
    r = _add(client, other, g["id"], "petani1")
    assert r.status_code == 403 and r.json()["code"] == "not_leader"
    assert r.json()["detail"] == "Hanya ketua kelompok yang dapat mengubah anggota."


def test_add_unknown_and_duplicate(client, auth, other):
    g = _mk(client, auth)
    r = _add(client, auth, g["id"], "nobody")
    assert r.status_code == 404 and r.json()["code"] == "user_not_found"
    assert _add(client, auth, g["id"], "petani2").status_code == 201
    r = _add(client, auth, g["id"], "petani2")
    assert r.status_code == 409 and r.json()["code"] == "already_member"


def test_member_can_leave_and_fields_unshared(client, auth, other, db):
    g = _mk(client, auth)
    _add(client, auth, g["id"], "petani2")
    f = client.post(
        "/api/fields", json={"name": "L", "coords": _square(-8.3, 113.6), "farmer_group_id": g["id"]}, headers=other
    )
    assert f.status_code == 201, f.text
    uid = client.get("/api/me", headers=other).json()["id"]
    leader = client.get("/api/me", headers=auth).json()["id"]
    assert client.delete(f"/api/groups/{g['id']}/members/{leader}", headers=other).status_code == 403
    assert client.delete(f"/api/groups/{g['id']}/members/{uid}", headers=other).status_code == 204
    assert db.get(Field, f.json()["id"]).farmer_group_id is None
    assert db.get(FarmerGroupMember, (g["id"], uid)) is None
    assert client.get("/api/groups/mine", headers=other).json() == []


def test_last_leader_cannot_leave(client, auth, other):
    g = _mk(client, auth)
    leader = client.get("/api/me", headers=auth).json()["id"]
    r = client.delete(f"/api/groups/{g['id']}/members/{leader}", headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "last_leader"
    assert r.json()["detail"] == LAST_LEADER_MSG
    _add(client, auth, g["id"], "petani2", group_role="leader")
    assert client.delete(f"/api/groups/{g['id']}/members/{leader}", headers=auth).status_code == 204


def test_mine_hides_contacts(client, auth, other, db):
    from app.models import User

    g = _mk(client, auth)
    _add(client, auth, g["id"], "petani2")
    for u in db.scalars(select(User).where(User.username.in_(["petani1", "petani2"]))):
        u.email, u.phone = f"{u.username}@x.id", "+62812345600" + str(u.id)
    db.flush()
    r = client.get("/api/groups/mine", headers=other)
    assert r.status_code == 200
    body = r.text
    assert "email" not in body and "phone" not in body and "@x.id" not in body and "avatar" not in body
    assert set(r.json()[0]["members"][0]) == {"user_id", "username", "full_name", "nickname", "group_role", "joined_at"}


def test_group_rate_limits(client, auth, rate_limit_on):
    for i in range(10):
        assert client.post("/api/groups", json={"name": f"G{i}"}, headers=auth).status_code == 201
    r = client.post("/api/groups", json={"name": "G11"}, headers=auth)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"


def test_membership_changes_audited(client, auth, other, db):
    g = _mk(client, auth)
    _add(client, auth, g["id"], "petani2")
    uid = client.get("/api/me", headers=other).json()["id"]
    client.delete(f"/api/groups/{g['id']}/members/{uid}", headers=auth)
    acts = list(
        db.scalars(
            select(AuditLog.action)
            .where(AuditLog.entity == "farmer_group", AuditLog.entity_id == g["id"])
            .order_by(AuditLog.id)
        )
    )
    assert acts == ["group_create", "group_member_add", "group_member_remove"]


def test_group_for_member_admin_audited(client, auth, other, admin, db):
    from app.api.groups import group_for_member
    from app.errors import ApiError
    from app.models import User

    g = _mk(client, auth)
    adm = db.scalar(select(User).where(User.username == "admin1"))
    pet2 = db.scalar(select(User).where(User.username == "petani2"))
    assert group_for_member(db, g["id"], adm, None).id == g["id"]
    assert (
        db.scalar(select(AuditLog).where(AuditLog.action == "admin_view", AuditLog.entity == "farmer_group"))
        is not None
    )
    for uid, _code in ((pet2, "not_group_member"),):
        try:
            group_for_member(db, g["id"], uid, None)
        except ApiError as e:
            assert e.code == "not_found" and e.status_code == 404
        else:
            raise AssertionError
    try:
        group_for_member(db, 99999, adm, None)
    except ApiError as e:
        assert e.status_code == 404


def test_non_member_indistinguishable_from_missing(client, auth, other):
    g = _mk(client, auth)
    uid = client.get("/api/me", headers=other).json()["id"]
    for gid_real, gid_fake in ((g["id"], 99999),):
        a = _add(client, other, gid_real, "petani1")
        b = _add(client, other, gid_fake, "petani1")
        assert (a.status_code, a.json()) == (b.status_code, b.json()) == (404, a.json())
        a = client.delete(f"/api/groups/{gid_real}/members/{uid}", headers=other)
        b = client.delete(f"/api/groups/{gid_fake}/members/{uid}", headers=other)
        assert a.status_code == b.status_code == 404 and a.json() == b.json()
    # a plain member still learns the group exists: 403 not_leader
    _add(client, auth, g["id"], "petani2")
    assert _add(client, other, g["id"], "petani1").json()["code"] == "not_leader"


def test_group_for_member_non_member_is_404(client, auth, other, db):
    from app.api.groups import group_for_member
    from app.errors import ApiError
    from app.models import User

    g = _mk(client, auth)
    pet2 = db.scalar(select(User).where(User.username == "petani2"))
    errs = []
    for gid in (g["id"], 99999):
        try:
            group_for_member(db, gid, pet2, None)
        except ApiError as e:
            errs.append((e.status_code, e.code, e.detail))
    assert len(errs) == 2 and errs[0] == errs[1] == (404, "not_found", "Kelompok tidak ditemukan")


def test_admin_cannot_change_members_and_mine_excludes_others(client, auth, other, admin):
    g = _mk(client, auth)
    uid = client.get("/api/me", headers=auth).json()["id"]
    assert _add(client, admin, g["id"], "petani2").status_code == 404
    assert client.delete(f"/api/groups/{g['id']}/members/{uid}", headers=admin).status_code == 404
    assert client.get("/api/groups/mine", headers=other).json() == []
    assert client.get("/api/groups/mine", headers=admin).json() == []


def test_deleted_leader_not_counted_and_blank_name(client, auth, other, db):
    from datetime import datetime

    from app.models import User

    g = _mk(client, auth)
    _add(client, auth, g["id"], "petani2", group_role="leader")
    db.scalar(select(User).where(User.username == "petani2")).deleted_at = datetime.now(UTC)
    db.flush()
    me = client.get("/api/me", headers=auth).json()["id"]
    r = client.delete(f"/api/groups/{g['id']}/members/{me}", headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "last_leader"
    assert client.post("/api/groups", json={"name": "   "}, headers=auth).status_code == 422


def test_add_member_race_returns_409(client, auth, other, db, monkeypatch):
    from sqlalchemy.orm import Session

    g = _mk(client, auth)
    assert _add(client, auth, g["id"], "petani2").status_code == 201
    uid = client.get("/api/me", headers=other).json()["id"]
    real_get = Session.get

    def blind(self, entity, ident, *a, **kw):  # pre-check misses the row the other request just inserted
        if entity is FarmerGroupMember and ident == (g["id"], uid):
            return None
        return real_get(self, entity, ident, *a, **kw)

    monkeypatch.setattr(Session, "get", blind)
    r = _add(client, auth, g["id"], "petani2")
    assert r.status_code == 409 and r.json()["code"] == "already_member"


def test_leader_dissolves_group(client, auth, other, db):
    g = _mk(client, auth)
    _add(client, auth, g["id"], "petani2")
    f = client.post(
        "/api/fields", json={"name": "L", "coords": _square(-8.3, 113.6), "farmer_group_id": g["id"]}, headers=other
    )
    assert f.status_code == 201, f.text
    r = client.delete(f"/api/groups/{g['id']}", headers=auth)
    assert r.status_code == 204
    assert client.get("/api/groups/mine", headers=auth).json() == []
    assert client.get("/api/groups/mine", headers=other).json() == []
    assert db.scalars(select(FarmerGroupMember).where(FarmerGroupMember.group_id == g["id"])).all() == []
    assert db.get(FarmerGroup, g["id"]) is None
    assert db.get(Field, f.json()["id"]).farmer_group_id is None
    row = db.scalar(select(AuditLog).where(AuditLog.action == "group_dissolve", AuditLog.entity_id == g["id"]))
    assert row is not None and row.details == {"members": 2}


def test_sole_leader_can_dissolve(client, auth):
    g = _mk(client, auth)
    assert client.delete(f"/api/groups/{g['id']}", headers=auth).status_code == 204


def test_member_cannot_dissolve(client, auth, other):
    g = _mk(client, auth)
    _add(client, auth, g["id"], "petani2")
    r = client.delete(f"/api/groups/{g['id']}", headers=other)
    assert r.status_code == 403 and r.json()["code"] == "not_leader"


def test_non_member_dissolve_404(client, auth, other, admin):
    g = _mk(client, auth)
    for h in (other, admin):
        r = client.delete(f"/api/groups/{g['id']}", headers=h)
        assert r.status_code == 404 and r.json()["code"] == "not_found"
