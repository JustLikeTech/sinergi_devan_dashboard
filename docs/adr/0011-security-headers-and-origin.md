# ADR-0011: Security headers, same-origin policy and body limits

Status: Accepted (M6, 2026-12)

Context: TRD sections 1 and 8 want one origin, a strict CSP and a size limit at the proxy. The code is in `backend/app/middleware.py` (M6.2).

Decision:
- Every response gets `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` (OSM tiles need a Referer origin), `X-Frame-Options: DENY`, `Permissions-Policy: geolocation=(self), camera=(), microphone=(), payment=(), usb=()` and `Cross-Origin-Opener-Policy: same-origin`.
- CSP for pages: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:` plus `TILE_ORIGINS` (`https://server.arcgisonline.com`, `https://tile.openstreetmap.org`); `connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`. No inline script or style.
- `/docs` and `/redoc` keep working with their own `DOCS_CSP` (jsDelivr and the FastAPI logo allowed).
- Pages and static files get `Cache-Control: no-cache`, so the browser revalidates by ETag. API responses are left alone.
- No CORS middleware unless `ALLOWED_ORIGINS` is non-empty (it is `[]` by default).
- `OriginCheckMiddleware`: a POST, PUT, PATCH or DELETE to `/api` with an `Origin` header is refused with 403 `bad_origin` unless the origin is listed or its host equals the `Host` header (so it also works behind Caddy). A request without `Origin` passes.
- `BodySizeLimitMiddleware`: a declared `Content-Length` above 2 MiB (non-multipart) or `max_geotiff_mb + 1` MiB (multipart) gets 413 `payload_too_large`. Caddy caps at `max_size 1100MB`; chunked bodies are bounded there.
- The session still travels as a Bearer token as well as a cookie. TRD 8 allows Bearer with a strict CSP, and the tests use it.
- uvicorn runs with `--forwarded-allow-ips *`, because only Caddy can reach the app on the compose network. Publishing port 8000 would let anyone spoof their IP.

pip-audit exceptions (CI runs `pip-audit` with these two `--ignore-vuln` flags):
- `PYSEC-2026-4298` (python-jose): key confusion only when `algorithms` is unrestricted. `app/security.py` decodes with `algorithms=[ALGORITHM]`.
- `PYSEC-2026-1325` (ecdsa): a timing leak in P-256 signing. The app never signs with ECDSA.
- Pillow is 13.0.0 and pydantic-settings is 2.14.2 after the audit. Remove an exception when the library ships a fix.

Consequences:
- A new tile host must be added to `TILE_ORIGINS`, or the map goes blank.
- A JSON body above 2 MiB needs the constant raised.
- A future cross-origin client must set `ALLOWED_ORIGINS`.
