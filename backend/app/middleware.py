"""Request id, security headers, Origin check and body size limit (M6.2)."""

import logging
import re
import uuid
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import get_settings
from app.errors import _server_error

_VALID_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_log = logging.getLogger("app")

TILE_ORIGINS = ("https://server.arcgisonline.com", "https://tile.openstreetmap.org")
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data: blob: " + " ".join(TILE_ORIGINS) + "; connect-src 'self'; font-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
DOCS_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
    "frame-ancestors 'none'"
)
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",  # OSM tiles need a Referer origin
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "geolocation=(self), camera=(), microphone=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def _apply_security_headers(path: str, response) -> None:
    docs = path.startswith(("/docs", "/redoc"))
    response.headers["Content-Security-Policy"] = DOCS_CSP if docs else CSP
    for key, value in _SECURITY_HEADERS.items():
        response.headers[key] = value
    if not path.startswith("/api") and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-cache"  # ETag revalidation (H3)


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request.state.request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        try:
            response = await call_next(request)
        except Exception as exc:
            # Answered here (not by Starlette's outermost handler) so the 500 carries the request id.
            _log.error("unhandled error request_id=%s", request.state.request_id, exc_info=exc)
            response = _server_error(request, exc)
            _apply_security_headers(request.url.path, response)
        response.headers["X-Request-ID"] = request.state.request_id
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        _apply_security_headers(request.url.path, response)
        return response


class OriginCheckMiddleware:
    """Refuse state-changing /api requests sent from another site (CSRF defence for Bearer-less cookie use)."""

    def __init__(self, app, allowed_origins: list[str]):
        self.app = app
        self.allowed = set(allowed_origins)

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] == "http"
            and scope["method"] in ("POST", "PUT", "PATCH", "DELETE")
            and scope["path"].startswith("/api")
        ):
            headers = Request(scope).headers
            origin = headers.get("origin")
            if origin is not None and origin not in self.allowed and urlsplit(origin).netloc != headers.get("host"):
                body = {"detail": "Permintaan dari situs lain ditolak", "code": "bad_origin"}
                return await JSONResponse(body, status_code=403)(scope, receive, send)
        await self.app(scope, receive, send)


class BodySizeLimitMiddleware:
    """413 on a declared Content-Length above the limit; chunked bodies are bounded by Caddy (H4)."""

    def __init__(self, app, json_limit: int, multipart_limit: int):
        self.app = app
        self.json_limit = json_limit
        self.multipart_limit = multipart_limit

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = Request(scope).headers
            limit = (
                self.multipart_limit
                if headers.get("content-type", "").startswith("multipart/form-data")
                else self.json_limit
            )
            length = headers.get("content-length", "")
            if length.isdigit() and int(length) > limit:
                body = {"detail": "Ukuran permintaan terlalu besar", "code": "payload_too_large"}
                return await JSONResponse(body, status_code=413)(scope, receive, send)
        await self.app(scope, receive, send)


def body_limits() -> tuple[int, int]:
    return 2 * 1024 * 1024, (get_settings().max_geotiff_mb + 1) * 1024 * 1024
