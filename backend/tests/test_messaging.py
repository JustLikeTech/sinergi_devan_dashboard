import smtplib
from types import SimpleNamespace

import pytest

from app.services import messaging


class FakeSmtp:
    calls: list[str] = []

    def __init__(self, host, port, timeout=None):
        assert timeout == 15
        self.calls.append(f"{type(self).__name__}:{port}")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.calls.append("starttls")

    def login(self, *a):
        self.calls.append("login")

    def send_message(self, msg):
        self.calls.append("send")


class FakeSmtpSsl(FakeSmtp):
    pass


@pytest.fixture
def smtp(monkeypatch):
    FakeSmtp.calls = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtpSsl)
    return FakeSmtp.calls


def _send(monkeypatch, port):
    cfg = SimpleNamespace(smtp_host="h", smtp_port=port, smtp_user="u", smtp_password="p", smtp_from="f@x.id")
    monkeypatch.setattr(messaging, "get_settings", lambda: cfg)
    messaging.SmtpEmailSender().send("a@b.id", "halo")


def test_smtp_465_uses_ssl(monkeypatch, smtp):
    _send(monkeypatch, 465)
    assert smtp == ["FakeSmtpSsl:465", "login", "send"]


def test_smtp_587_starttls(monkeypatch, smtp):
    _send(monkeypatch, 587)
    assert smtp == ["FakeSmtp:587", "starttls", "login", "send"]


def test_smtp_other_port_plain(monkeypatch, smtp):
    _send(monkeypatch, 25)
    assert smtp == ["FakeSmtp:25", "login", "send"]
