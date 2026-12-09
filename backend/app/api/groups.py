"""Kelompok tani: buat kelompok, kelola anggota. Ringkasan kelompok ada di M4.11."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError
from app.models import FarmerGroup, FarmerGroupMember, Field, User
from app.schemas.group import GroupCreate, GroupOut, MemberAdd, MemberOut, MyGroupOut
from app.services.audit import audit
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/groups", tags=["Groups"])


def _not_found() -> ApiError:
    return ApiError(404, "Kelompok tidak ditemukan", "not_found")


def group_for_member(db: Session, group_id: int, user: User, request: Request | None) -> FarmerGroup:
    """Group the user belongs to (admin: read-only, audited). A non-member gets the same 404 as a
    missing group, so ids cannot be probed (R30)."""
    g = db.get(FarmerGroup, group_id)
    if g is None:
        raise _not_found()
    if db.get(FarmerGroupMember, (group_id, user.id)) is None:
        if user.role != "admin":
            raise _not_found()
        audit(db, "admin_view", actor_id=user.id, entity="farmer_group", entity_id=g.id, request=request)
        db.commit()
    return g


def _member_out(m: FarmerGroupMember, u: User) -> MemberOut:
    return MemberOut(
        user_id=u.id,
        username=u.username,
        full_name=u.full_name,
        nickname=u.nickname,
        group_role=m.group_role,
        joined_at=m.joined_at,
    )


@router.get("/mine", response_model=list[MyGroupOut])
def my_groups(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    mine = select(FarmerGroupMember.group_id).where(FarmerGroupMember.user_id == current_user.id)
    groups = db.scalars(select(FarmerGroup).where(FarmerGroup.id.in_(mine)).order_by(FarmerGroup.id)).all()
    rows = db.execute(
        select(FarmerGroupMember, User)
        .join(User, User.id == FarmerGroupMember.user_id)
        .where(FarmerGroupMember.group_id.in_([g.id for g in groups]), User.deleted_at.is_(None))
        .order_by(FarmerGroupMember.joined_at, User.id)
    ).all()
    by_group: dict[int, list[MemberOut]] = {}
    for m, u in rows:
        by_group.setdefault(m.group_id, []).append(_member_out(m, u))
    out = []
    for g in groups:
        members = by_group.get(g.id, [])
        role = next(x.group_role for x in members if x.user_id == current_user.id)
        out.append(
            MyGroupOut(id=g.id, name=g.name, regency=g.regency, village=g.village, my_role=role, members=members)
        )
    return out


@router.post("", response_model=GroupOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/hour", key_func=user_key)
def create_group(
    request: Request,
    response: Response,
    body: GroupCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    g = FarmerGroup(name=body.name, regency=body.regency, village=body.village, created_by=current_user.id)
    db.add(g)
    db.flush()
    db.add(FarmerGroupMember(group_id=g.id, user_id=current_user.id, group_role="leader"))
    audit(db, "group_create", actor_id=current_user.id, entity="farmer_group", entity_id=g.id, request=request)
    db.commit()
    return g


def _require_leader(db: Session, group_id: int, user: User, *, refresh: bool = False) -> None:
    """404 for a non-member or missing group (admins write nothing), 403 not_leader for a plain member."""
    m = db.get(FarmerGroupMember, (group_id, user.id))
    if m is None:
        raise _not_found()
    if refresh:
        db.refresh(m)
    if m.group_role != "leader":
        raise ApiError(403, "Hanya ketua kelompok yang dapat mengubah anggota.", "not_leader")


@router.post("/{group_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/hour", key_func=user_key)
def add_member(
    request: Request,
    response: Response,
    group_id: int,
    body: MemberAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_leader(db, group_id, current_user)
    target = db.scalar(select(User).where(User.username == body.username, User.deleted_at.is_(None)))
    if target is None:
        raise ApiError(404, "Pengguna tidak ditemukan", "user_not_found")
    if db.get(FarmerGroupMember, (group_id, target.id)) is not None:
        raise ApiError(409, "Pengguna sudah menjadi anggota kelompok ini.", "already_member")
    m = FarmerGroupMember(group_id=group_id, user_id=target.id, group_role=body.group_role)
    db.add(m)
    try:
        db.flush()
    except IntegrityError:  # a concurrent add won the race past the pre-check above
        db.rollback()
        raise ApiError(409, "Pengguna sudah menjadi anggota kelompok ini.", "already_member") from None
    audit(
        db,
        "group_member_add",
        actor_id=current_user.id,
        entity="farmer_group",
        entity_id=group_id,
        details={"user_id": target.id, "group_role": body.group_role},
        request=request,
    )
    db.commit()
    db.refresh(m)
    return _member_out(m, target)


@router.delete("/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    request: Request,
    group_id: int,
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user_id == current_user.id:
        if db.get(FarmerGroupMember, (group_id, user_id)) is None:
            raise _not_found()
    else:
        _require_leader(db, group_id, current_user)
    db.scalar(select(FarmerGroup.id).where(FarmerGroup.id == group_id).with_for_update())
    if user_id != current_user.id:
        _require_leader(db, group_id, current_user, refresh=True)  # role may have changed while waiting
    m = db.get(FarmerGroupMember, (group_id, user_id))
    if m is None:
        raise ApiError(404, "Anggota tidak ditemukan", "not_found")
    db.refresh(m)
    if m.group_role == "leader":
        leaders = db.scalars(
            select(FarmerGroupMember.user_id)
            .join(User, User.id == FarmerGroupMember.user_id)
            .where(
                FarmerGroupMember.group_id == group_id,
                FarmerGroupMember.group_role == "leader",
                User.deleted_at.is_(None),
            )
        ).all()
        if len(leaders) <= 1:
            raise ApiError(
                409,
                "Kelompok harus memiliki minimal satu ketua. Bila semua ingin berhenti, bubarkan kelompok.",
                "last_leader",
            )
    db.execute(
        update(Field).where(Field.owner_id == user_id, Field.farmer_group_id == group_id).values(farmer_group_id=None)
    )
    db.delete(m)
    audit(
        db,
        "group_member_remove",
        actor_id=current_user.id,
        entity="farmer_group",
        entity_id=group_id,
        details={"user_id": user_id},
        request=request,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def dissolve_group(
    request: Request,
    group_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_leader(db, group_id, current_user)
    db.scalar(select(FarmerGroup.id).where(FarmerGroup.id == group_id).with_for_update())
    _require_leader(db, group_id, current_user, refresh=True)  # role may have changed while waiting
    n = db.scalar(select(func.count()).select_from(FarmerGroupMember).where(FarmerGroupMember.group_id == group_id))
    db.execute(update(Field).where(Field.farmer_group_id == group_id).values(farmer_group_id=None))
    db.execute(delete(FarmerGroupMember).where(FarmerGroupMember.group_id == group_id))
    db.execute(delete(FarmerGroup).where(FarmerGroup.id == group_id))
    audit(
        db,
        "group_dissolve",
        actor_id=current_user.id,
        entity="farmer_group",
        entity_id=group_id,
        details={"members": n},
        request=request,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
