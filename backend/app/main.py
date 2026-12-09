"""
app/main.py — Entry point FastAPI Sawahku (PostgreSQL/PostGIS)

Jalankan dari folder backend/:
    venv/Scripts/python.exe -m uvicorn app.main:app

Lalu buka:
    http://localhost:8000/              → Beranda (frontend/public, same origin)
    http://localhost:8000/api/health    → cek status server + database
    http://localhost:8000/docs          → dokumentasi API (Swagger UI)

Skema database dibuat oleh Alembic (`alembic upgrade head`), bukan di sini.
"""

import logging
from datetime import UTC, datetime, timedelta

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import pages
from app.api import (
    admin,
    analyses,
    auth,
    batches,
    consents,
    cyclegan_ndvi,
    dashboard,
    field_insight,
    field_io,
    fields,
    groups,
    images,
    me,
    orthomosaic,
    reference,
    subplots,
    synthetic_ndvi,
)
from app.config import get_settings
from app.db import get_db
from app.errors import install_error_handlers
from app.logmask import TokenMaskFilter
from app.middleware import (
    BodySizeLimitMiddleware,
    OriginCheckMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    body_limits,
)
from app.services.appsettings import get_setting
from app.services.ratelimit import limiter

VERSION = "0.5.0"

logging.getLogger("uvicorn.access").addFilter(TokenMaskFilter())

app = FastAPI(
    title="Sawahku API",
    description="Backend untuk sistem monitoring lahan sawah & edamame",
    version=VERSION,
)

settings = get_settings()
app.state.limiter = limiter
install_error_handlers(app)
# Added innermost first; RequestIdMiddleware last so it is outermost and 413/403/500 carry X-Request-ID.
json_limit, multipart_limit = body_limits()
app.add_middleware(BodySizeLimitMiddleware, json_limit=json_limit, multipart_limit=multipart_limit)
app.add_middleware(OriginCheckMiddleware, allowed_origins=list(settings.allowed_origins))
if settings.allowed_origins:  # same origin by default (H1)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIdMiddleware)

for module in (
    auth,
    me,
    consents,
    admin,
    reference,
    field_io,
    dashboard,
    field_insight,
    fields,
    groups,
    images,
    batches,
    analyses,
    orthomosaic,
    subplots,
    synthetic_ndvi,
    cyclegan_ndvi,
):
    app.include_router(module.router)
app.include_router(pages.router)


@app.get("/api/health")
def health_check(db: Session = Depends(get_db)):
    """Server dan database hidup: {"status": "ok", "db": "ok", "version": ..., "worker": ok|stale|none}."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "db": "ok", "version": VERSION, "worker": _worker_state(db)}


def _worker_state(db: Session) -> str:
    beat = get_setting(db, "worker_heartbeat")
    if not isinstance(beat, dict) or not beat.get("at"):
        return "none"
    try:
        age = datetime.now(UTC) - datetime.fromisoformat(beat["at"])
    except (TypeError, ValueError):
        return "stale"
    return "ok" if age <= timedelta(seconds=90) else "stale"


# Mounted last so every /api route above wins over the static catch-all.
class _Frontend(StaticFiles):
    """ETag alone lets browsers reuse CSS/JS without asking; no-cache makes them revalidate every time."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if path.replace("\\", "/").startswith(("css/", "js/", "vendor/")):  # Windows paths use backslashes
            response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/", _Frontend(directory=pages.WEB_ROOT, html=True), name="frontend")
