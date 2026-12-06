"""Notifications (Phase 6): web push, email and the policy deciding who gets what.

Step 2 queues an `alert.notify` job for every alert change worth telling; step 4 fills
`dispatch()` with the policy and the channels (ADR-017). Until then it only logs.
"""

import logging

log = logging.getLogger("app.notify")


async def dispatch(session, alert, kind: str) -> int:
    """Tell the people who should hear about this alert change. Returns how many messages
    went out."""
    log.info("alert change to notify", extra={"alert_id": alert.id, "kind": kind,
                                               "severity": alert.severity})  # fmt: skip
    return 0
