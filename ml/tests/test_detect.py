"""The detector on series whose right answer is known (Phase 5 step 2)."""

import numpy as np

from ml.health.detect import Settings, Spec, run

SPEC = Spec("both", 0.5)
PRIOR = {"median": 1.0, "within_car": 1.0}
S = Settings()


def first(steps, level):
    return next((i for i, s in enumerate(steps) if s.level == level), None)


def noise(n, seed=1, sd=1.0, mean=1.0):
    return np.random.default_rng(seed).normal(mean, sd, n)


def test_a_healthy_car_stays_normal():
    for seed in range(5):
        x = noise(300, seed)
        steps = run(x, np.arange(300) / 2, SPEC, PRIOR, S)
        assert all(s.level == "normal" for s in steps), seed


def test_a_step_change_is_raised_after_hysteresis():
    x = np.r_[noise(60), noise(20, 2, mean=11.0)]  # +10 sd
    steps = run(x, np.arange(80), SPEC, PRIOR, S)
    i = first(steps, "service_soon")
    assert i is not None and 60 <= i <= 62  # needs 2 of 3 trips
    assert all(s.level == "normal" for s in steps[:60])


def test_a_slow_drift_is_caught_by_the_drift_detectors_first():
    n = 200
    x = noise(n) + np.r_[np.zeros(60), np.linspace(0, 4, n - 60)]  # creeps to +4 sd
    steps = run(x, np.arange(n), SPEC, PRIOR, S)
    i = first(steps, "watch")
    assert i is not None and i < n
    hit = steps[i]
    assert hit.z < S.z_watch  # the single-trip score alone wouldn't have raised it
    assert hit.cusum >= S.cusum_watch or hit.ewma >= S.ewma_watch


def test_burn_in_never_raises_service_soon():
    x = np.full(12, 50.0)  # wildly off the prior from the first trip
    steps = run(x, np.arange(12) / 10, SPEC, PRIOR, S)  # all within the 14 burn-in days
    assert {s.level for s in steps} <= {"normal", "watch"}
    assert all(s.source == "prior" for s in steps)  # 50 is never learnt as this car's normal


def test_burn_in_blends_the_car_s_own_values_with_the_prior():
    steps = run(np.full(12, 1.5), np.arange(12) / 10, SPEC, PRIOR, S)
    assert steps[0].source == "prior" and steps[1].source == "blended"
    assert abs(steps[1].center - (1.0 + 0.5 / 6)) < 1e-12  # 1 own value vs a prior worth 5


def test_without_a_prior_it_learns_first():
    x = noise(30)
    steps = run(x, np.arange(30), SPEC, None, S)
    assert all(s.source == "none" for s in steps[:10])
    assert steps[-1].source == "own"


def test_a_fault_is_not_learnt_as_normal():
    x = np.r_[noise(60), np.full(100, 9.0)]
    steps = run(x, np.arange(160), SPEC, PRIOR, S)
    assert steps[-1].level == "service_soon"  # still raised 100 trips later
    assert abs(steps[-1].center - 1.0) < 0.6  # the baseline didn't move to 9


def test_it_clears_after_sustained_recovery():
    x = np.r_[noise(60), np.full(10, 11.0), noise(20, 3)]
    steps = run(x, np.arange(90), SPEC, PRIOR, S)
    assert first(steps, "service_soon") is not None
    assert steps[-1].level == "normal"
    back = next(i for i in range(70, 90) if steps[i].level == "normal")
    assert back >= 70 + S.clear_m - 1  # not on the first good trip


def test_direction_matters():
    down = Spec("down", 0.5)
    x = np.r_[noise(60), noise(20, 2, mean=11.0)]  # goes up: fine for a "down is bad" indicator
    assert all(s.level == "normal" for s in run(x, np.arange(80), down, PRIOR, S))


def test_the_floor_stops_a_flat_baseline_from_alarming_on_tiny_changes():
    x = np.r_[np.full(40, 1.3), np.full(20, 1.4)]  # quantised trim: MAD = 0
    steps = run(x, np.arange(60), Spec("both", 0.8), PRIOR, S)
    assert all(s.level == "normal" for s in steps)
