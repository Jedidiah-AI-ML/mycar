"""The ordered stages a finished trip goes through.

- Phase 2: `trip.assemble`
- Phase 3: `trip.summarise`
- Phase 5: `health.score` (before `dtc.interpret`, whose context carries the health states)
- Phase 4: `dtc.interpret`
- Phase 6: `alerts.evaluate`, last: it reads what the stages before it wrote.

Each stage enqueues the next when it's done, so nothing has to be stubbed in the meantime.
"""

STAGES: tuple[str, ...] = (
    "trip.assemble",
    "trip.summarise",
    "health.score",
    "dtc.interpret",
    "alerts.evaluate",
)


def next_stage(name: str) -> str | None:
    i = STAGES.index(name)
    return STAGES[i + 1] if i + 1 < len(STAGES) else None
