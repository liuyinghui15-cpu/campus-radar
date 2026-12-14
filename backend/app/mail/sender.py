"""Reminder e-mail delivery over SMTP with verified TLS.

The transport is injectable so offline tests never open a socket. Real delivery
is *not* verified yet: SMTP responses only tell us the server accepted the
message, which is why the caller keeps ``delivery_status=unknown``.
"""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from typing import Callable

from ..config import Settings

Transport = Callable[[str, str], None]


class MailSendError(RuntimeError):
    """Delivery failed before the server accepted the message."""


def _build_message(sender: str, recipient: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    return message


def smtp_send(settings: Settings, subject: str, body: str) -> None:
    """Send one reminder message using implicit TLS (SMTP over 465 by default)."""
    if not settings.email_ready():
        raise MailSendError("SMTP settings are incomplete")
    sender = settings.smtp_from or settings.smtp_user
    recipient = settings.smtp_to
    assert sender and recipient  # email_ready() guarantees both

    context = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
    message = _build_message(sender, recipient, subject, body)
    try:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port,
                              context=context, timeout=30) as client:
            client.login(settings.smtp_user, settings.smtp_password)
            client.send_message(message)
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        # Never include credentials or the full server reply in the stored error.
        raise MailSendError(f"SMTP delivery failed ({type(exc).__name__})") from None


def make_transport(settings: Settings) -> Transport:
    """Return the configured transport, or raise if e-mail is not set up."""
    if not settings.email_ready():
        raise MailSendError("SMTP settings are incomplete")

    def send(subject: str, body: str, _settings: Settings = settings) -> None:
        smtp_send(_settings, subject, body)

    return send
