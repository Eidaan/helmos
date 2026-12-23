"""Outgoing account email (password resets) through Resend's HTTP API, when it is configured."""

from __future__ import annotations

import logging

import httpx

from .config import get_settings

log = logging.getLogger("helmos.mail")
RESEND_URL = "https://api.resend.com/emails"


def configured() -> bool:
    return bool(get_settings().resend_api_key)


def send(to: str, subject: str, text: str, *, key: str | None = None) -> bool:
    """Send a short plain-text email. Returns whether Resend accepted it; never raises. With ``key``
    Resend sends the message once, however often it is asked within a day."""
    s = get_settings()
    if not s.resend_api_key:
        return False
    try:
        r = httpx.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {s.resend_api_key}"} | ({"Idempotency-Key": key} if key else {}),
            json={"from": s.mail_from, "to": [to], "subject": subject, "text": text},
            timeout=10.0,
        )
        r.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        log.warning("could not send email through Resend: %s", type(exc).__name__)
        return False
