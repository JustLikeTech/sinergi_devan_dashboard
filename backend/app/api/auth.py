"""
app/api/auth.py — Endpoint autentikasi

Endpoints:
    POST /api/auth/register  → daftar akun baru
    POST /api/auth/login     → login, dapat JWT token
    GET  /api/auth/me        → data user yang sedang login (butuh token)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from datetime import datetime, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas.user import UserRegister, UserLogin, UserOut, TokenResponse
from app.security import (
    hash_password,
    verify_password,
)
from app.services.sessions import (
    clear_session_cookie, create_session_token, get_current_user, set_session_cookie,
)

router = APIRouter(prefix="/api/auth", tags=["Auth"])

# ---- Endpoints ----

@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: UserRegister, db: Session = Depends(get_db)):
    """
    Daftar akun baru.

    - username harus unik (huruf, angka, titik, underscore, 3-20 karakter; disimpan huruf kecil)
    - email harus unik dan valid
    - password minimal 6 karakter
    - role selalu "user" (field role dari body diabaikan)
    """
    username = body.username.lower()  # users.username CHECK only allows lowercase
    # Cek username sudah dipakai
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username sudah dipakai",
        )

    # Cek email sudah dipakai
    if db.query(User).filter(User.email == body.email).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email sudah terdaftar",
        )

    user = User(
        username=username,
        email=body.email,
        password_hash=hash_password(body.password),
        full_name=body.full_name or username,
        role="user",  # admin tidak boleh self-register
        user_type="petani",
        status="active",
        # shortcut: no 21+ checkbox in old UI; M2 register enforces age_confirmed
        age_confirmed_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return user


@router.post("/login", response_model=TokenResponse)
def login(body: UserLogin, response: Response, db: Session = Depends(get_db)):
    """
    Login dengan username (atau email) + password.

    Returns:
        JWT access token (berlaku sesuai JWT_TTL_HOURS) + data user.
    """
    user = db.query(User).filter(
        or_(User.username == body.username.lower(), User.email == body.username)
    ).first()

    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Username atau password salah",
        )

    token = create_session_token(user)
    set_session_cookie(response, token)

    return TokenResponse(
        access_token=token,
        user=UserOut.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout():
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookie(response)
    return response


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """
    Ambil data user yang sedang login.

    Butuh header: Authorization: Bearer <token>
    """
    return current_user