import itertools

import numpy as np
import pandas as pd

from power_prices.battery import reference_day, schedule


def best_by_hand(prices, hours, efficiency):
    """Every possible plan, one by one. Slow but impossible to get wrong."""
    best = 0.0
    for plan in itertools.product((-1, 0, 1), repeat=len(prices)):
        soc = np.cumsum([-a for a in plan])
        if soc.min() >= 0 and soc.max() <= hours and soc[-1] == 0 and plan.count(-1) <= hours:
            best = max(best, sum(p * (efficiency if a == 1 else a) for a, p in zip(plan, prices, strict=True)))
    return best


def test_same_income_as_trying_every_plan():
    prices = np.random.default_rng(1).normal(60, 60, (12, 8)).round(1)
    for hours in (1, 2, 4):
        income = (schedule(prices, hours, 0.88) * prices).sum(axis=1)
        expected = [best_by_hand(p, hours, 0.88) for p in prices]
        np.testing.assert_allclose(income, expected, atol=1e-9)


def test_battery_stays_within_its_limits():
    prices = np.random.default_rng(2).normal(80, 50, (300, 24))
    for hours in (1, 2, 4):
        plan = schedule(prices, hours)
        soc = np.cumsum(-np.sign(plan), axis=1)
        assert soc.min() >= 0 and soc.max() <= hours and (soc[:, -1] == 0).all()
        assert ((plan == -1).sum(axis=1) <= hours).all()


def test_flat_prices_give_no_trade():
    assert (schedule(np.full((3, 24), 50.0), 2) == 0).all()


def test_plan_uses_only_earlier_days():
    day = pd.date_range("2026-01-01", periods=60)
    ref = reference_day(day)
    assert (ref < day).all()
    assert ref[day == "2026-01-05"][0] == pd.Timestamp("2025-12-29")  # Monday: week before
    assert ref[day == "2026-01-06"][0] == pd.Timestamp("2026-01-05")  # Tuesday: day before
