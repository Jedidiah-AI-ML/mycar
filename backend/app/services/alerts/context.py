"""What the LLM may use to explain a health or maintenance alert: its whole world (Phase 6).

The same rules as the fault-code context (app/services/dtc/context.py, ADR-013):
- **No personal data can get in:** there is no field for a VIN, owner, email, location or
  device, and unknown fields are rejected (decision Q3 of Phase 4, extended to alerts).
- **Stable facts only, in words, not values** ("lower than this car's usual", "overdue"),
  so the cache key changes only when the situation does, not after every trip or day.
- Canonical JSON -> SHA-256 `input_hash`: the same facts never cost a second call.
"""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.services.dtc.context import Note, OtherCode, UsageFacts, VehicleFacts


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HealthFacts(_Strict):
    indicator: str  # plain name, e.g. "Charging voltage at idle"
    system: str
    change: Literal["higher than this car's usual", "lower than this car's usual"]
    how: Literal["a sudden change", "a slow drift"]


class MaintenanceFacts(_Strict):
    item: str  # plain name, e.g. "Engine oil and filter"
    status: Literal["overdue", "due now", "due soon"]
    interval: str  # e.g. "every 5,000 km or 3 months"


class AlertContext(_Strict):
    rule: Literal["health_anomaly", "maintenance"]
    severity: Literal["info", "watch", "service_soon", "stop_safely"]  # from the rules
    health: HealthFacts | None = None
    maintenance: MaintenanceFacts | None = None
    vehicle: VehicleFacts
    active_codes: tuple[OtherCode, ...] = ()  # the only codes an answer may mention
    usage: UsageFacts | None = None
    notes: tuple[Note, ...] = ()

    @property
    def allowed_codes(self) -> set[str]:
        return {c.code for c in self.active_codes}

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def input_hash(self, prompt_version: str) -> str:
        return hashlib.sha256(f"{prompt_version}\n{self.canonical_json()}".encode()).hexdigest()
