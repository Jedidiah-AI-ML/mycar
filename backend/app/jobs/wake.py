"""In-process wake-up for the embedded worker (ADR-008).

When the worker runs inside the API process, `enqueue()` calls `notify()` once the
enqueuing transaction commits, so a new job starts within milliseconds. No polling
and no LISTEN connection are needed, which lets a serverless database sleep.


Phase 6 runs two embedded loops (the main worker and the priority-0 fast lane), so a
new job wakes every installed loop; each claims only what it may run.
"""

import asyncio

_events: list[asyncio.Event] = []


def install(event: asyncio.Event | None) -> None:
    """Make `event` the only loop woken (None: none)."""
    _events[:] = [event] if event is not None else []


def add(event: asyncio.Event) -> None:
    """Also wake this loop (e.g. the fast lane)."""
    if event not in _events:
        _events.append(event)


def notify() -> None:
    for e in _events:
        e.set()
