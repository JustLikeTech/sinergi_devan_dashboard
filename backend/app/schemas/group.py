"""Farmer group payloads. Member rows never carry email, phone or avatar."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, StringConstraints
from typing import Annotated


class GroupCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    regency: str | None = None
    village: str | None = None


class MemberAdd(BaseModel):
    username: str
    group_role: Literal["member", "leader"] = "member"


class MemberOut(BaseModel):
    user_id: int
    username: str
    full_name: str
    nickname: str | None = None
    group_role: str
    joined_at: datetime


class GroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    regency: str | None = None
    village: str | None = None


class MyGroupOut(GroupOut):
    my_role: str
    members: list[MemberOut]
