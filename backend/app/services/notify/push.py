"""Web push over VAPID (Phase 6, ADR-017).

The payload carries **no personal data** (no car name, no VIN): a title, a short line, the
alert's id and tier, and a link. The app fetches the details after login. pywebpush is
blocking, so each send runs in a thread.

`send_raw` is the one function that touches the network: tests replace it.
"""

import asyncio
import json

from app.core.config import get_settings


def configured() -> bool:
    s = get_settings()
    return bool(s.vapid_private_key.get_secret_value() and s.vapid_public_key and s.vapid_subject)


def send_raw(subscription: dict, data: str) -> int:
    """POST one push; returns the push service's HTTP status."""
    from pywebpush import WebPushException, webpush

    s = get_settings()
    try:
        r = webpush(subscription_info=subscription, data=data,
                    vapid_private_key=s.vapid_private_key.get_secret_value(),
                    vapid_claims={"sub": s.vapid_subject}, timeout=s.notify_timeout_s)  # fmt: skip
        return r.status_code
    except WebPushException as e:
        return e.response.status_code if e.response is not None else 0


async def send(endpoint: str, p256dh: str, auth: str, payload: dict) -> int:
    sub = {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}
    return await asyncio.to_thread(send_raw, sub, json.dumps(payload, separators=(",", ":")))
