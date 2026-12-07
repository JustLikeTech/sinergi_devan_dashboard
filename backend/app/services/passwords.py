"""Aturan kata sandi, normalisasi dan penyamaran nomor/email."""

import re
import string
from pathlib import Path

# Compiled list of well-known weak passwords (English and Indonesian), not exhaustive.
COMMON = frozenset(
    (Path(__file__).resolve().parent.parent / "data" / "common_passwords.txt")
    .read_text(encoding="utf-8").split()
)


def password_problems(pw: str) -> list[str]:
    problems = []
    if len(pw) < 8:
        problems.append("password_too_short")
    if len(pw.encode("utf-8")) > 72:
        problems.append("password_too_long")
    for code, pattern in (("upper", r"[A-Z]"), ("lower", r"[a-z]"), ("digit", r"[0-9]")):
        if not re.search(pattern, pw):
            problems.append(f"password_no_{code}")
    if not any(c in string.punctuation for c in pw):
        problems.append("password_no_symbol")
    if pw.lower() in COMMON:
        problems.append("password_common")
    return problems


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"[\s-]", "", raw)
    if digits.startswith("+62"):
        digits = digits[1:]
    elif digits.startswith("0"):
        digits = "62" + digits[1:]
    if not re.fullmatch(r"62[1-9][0-9]{7,12}", digits):
        raise ValueError("phone_invalid")
    return "+" + digits


def mask_phone(e164: str) -> str:
    local = "0" + e164[3:]
    return f"{local[:4]} •••• {local[-4:]}"


def mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:1]}•••@{domain}"
