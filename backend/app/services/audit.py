"""Catatan audit (INSERT-only untuk role aplikasi)."""

from ipaddress import ip_address

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AuditLog


def client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    try:
        return str(ip_address(host)) if host else None
    except ValueError:  # e.g. TestClient's "testclient"
        return None


def audit(
    db: Session,
    action: str,
    *,
    actor_id: int | None = None,
    entity: str | None = None,
    entity_id: int | None = None,
    details: dict | None = None,
    request: Request | None = None,
) -> None:
    """Tambah satu baris AuditLog; pemanggil yang commit."""
    ip = request_id = None
    if request is not None:
        request_id = getattr(request.state, "request_id", None)
        ip = client_ip(request)
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            details=details,
            ip=ip,
            request_id=request_id,
        )
    )
