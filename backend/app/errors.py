"""Satu format galat untuk seluruh API: {"detail": "<pesan>", "code": "<kode>"}."""

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "too_large",
    422: "validation_error",
    423: "account_locked",
    429: "rate_limited",
    500: "server_error",
}


class ApiError(HTTPException):
    def __init__(
        self, status_code: int, detail: str, code: str, headers: dict | None = None, errors: list[dict] | None = None
    ):
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code
        self.errors = errors  # 422 only: [{"field", "detail", "code"}]


class SendError(Exception):
    """The WhatsApp or email sender failed; answered 503 send_failed (handler below)."""


def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    fallback = "bad_request" if 400 <= exc.status_code < 500 else "server_error"
    code = getattr(exc, "code", None) or STATUS_CODES.get(exc.status_code, fallback)
    detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    body = {"detail": detail, "code": code}
    if getattr(exc, "errors", None):
        body["errors"] = exc.errors
    return JSONResponse(body, status_code=exc.status_code, headers=exc.headers)


def _detail(e: dict) -> str:
    if e["type"] == "missing":
        return "Kolom wajib diisi"
    if e["type"] == "value_error":  # our own validators raise Indonesian messages
        return str(e["ctx"]["error"])
    return "Isi kolom tidak valid"


def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {
            "field": "body" if isinstance(e["loc"][-1], int) else str(e["loc"][-1]),  # bad JSON: ("body", pos)
            "detail": _detail(e),
            "code": e["type"],
        }
        for e in exc.errors()
    ]
    return JSONResponse(
        {"detail": "Ada kolom yang perlu diperbaiki", "code": "validation_error", "errors": errors},
        status_code=422,
    )


def _rate_limited(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    # shortcut: Retry-After is the whole window, not the time left; fine for a thesis site.
    retry = str(exc.limit.limit.get_expiry())
    return JSONResponse(
        {"detail": "Terlalu banyak permintaan, coba lagi nanti", "code": "rate_limited"},
        status_code=429,
        headers={"Retry-After": retry},
    )


def _send_failed(request: Request, exc: SendError) -> JSONResponse:
    return JSONResponse(
        {"detail": "Kode belum bisa dikirim. Coba lagi beberapa saat lagi.", "code": "send_failed"}, status_code=503
    )


def _server_error(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Terjadi kesalahan pada server", "code": "server_error"}, status_code=500)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(RateLimitExceeded, _rate_limited)
    app.add_exception_handler(SendError, _send_failed)
    app.add_exception_handler(Exception, _server_error)
