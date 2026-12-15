"""Email through Resend's HTTPS API or SMTP (Phase 6; ADR-017).

Resend is used when RESEND_API_KEY is set (EMAIL_PROVIDER=auto), else SMTP (Gmail with an
app password). Behind one small function, so another provider is a settings change. Emails go
only to the account's own address and name the car by its nickname (or make and model), never
its VIN.
`send_raw` is the one function that touches the network: tests replace it.
"""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from app.core.config import get_settings

RESEND_URL = "https://api.resend.com/emails"


def provider() -> str:
    s = get_settings()
    if s.email_provider != "auto":
        return s.email_provider
    return "resend" if s.resend_api_key.get_secret_value() else "smtp"


def configured() -> bool:
    s = get_settings()
    if provider() == "resend":
        return bool(s.resend_api_key.get_secret_value() and s.email_from)
    return bool(s.smtp_password.get_secret_value() and s.smtp_user and s.email_from)


def send_raw(to: str, subject: str, text: str) -> None:
    if provider() == "resend":
        _send_resend(to, subject, text)
    else:
        _send_smtp(to, subject, text)


def _send_resend(to: str, subject: str, text: str) -> None:
    s = get_settings()
    key = s.resend_api_key.get_secret_value()
    body = {"from": s.email_from, "to": [to], "subject": subject, "text": text}
    headers = {"Authorization": f"Bearer {key}", "User-Agent": "autocare/1"}
    r = httpx.post(RESEND_URL, timeout=s.notify_timeout_s, headers=headers, json=body)
    if r.status_code >= 300:
        # Resend's error names the problem (e.g. an unverified domain); no secrets in it.
        raise RuntimeError(f"Resend {r.status_code}: {r.text[:200]}")


def _send_smtp(to: str, subject: str, text: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.email_from, to, subject
    msg.set_content(text)
    tls = ssl.create_default_context()
    if s.smtp_port == 465:  # implicit TLS: some networks block 587 but allow 465
        client = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.notify_timeout_s, context=tls)
    else:
        client = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.notify_timeout_s)
    with client as smtp:
        if s.smtp_port != 465 and s.smtp_starttls:
            smtp.starttls(context=tls)
        # Google shows app passwords as "abcd efgh ijkl mnop"; the spaces aren't part of it.
        smtp.login(s.smtp_user, s.smtp_password.get_secret_value().replace(" ", ""))
        smtp.send_message(msg)


async def send(to: str, subject: str, text: str) -> None:
    await asyncio.to_thread(send_raw, to, subject, text)
