"""Scoring helpers (Phase 5 step 2): the two bugs found on the first evaluation runs."""

import numpy as np
import pandas as pd

from ml.health.evaluate import RANK, raises, score_fault


def table(per: dict[str, list[int]]):
    n = len(next(iter(per.values())))
    per_df = pd.DataFrame(per, index=np.arange(1, n + 1))
    out = pd.DataFrame({"level": per_df.max(axis=1), "by": per_df.idxmax(axis=1),
                        "day": np.arange(n, dtype=float), "km": np.arange(n) * 10.0},
                       index=per_df.index)  # fmt: skip
    out.attrs["levels"] = per_df
    return out


def test_a_fault_with_no_code_can_still_be_detected():
    lv = table({"batt_rest_v": [0, 0, 0, 0, 1, 1]})
    truth = {"start_trip": 3, "start_day": 2.0, "confirmed_trip": float("nan"), "pending_km": float("nan")}
    r = score_fault(lv, truth, RANK["watch"])
    assert r["detected"] and r["detect_trip"] == 5  # NaN deadline used to block this


def test_an_open_false_alarm_elsewhere_does_not_hide_a_real_fault():
    lv = table({"idle_rpm_std": [1, 1, 1, 1, 1, 1],  # open since trip 1 (before the fault)
                "batt_rest_v": [0, 0, 0, 0, 1, 1]})  # fmt: skip
    truth = {"start_trip": 3, "start_day": 2.0, "confirmed_trip": None}
    assert score_fault(lv, truth, RANK["watch"], only=["batt_rest_v"])["detect_trip"] == 5
    assert len(raises(lv, RANK["watch"])) == 2  # one alert per indicator


def test_only_relevant_indicators_count_when_asked():
    lv = table({"idle_rpm_std": [0, 0, 0, 1, 1, 1], "batt_rest_v": [0] * 6})
    truth = {"start_trip": 2, "start_day": 1.0, "confirmed_trip": None}
    assert score_fault(lv, truth, RANK["watch"])["detected"]
    assert not score_fault(lv, truth, RANK["watch"], only=["batt_rest_v"])["detected"]
