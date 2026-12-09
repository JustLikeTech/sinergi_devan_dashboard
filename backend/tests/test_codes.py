import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.errors import ApiError
from app.models import AppSetting, AuthCode
from app.services import codes, messaging
from app.services.codes import consume_link_token, issue_code, issue_link_token, verify_code
from app.services.messaging import ConsoleSender, StubSender

PHONE = "+6281234567890"


@pytest.fixture
def sender(monkeypatch):
    s = StubSender()
    monkeypatch.setattr(codes, "whatsapp_sender", lambda: s)
    monkeypatch.setattr(codes, "email_sender", lambda: s)
    return s


def _issue(db, user, **kw):
    return issue_code(db, user, "login", "whatsapp", PHONE, ip="10.0.0.1", **kw)


def _code_error(fn, *a, **kw):
    with pytest.raises(ApiError) as e:
        fn(*a, **kw)
    return e.value


def test_issue_and_verify_code(db, user, sender):
    code = _issue(db, user)
    assert len(code) == 6 and code.isdigit()
    dest, text = sender.sent[0]
    assert dest == PHONE and code in text and "5 menit" in text
    verify_code(db, user, "login", code)
    assert _code_error(verify_code, db, user, "login", code).code == "code_invalid"  # single use


def test_code_hash_only_stored(db, user, sender):
    code = _issue(db, user)
    row = db.scalar(select(AuthCode))
    assert row.code_hash != code and len(row.code_hash) == 64
    assert row.destination_masked == "0812 •••• 7890"


def test_wrong_code_counts_attempts(db, user, sender):
    code = _issue(db, user)
    for _ in range(5):
        assert (
            _code_error(verify_code, db, user, "login", "000000" if code != "000000" else "111111").code
            == "code_invalid"
        )
    assert _code_error(verify_code, db, user, "login", code).code == "code_attempts"


def test_expired_code(db, user, sender):
    code = _issue(db, user, ttl_seconds=-1)
    assert _code_error(verify_code, db, user, "login", code).code == "code_expired"


def test_resend_cooldown(db, user, sender):
    _issue(db, user)
    e = _code_error(_issue, db, user)
    assert e.status_code == 429 and e.code == "code_cooldown"


def test_admin_issued_code_does_not_trigger_cooldown(db, user, sender):
    issue_code(db, user, "password_reset", "admin", None, ip=None, created_by=user.id)
    issue_code(db, user, "password_reset", "whatsapp", PHONE, ip="10.0.0.1")  # no code_cooldown


def test_hourly_limit_per_user(db, user, sender):
    now = datetime.now(UTC)
    for m in (50, 40, 30, 20, 2):
        db.add(
            AuthCode(
                user_id=user.id,
                purpose="login",
                channel="whatsapp",
                destination_masked="x",
                code_hash="h",
                expires_at=now,
                created_at=now - timedelta(minutes=m),
            )
        )
    db.flush()
    e = _code_error(_issue, db, user)
    assert e.status_code == 429 and e.code == "code_limit"


def test_bind_value_must_match(db, user, sender):
    code = _issue(db, user, bind="+6281111111111")
    assert _code_error(verify_code, db, user, "login", code, bind="+6282222222222").code == "code_invalid"
    verify_code(db, user, "login", code, bind="+6281111111111")


def test_admin_code_skips_limits_and_sending(db, user, sender):
    issue_code(db, user, "password_reset", "admin", None, ip=None, created_by=user.id)
    b = issue_code(db, user, "password_reset", "admin", None, ip=None, created_by=user.id)
    assert sender.sent == [] and db.scalar(select(AuthCode.destination_masked)) == "-"
    verify_code(db, user, "password_reset", b)


def test_link_token_single_use(db, user, sender):
    token = issue_link_token(db, user, "verify_email", "budi@contoh.id", ip="10.0.0.1")
    assert token in sender.sent[0][1]
    assert db.scalar(select(AuthCode.code_hash)) != token
    assert consume_link_token(db, token, "verify_email").user_id == user.id
    assert _code_error(consume_link_token, db, token, "verify_email").code == "link_invalid"
    assert _code_error(consume_link_token, db, "nope", "verify_email").code == "link_invalid"


def test_console_sender_hides_text_outside_dev(caplog):
    with caplog.at_level(logging.INFO):
        ConsoleSender("whatsapp").send(PHONE, "Kode Sawahku Anda: 654321.")
    assert "654321" not in caplog.text and PHONE not in caplog.text and "0812 •••• 7890" in caplog.text


