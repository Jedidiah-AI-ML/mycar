"""The ordered stages a finished trip goes through.

Phase 2 added `trip.assemble`, Phase 3 `trip.summarise`, Phase 4 `dtc.interpret`, Phase 5
`health.score` (before `dtc.interpret`, whose context will carry the health states). Phase 6
appends its stages here (alerts). Each stage enqueues the next when it's done, so nothing
has to be stubbed in the meantime.
"""

STAGES: tuple[str, ...] = ("trip.assemble", "trip.summarise", "health.score", "dtc.interpret")


def next_stage(name: str) -> str | None:
    i = STAGES.index(name)
    return STAGES[i + 1] if i + 1 < len(STAGES) else None
