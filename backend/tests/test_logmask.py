import logging

from app.logmask import TokenMaskFilter


def _record(path):
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1234", "GET", path, "1.1", 303),
        None,
    )


def test_token_masked_in_access_record():
    r = _record("/api/auth/verify-email?token=abc_DEF-123&x=1")
    assert TokenMaskFilter().filter(r) is True
    msg = r.getMessage()
    assert "token=***" in msg and "abc_DEF-123" not in msg and "x=1" in msg


def test_record_without_token_untouched():
    r = _record("/api/health")
    TokenMaskFilter().filter(r)
    assert "/api/health" in r.getMessage()


def test_filter_installed_on_uvicorn_access():
    import app.main  # noqa: F401

    assert any(isinstance(f, TokenMaskFilter) for f in logging.getLogger("uvicorn.access").filters)
