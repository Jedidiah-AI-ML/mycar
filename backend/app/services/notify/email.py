"""Email through SMTP (Phase 6, decision Q1: Gmail with an app password; ADR-017).

Behind one small function, so another provider is a settings change. Emails go only to the
account's own address and name the car by its nickname (or make and model), never its VIN.
`send_raw` is the one function that touches the network: tests replace it.
"""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings


def configured() -> bool:
    s = get_settings()
    return bool(s.smtp_password.get_secret_value() and s.smtp_user and s.email_from)


def send_raw(to: str, subject: str, text: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.email_from, to, subject
    msg.set_content(text)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.notify_timeout_s) as smtp:
        if s.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
        smtp.send_message(msg)


async def send(to: str, subject: str, text: str) -> None:
    await asyncio.to_thread(send_raw, to, subject, text)
