"""Pengirim pesan: konsol (dev), stub (tes) dan SMTP. Teks pesan memuat kode, jangan dicatat di luar dev."""

import logging
import smtplib
from email.message import EmailMessage
from typing import Protocol

from app.config import get_settings
from app.services.passwords import mask_email, mask_phone

log = logging.getLogger("sawahku.messaging")


def _mask(destination: str) -> str:
    return mask_email(destination) if "@" in destination else mask_phone(destination)


class MessageSender(Protocol):
    def send(self, destination: str, text: str) -> None: ...


class ConsoleSender:
    def __init__(self, kind: str = "whatsapp"):
        self.kind = kind

    def send(self, destination: str, text: str) -> None:
        if get_settings().env == "dev":
            log.info("[%s] ke %s: %s", self.kind, _mask(destination), text)
        else:
            log.info("[%s] ke %s", self.kind, _mask(destination))


class StubSender:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send(self, destination: str, text: str) -> None:
        self.sent.append((destination, text))


class SmtpEmailSender:
    def send(self, destination: str, text: str) -> None:
        s = get_settings()
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from or s.smtp_user, destination, "Sawahku"
        msg.set_content(text)
        port = s.smtp_port or 25
        client = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
        with client(s.smtp_host, port, timeout=15) as smtp:
            if port == 587:
                smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password or "")
            smtp.send_message(msg)


def whatsapp_sender() -> MessageSender:
    return StubSender() if get_settings().whatsapp_provider == "stub" else ConsoleSender("whatsapp")


_warned_no_smtp = False


def email_sender() -> MessageSender:
    global _warned_no_smtp
    s = get_settings()
    if s.smtp_host:
        return SmtpEmailSender()
    if s.env == "prod" and not _warned_no_smtp:
        _warned_no_smtp = True
        log.warning("SMTP_HOST belum diatur di produksi: email tidak terkirim")
    return ConsoleSender("email")
