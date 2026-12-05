"""The device adapter interface (ADR-002) and the canonical batch every adapter produces.

Everything after the gateway (store, trips, indicators, alerts) sees only
`NormalisedBatch` / `NormalisedCritical`: canonical signal ids, corrected UTC times in
epoch ms, typed records. It never imports adapter code.
"""

from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Device, DeviceCommand


class PayloadError(ValueError):
    """The body isn't a valid payload for this device type (-> 422)."""


@dataclass
class NormalisedBatch:
    device_id: str
    boot: int
    trip: int
    seq: int
    final: bool
    received_ms: int
    clock_offset_ms: int  # added to every device time (0 if within the threshold)
    firmware: str | None = None
    rssi: int | None = None
    iccid: str | None = None
    readings: list[tuple[int, int, float]] = field(default_factory=list)  # ts, signal_id, value
    positions: list[tuple[int, float, float, float | None]] = field(default_factory=list)
    dtc_lists: list[tuple[int, str, list[str]]] = field(default_factory=list)  # ts, mode, codes
    freeze_frames: list[tuple[int, str, dict]] = field(default_factory=list)  # ts, code, values
    mode06: list[tuple[int, int, int, int, int, int, int]] = field(default_factory=list)
    vin: str | None = None
    protocol: str | None = None
    pids_mode01: str | None = None
    trip_start_ms: int | None = None
    trip_end_ms: int | None = None
    trip_events: list[dict] = field(default_factory=list)  # readiness, harsh, unknown
    cmd_results: list[tuple[int, str, str | None]] = field(default_factory=list)
    dropped_unknown_signals: int = 0
    dropped_out_of_range: int = 0
    # Made before a reboot and sent after it: `sent_at` came from another clock, so the
    # offset above is 0 for now; the store applies the offset learned for this boot.
    sent_from_another_boot: bool = False

    @property
    def key(self) -> tuple[str, int, int, int]:
        return (self.device_id, self.boot, self.trip, self.seq)

    def shift(self, ms: int) -> None:
        """Move every time in the batch by `ms` (a clock correction found later)."""
        if not ms:
            return
        self.clock_offset_ms += ms
        self.readings = [(t + ms, sid, v) for t, sid, v in self.readings]
        self.positions = [(t + ms, *rest) for t, *rest in self.positions]
        self.dtc_lists = [(t + ms, *rest) for t, *rest in self.dtc_lists]
        self.freeze_frames = [(t + ms, *rest) for t, *rest in self.freeze_frames]
        self.mode06 = [(t + ms, *rest) for t, *rest in self.mode06]
        if self.trip_start_ms is not None:
            self.trip_start_ms += ms
        if self.trip_end_ms is not None:
            self.trip_end_ms += ms
        self.trip_events = [{**e, "ts": e["ts"] + ms} if "ts" in e else e for e in self.trip_events]


@dataclass
class NormalisedCritical:
    device_id: str
    boot: int
    trip: int
    kind: str
    ts_ms: int  # corrected
    received_ms: int
    clock_offset_ms: int
    readings: list[tuple[int, int, float]]
    position: tuple[float, float] | None
    sent_from_another_boot: bool = False

    def shift(self, ms: int) -> None:
        if ms:
            self.clock_offset_ms += ms
            self.ts_ms += ms
            self.readings = [(t + ms, sid, v) for t, sid, v in self.readings]


class DeviceAdapter(Protocol):
    device_type: str

    async def authenticate(self, session: AsyncSession, authorization: str | None) -> Device | None:
        """The device for these credentials, or None (-> 401)."""

    def parse_batch(self, body: bytes, device_id: str, received_ms: int) -> NormalisedBatch:
        """Decoded body -> canonical rows. Raises PayloadError."""

    def parse_critical(self, body: bytes, device_id: str, received_ms: int) -> NormalisedCritical:
        """Decoded body -> canonical critical packet. Raises PayloadError."""

    def ack(self, *, dup: bool, server_time_ms: int, commands: list[DeviceCommand]) -> dict:
        """The response body the device expects."""

    def encode_command(self, command: DeviceCommand) -> dict:
        """One server -> device command in the device's format."""
