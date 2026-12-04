"""Phase 5 step 3 gate: Mode 06 scaling, margins, names, and scaling on write.

- worked examples for each UASID we use; signed values
- the margin math (upper only, lower only, both, failing, no limit)
- an unknown UASID is kept raw and flagged (NULL scaled columns), never guessed
- non-CAN vehicles keep raw values only (PRD 5)
- the simulator's real Mode 06 output (tests/data/sim_mode06.json) parses end to end, and
  a misfiring cylinder shows as a negative margin on the right cylinder
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import Mode06Result
from app.services.health import mode06 as m6
from tests.test_ingest import at, batch, make_rig, post  # noqa: F401 - fixture

SIM = json.loads((Path(__file__).parent / "data" / "sim_mode06.json").read_text())


# ---------------------------------------------------------------- scaling


@pytest.mark.parametrize(
    ("uasid", "raw", "value", "unit"),
    [
        (0x01, 20, 20.0, ""),
        (0x0B, 1500, 1.5, "V"),
        (0x0A, 8200, 8200 * 0.000122, "V"),
        (0x10, 821, 0.821, "s"),
        (0x16, 650, 25.0, "degC"),  # 0.1 per bit, -40 offset
        (0x24, 541, 541.0, "count"),
    ],
)
def test_worked_examples(uasid, raw, value, unit):
    s = m6.scale(uasid, raw, 0, 65535)
    assert s.value == pytest.approx(value) and s.unit == unit


def test_signed_uasids_read_twos_complement(monkeypatch):
    cfg = m6.config() | {"uasids": m6.config()["uasids"] | {0x96: {"unit": "", "scale": 0.1}}}
    monkeypatch.setattr(m6, "config", lambda: cfg)
    s = m6.scale(0x96, 65535 - 49, 65536 - 100, 100)  # -50 raw, limits -100..100 raw
    assert s.value == pytest.approx(-5.0)
    assert (s.min, s.max) == (pytest.approx(-10.0), pytest.approx(10.0))
    assert s.margin == pytest.approx(0.5)  # -5 is halfway from the centre to -10


def test_unknown_uasid_is_not_guessed():
    assert m6.scale(0x7E, 100, 0, 200) is None


# ---------------------------------------------------------------- margins


def test_margin_math():
    assert m6.margin(0, None, 470) == pytest.approx(1.0)  # no misfires: fully healthy
    assert m6.margin(235, None, 470) == pytest.approx(0.5)
    assert m6.margin(541, None, 470) < 0  # over the limit: failing
    assert m6.margin(821, 500, None) == pytest.approx(0.642)  # lower limit only
    assert m6.margin(50, 0, 100) == pytest.approx(1.0)  # both: centred
    assert m6.margin(90, 0, 100) == pytest.approx(0.2)
    assert m6.margin(5, None, None) is None


def test_a_limit_at_the_type_extreme_means_no_limit():
    s = m6.scale(0x10, 821, 500, 65535)  # the simulator's O2 test: lower limit only
    assert s.margin == pytest.approx((821 - 500) / 500)
    s = m6.scale(0x24, 10, 0, 470)  # misfire: 0 is the type's minimum, so upper only
    assert s.margin == pytest.approx((470 - 10) / 470)


# ---------------------------------------------------------------- names and indicators


def test_names():
    assert m6.names(0xA2, 0x0B) == ("Misfire, cylinder 2",
                                    "Misfire count, EWMA of the last 10 driving cycles",
                                    "m06_misfire")  # fmt: skip
    mon, test, ind = m6.names(0x21, 0x80)
    assert mon == "Catalyst, bank 1" and test == "Manufacturer test 0x80" and ind == "m06_cat_b1"
    assert m6.names(0x77, 0x01)[0] == "Unknown monitor 0x77"


def test_the_simulator_s_mode06_parses_and_flags_the_misfiring_cylinder():
    rows = lambda ev: [(r["mid"], r["tid"], r["uasid"], r["value"], r["min"], r["max"])  # noqa: E731
                       for r in ev["results"]]  # fmt: skip
    healthy = m6.indicator_values(rows(SIM["healthy"]))
    sick = m6.indicator_values(rows(SIM["misfiring"]))
    assert set(healthy) == {"m06_o2_b1s1", "m06_cat_b1", "m06_misfire"}
    assert healthy["m06_misfire"] == pytest.approx(1.0)
    assert sick["m06_misfire"] < 0  # 541 counts against a limit of 470
    bad = [
        r for r in SIM["misfiring"]["results"] if 0xA1 <= r["mid"] <= 0xAC and r["value"] > r["max"]
    ]
    assert [m6.names(r["mid"], r["tid"])[0] for r in bad] == ["Misfire, cylinder 2"]


def test_can_detection():
    assert m6.is_can("ISO 15765-4 CAN 11/500")
    assert not m6.is_can("ISO 9141-2") and not m6.is_can(None)


# ---------------------------------------------------------------- scaled on write


def with_mode06(results, protocol="ISO 15765-4 CAN 11/500"):
    def make(rig):
        b = batch(rig, events=True)
        for ev in b["ev"]:
            if ev["type"] == "pids_supported":
                ev["protocol"] = protocol
            if ev["type"] == "mode06":
                ev["results"] = results
        return b

    return make


async def stored(session):
    return (await session.scalars(select(Mode06Result).order_by(Mode06Result.mid))).all()


async def test_can_results_are_scaled_on_write(client, session, at):  # noqa: F811
    rig = await make_rig(client, session)
    doc = with_mode06(SIM["misfiring"]["results"])(rig)
    assert (await post(client, rig, doc)).status_code == 200
    rows = await stored(session)
    assert len(rows) == len(SIM["misfiring"]["results"])
    cyl2 = next(r for r in rows if r.mid == 0xA2)
    assert (cyl2.value, cyl2.value_scaled, cyl2.unit) == (541, 541.0, "count")
    assert cyl2.margin < 0
    o2 = next(r for r in rows if r.mid == 0x01)
    assert o2.value_scaled == pytest.approx(1.957) and o2.unit == "s" and o2.max_scaled == 65.535


async def test_unknown_uasid_is_stored_raw_and_flagged(client, session, at):  # noqa: F811
    rig = await make_rig(client, session)
    doc = with_mode06([{"mid": 1, "tid": 0x81, "uasid": 0x7E, "value": 9, "min": 0, "max": 20}])(
        rig
    )
    assert (await post(client, rig, doc)).status_code == 200
    [r] = await stored(session)
    assert r.value == 9 and r.value_scaled is None and r.margin is None and r.unit is None


async def test_non_can_vehicles_keep_raw_values_only(client, session, at):  # noqa: F811
    rig = await make_rig(client, session)
    doc = with_mode06(SIM["healthy"]["results"], protocol="ISO 9141-2")(rig)
    assert (await post(client, rig, doc)).status_code == 200
    rows = await stored(session)
    assert rows and all(r.value_scaled is None and r.margin is None for r in rows)
