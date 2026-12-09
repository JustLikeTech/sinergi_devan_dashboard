"""Route table for the HTML pages (clean URLs, R36): public pages in frontend/public, app pages in frontend/app.

Each row is one URL -> one file. `/app/*` pages need a valid session cookie; without one the
browser is sent (303) to the login page with `next` set. Anything else falls through to the
StaticFiles mount in main.py (assets, 404.html).
"""

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR
from app.db import get_db
from app.services.sessions import get_optional_user

WEB_ROOT: Path = BACKEND_DIR.parent / "frontend" / "public"
APP_ROOT: Path = WEB_ROOT.parent / "app"  # outside WEB_ROOT: only the guarded routes below can serve it
PAGES: dict[str, str] = {
    "/": "index.html",
    "/komponen": "komponen.html",
    "/legal/privasi": "legal/privasi.html",
    "/legal/ketentuan": "legal/ketentuan.html",
    "/legal/cookie": "legal/cookie.html",
    "/auth/login": "auth/login.html",
    "/auth/verify-code": "auth/verify-code.html",
    "/auth/register": "auth/register.html",
    "/auth/forgot-password": "auth/forgot-password.html",
    "/auth/reset-password": "auth/reset-password.html",
}
APP_PAGES: dict[str, str] = {  # relative to APP_ROOT
    "/app/dasbor": "dasbor.html",
    "/app/lahan": "lahan.html",
    "/app/unggah": "unggah.html",
    "/app/analisis": "analisis.html",
    "/app/kelompok": "kelompok.html",
    "/app/profil": "profil.html",
}
APP_DYNAMIC: dict[str, str] = {  # int path parameter; same session rule (R62)
    "/app/lahan/{item_id:int}": "lahan.html",
    "/app/analisis/{item_id:int}": "analisis-detail.html",
    "/app/unggah/batch/{item_id:int}": "batch.html",
}
ADMIN_PAGES: dict[str, str] = {  # relative to APP_ROOT; admin role only (R93)
    "/admin/users": "admin/users.html",
    "/admin/content": "admin/content.html",
    "/admin/reports": "admin/reports.html",
    "/admin/audit-log": "admin/audit-log.html",
}
ADMIN_DYNAMIC: dict[str, str] = {"/admin/users/{item_id:int}": "admin/user.html"}
REDIRECTS: dict[str, str] = {
    "/app": "/app/dasbor",
    "/admin": "/admin/users",
    "/admin/roles": "/admin/users?role=admin",
    "/tentang": "/#tentang",
    "/layanan": "/#layanan",
    "/kontak": "/#kontak",
    "/panduan-daftar": "/auth/register#panduan",
}

router = APIRouter(include_in_schema=False)


def _html(file: str, root: Path = WEB_ROOT) -> FileResponse:
    # session-guarded pages are no-store so Back after logout cannot restore them from the bfcache
    cache = "no-store" if root == APP_ROOT else "no-cache"
    return FileResponse(root / file, media_type="text/html", headers={"Cache-Control": cache})


def _public(file: str):
    def endpoint():
        return _html(file)
    return endpoint


def _protected(path: str, file: str):
    def endpoint(request: Request, db: Session = Depends(get_db)):
        if get_optional_user(request, db) is None:
            return RedirectResponse("/auth/login?next=" + quote(path, safe=""), status_code=303)
        return _html(file, APP_ROOT)
    return endpoint


def _protected_dynamic(file: str):
    def endpoint(request: Request, db: Session = Depends(get_db)):
        if get_optional_user(request, db) is None:
            query = "?" + request.url.query if request.url.query else ""
            return RedirectResponse("/auth/login?next=" + quote(request.url.path + query, safe=""), status_code=303)
        return _html(file, APP_ROOT)
    return endpoint


def _admin_only(file: str):
    def endpoint(request: Request, db: Session = Depends(get_db)):
        user = get_optional_user(request, db)
        if user is None:
            query = "?" + request.url.query if request.url.query else ""
            return RedirectResponse("/auth/login?next=" + quote(request.url.path + query, safe=""), status_code=303)
        if user.role != "admin":
            return FileResponse(WEB_ROOT / "403.html", status_code=403, media_type="text/html",
                                headers={"Cache-Control": "no-store"})
        return _html(file, APP_ROOT)
    return endpoint


def _post_back(path: str):
    """Native form POST (JS not loaded yet): body is never read or logged; send the browser back to the page."""
    def endpoint():
        return RedirectResponse(path, status_code=303)
    return endpoint


def _protected_post(path: str):
    def endpoint(request: Request, db: Session = Depends(get_db)):
        if get_optional_user(request, db) is None:
            return RedirectResponse("/auth/login?next=" + quote(path, safe=""), status_code=303)
        return RedirectResponse(path, status_code=303)
    return endpoint


def _redirect(target: str):
    def endpoint():
        return RedirectResponse(target, status_code=303)
    return endpoint


for _path, _file in PAGES.items():
    router.add_api_route(_path, _public(_file), methods=["GET", "HEAD"])
    router.add_api_route(_path, _post_back(_path), methods=["POST"])
for _path, _file in APP_PAGES.items():
    router.add_api_route(_path, _protected(_path, _file), methods=["GET", "HEAD"])
    router.add_api_route(_path, _protected_post(_path), methods=["POST"])
for _path, _file in APP_DYNAMIC.items():
    router.add_api_route(_path, _protected_dynamic(_file), methods=["GET", "HEAD"])
for _path, _file in (*ADMIN_PAGES.items(), *ADMIN_DYNAMIC.items()):
    router.add_api_route(_path, _admin_only(_file), methods=["GET", "HEAD"])
for _path, _target in REDIRECTS.items():
    router.add_api_route(_path, _redirect(_target), methods=["GET", "HEAD"])


def _app_fallback(path: str, request: Request, db: Session = Depends(get_db)):
    """Anything else under /app/ (file paths such as /app/x.html) obeys the same session rule."""
    if get_optional_user(request, db) is None:
        return RedirectResponse("/auth/login?next=" + quote(request.url.path, safe=""), status_code=303)
    if Path(path).parts[:1] == ("admin",):  # admin files are served only through /admin/... (R93)
        return FileResponse(WEB_ROOT / "404.html", status_code=404, media_type="text/html")
    app_dir = APP_ROOT.resolve()
    target = (app_dir / path).resolve()
    if target.is_file() and target.is_relative_to(app_dir):
        return FileResponse(target, headers={"Cache-Control": "no-store"})
    return FileResponse(WEB_ROOT / "404.html", status_code=404, media_type="text/html")


# Registered after the explicit rows so those win.
router.add_api_route("/app/{path:path}", _app_fallback, methods=["GET", "HEAD"])


def _app_fallback_post(request: Request, db: Session = Depends(get_db)):
    return _protected_post(request.url.path)(request, db)


router.add_api_route("/app/{path:path}", _app_fallback_post, methods=["POST"])
