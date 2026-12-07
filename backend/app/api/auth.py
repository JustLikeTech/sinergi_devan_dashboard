"""
app/api/auth.py — Endpoint autentikasi

Endpoints:
    POST /api/auth/register  → daftar akun baru
    POST /api/auth/login     → login, dapat JWT token
    GET  /api/auth/me        → data user yang sedang login (butuh token)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from datetime import datetime, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas.user import UserRegister, UserLogin, UserOut, TokenResponse
from app.security import (
    hash_password,
    verify_password,
    create_access_token,
    decode_access_token,
)

router = APIRouter(prefix="/api/auth", tags=["Auth"])

# HTTPBearer: Swagger UI akan menampilkan satu input box untuk token.
# Lebih simpel dari OAuth2PasswordBearer (yang menampilkan form username/password).
bearer_scheme = HTTPBearer()


# ---- Dependency: ambil current user dari token ----
def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """
    Dependency yang memvalidasi JWT token dan mengembalikan User object.
    Dipakai oleh endpoint yang butuh autentikasi.
    """
    token = credentials.credentials
    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token tidak valid atau sudah kedaluwarsa",
            headers={"WWW-Authenticate": "Bearer"},
        )

    username: str | None = payload.get("sub")
    if username is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token tidak valid",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User tidak ditemukan",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


# ---- Dependency: hanya admin ----
def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Dependency yang memastikan user adalah admin."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak: hanya admin yang diizinkan",
        )
    return current_user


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
def login(body: UserLogin, db: Session = Depends(get_db)):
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

    token = create_access_token(data={"sub": user.username, "role": user.role})

    return TokenResponse(
        access_token=token,
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """
    Ambil data user yang sedang login.

    Butuh header: Authorization: Bearer <token>
    """
    return current_user