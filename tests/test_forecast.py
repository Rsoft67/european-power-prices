import numpy as np
import pandas as pd
from conftest import database

from power_prices import forecast


def test_features_never_use_the_day_to_predict(raw):
    """Change every price of day D and later: the features of day D must stay identical."""
    day = pd.Timestamp("2026-04-01")
    before = forecast.features(forecast.grid(database(raw)), "CH").drop(columns="y").loc[day]
    local_day = raw.ts.dt.tz_convert("Europe/Zurich").dt.tz_localize(None).dt.normalize()
    changed = raw.copy()
    changed.loc[local_day >= day, "price"] = 1234.0
    after = forecast.features(forecast.grid(database(changed)), "CH").drop(columns="y").loc[day]
    pd.testing.assert_frame_equal(before, after)


def test_each_month_is_predicted_from_the_past(raw, monkeypatch):
    df = forecast.features(forecast.grid(database(raw)), "CH")
    sizes = []

    class Model:
        def predict(self, X):
            return np.zeros(len(X))

    def train(params, data, rounds):
        sizes.append(data.data.index.get_level_values("day").max())
        return Model()

    monkeypatch.setattr(forecast.lgb, "train", train)
    forecast.walk_forward(df, "2026-03-15", "2026-04-15", {"n_estimators": 1})
    assert sizes == [pd.Timestamp("2026-03-14"), pd.Timestamp("2026-03-31")]


def test_naive_uses_last_week_around_weekends():
    df = pd.DataFrame({"d1": [1.0, 1.0], "d7": [7.0, 7.0], "weekday": [0, 2]})
    assert list(forecast.naive(df)) == [7.0, 1.0]


def test_relative_form_ignores_the_general_level(raw):
    up = raw.assign(price=raw.price + 300)
    a, b = (forecast.relative(forecast.features(forecast.grid(database(r)), "CH")) for r in (raw, up))
    pd.testing.assert_frame_equal(a, b, check_exact=False, atol=1e-6)


def test_bootstrap_interval_contains_the_true_gain():
    idx = pd.MultiIndex.from_product([pd.date_range("2026-01-01", periods=200), range(24)], names=["day", "hour"])
    ref = pd.Series(np.random.default_rng(1).uniform(5, 15, len(idx)), index=idx)
    lo, hi = forecast.bootstrap_gain(ref, ref * 0.8)
    assert lo <= 20.0 <= hi