def test_console_sender_prints_text_in_dev(caplog, monkeypatch):
    monkeypatch.setattr(messaging.get_settings(), "env", "dev")
    with caplog.at_level(logging.INFO):
        ConsoleSender("whatsapp").send(PHONE, "Kode: 654321")
    assert "[whatsapp] ke 0812 •••• 7890: Kode: 654321" in caplog.text


def test_wrong_attempt_survives_rollback(db, user, sender):
    code = _issue(db, user)
    _code_error(verify_code, db, user, "login", "000000" if code != "000000" else "111111")
    db.rollback()
    assert db.scalar(select(AuthCode.attempts)) == 1


def test_per_ip_limit(db, user, sender):
    now = datetime.now(UTC)
    for i in range(20):
        db.add(
            AuthCode(
                user_id=user.id,
                purpose="verify_phone",
                channel="whatsapp",
                destination_masked="x",
                code_hash="h",
                expires_at=now,
                ip="10.0.0.1",
                created_by=user.id,
                created_at=now - timedelta(minutes=5 + i),
            )
        )
    db.flush()
    e = _code_error(_issue, db, user)  # created_by rows do not count for the user, but do for the IP
    assert e.status_code == 429 and e.code == "code_limit"


def test_admin_codes_do_not_block_user_sends(db, user, sender):
    for _ in range(6):
        issue_code(db, user, "password_reset", "admin", None, ip=None, created_by=user.id)
    assert _issue(db, user)


def test_expired_link_token(db, user, sender):
    token = issue_link_token(db, user, "verify_email", "budi@contoh.id", ip=None)
    db.execute(AuthCode.__table__.update().values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    assert _code_error(consume_link_token, db, token, "verify_email").code == "link_invalid"


def test_code_of_other_purpose_rejected(db, user, sender):
    code = _issue(db, user)
    assert _code_error(verify_code, db, user, "verify_phone", code).code == "code_invalid"


def test_send_failure_logs_only_exception_type(db, user, monkeypatch, caplog):
    class Boom:
        def send(self, *a):
            raise RuntimeError("550 rejected budi@contoh.id")

    monkeypatch.setattr(codes, "whatsapp_sender", lambda: Boom())
    with caplog.at_level(logging.INFO), pytest.raises(codes.SendError):
        _issue(db, user)
    assert "budi@contoh.id" not in caplog.text and "RuntimeError" in caplog.text
    assert all(r.exc_info is None for r in caplog.records)


def _otp(db, **v):
    db.add(AppSetting(key="otp", value={"ttl_seconds": 300, "resend_seconds": 60, "max_sends_per_hour": 5, **v}))
    db.flush()


def test_otp_setting_changes_cooldown(db, user, sender):
    _otp(db, resend_seconds=30)
    now = datetime.now(UTC)
    db.add(
        AuthCode(
            user_id=user.id,
            purpose="login",
            channel="whatsapp",
            destination_masked="x",
            code_hash="h",
            expires_at=now,
            created_at=now - timedelta(seconds=45),
        )
    )
    db.flush()
    _issue(db, user)  # 45 s ago is past the 30 s cooldown (default 60 s would refuse)


def test_otp_setting_changes_hourly_limit_and_ttl(db, user, sender):
    _otp(db, max_sends_per_hour=2, ttl_seconds=120)
    now = datetime.now(UTC)
    for m in (50, 40):
        db.add(
            AuthCode(
                user_id=user.id,
                purpose="login",
                channel="whatsapp",
                destination_masked="x",
                code_hash="h",
                expires_at=now,
                created_at=now - timedelta(minutes=m),
            )
        )
    db.flush()
    assert _code_error(_issue, db, user).code == "code_limit"
    db.execute(AuthCode.__table__.delete().where(AuthCode.created_at < now - timedelta(minutes=45)))
    _issue(db, user)
    row = db.scalar(select(AuthCode).order_by(AuthCode.id.desc()).limit(1))
    assert 100 < (row.expires_at - row.created_at).total_seconds() <= 120


def test_verify_code_returns_consumed_row(db, user, sender):
    row = verify_code(db, user, "login", _issue(db, user))
    assert row.channel == "whatsapp" and row.consumed_at is not None
