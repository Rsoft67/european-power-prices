"""Next-day hourly price forecast for one zone, compared with simple reference methods.

Timing. Prices for day D are fixed by an auction around noon on D-1. The forecast is made in the
morning of D-1, so it may use every price up to the end of D-1 and nothing from day D.
"""

import json

import holidays
import lightgbm as lgb
import numpy as np
import pandas as pd

from .config import REPORTS

SEED = 0
PARAMS = {"objective": "l1", "verbosity": -1, "seed": SEED, "deterministic": True, "force_row_wise": True,
          "num_threads": 4}
GRID = [
    {"num_leaves": leaves, "learning_rate": 0.05, "n_estimators": trees, "min_data_in_leaf": 40}
    for leaves in (15, 31, 63)
    for trees in (200, 500)
]


def grid(con) -> dict[str, pd.DataFrame]:
    """One table per zone: delivery days in rows, hours 0 to 23 in columns.

    In October the clock-change hour appears twice and is averaged. In March it does not exist
    and takes the value of the hour before.
    """
    df = con.execute("select zone, delivery_day, delivery_hour, price from fct_hourly").df()
    df["delivery_day"] = pd.to_datetime(df["delivery_day"])
    out = {}
    for zone, g in df.groupby("zone"):
        t = g.pivot_table(index="delivery_day", columns="delivery_hour", values="price", aggfunc="mean")
        t = t[g.groupby("delivery_day").size() >= 23]
        out[zone] = t.asfreq("D").ffill(axis=1, limit=1)
    return out


def features(tables: dict[str, pd.DataFrame], zone: str) -> pd.DataFrame:
    """One row per delivery day and hour. Every column comes from day D-1 or earlier."""
    y = tables[zone]
    prev = y.shift(1)
    cols = {"d1": prev, "d2": y.shift(2), "d7": y.shift(7), "week_mean": prev.rolling(7).mean()}
    for other, t in tables.items():
        if other != zone:
            cols[f"d1_{other}"] = t.reindex(y.index).shift(1)
    X = pd.concat({k: v.stack(future_stack=True) for k, v in cols.items()}, axis=1)
    X.index.names = ["day", "hour"]
    day = X.index.get_level_values("day")
    for name, s in {"d1_mean": prev.mean(axis=1), "d1_min": prev.min(axis=1), "d1_max": prev.max(axis=1),
                    "d1_last": prev[23]}.items():
        X[name] = s.reindex(day).to_numpy()
    closed = holidays.country_holidays("CH", subdiv="ZH", years=range(day.year.min(), day.year.max() + 1))
    X["hour"] = X.index.get_level_values("hour")
    X["weekday"] = day.day_of_week
    X["month"] = day.month
    X["holiday"] = [int(d.date() in closed) for d in day]
    X["y"] = y.stack(future_stack=True).reindex(X.index)
    # LightGBM accepts a missing neighbour price, so a gap in France does not remove a Swiss day.
    return X.dropna(subset=[c for c in X if not c.startswith("d1_") or c in ("d1_mean", "d1_last")])


def naive(df: pd.DataFrame) -> pd.Series:
    """Usual reference: same hour yesterday, or last week for Saturday, Sunday and Monday."""
    return df["d7"].where(df["weekday"].isin([0, 5, 6]), df["d1"])


def relative(df: pd.DataFrame) -> pd.DataFrame:
    """Express every price as a distance to the average of the last 7 days (same hour).

    A tree model cannot predict above the highest level it has seen. With distances instead of
    levels, a general rise in prices no longer leaves the known range.
    """
    level = df["week_mean"]
    calendar = ["hour", "weekday", "month", "holiday"]
    prices = [c for c in df if c not in calendar]
    out = df[prices].sub(level, axis=0).join(df[calendar])
    return out.drop(columns="week_mean")


def walk_forward(df: pd.DataFrame, start: str, end: str, params: dict) -> pd.Series:
    """Predict month by month. Each month is predicted by a model trained on earlier days only."""
    day = df.index.get_level_values("day")
    X = df.drop(columns="y")
    parts = []
    for month in pd.period_range(start, end, freq="M"):
        lo = max(month.start_time.normalize(), pd.Timestamp(start))
        hi = min(month.end_time.normalize(), pd.Timestamp(end))
        test = (day >= lo) & (day <= hi)
        train = day < lo
        if not test.any():
            continue
        settings = {k: v for k, v in params.items() if k != "n_estimators"}
        model = lgb.train({**PARAMS, **settings}, lgb.Dataset(X[train], df["y"][train]), params["n_estimators"])
        parts.append(pd.Series(model.predict(X[test]), index=X.index[test]))
    return pd.concat(parts)


def bootstrap_gain(err_ref: pd.Series, err_model: pd.Series, n: int = 5000) -> list[float]:
    """95% interval of the MAE reduction in %, drawing whole weeks because errors are correlated."""
    week = err_ref.index.get_level_values("day").to_period("W")
    g = pd.DataFrame({"ref": err_ref, "model": err_model}).groupby(week).sum().to_numpy()
    draws = np.random.default_rng(SEED).integers(0, len(g), (n, len(g)))
    s = g[draws].sum(axis=1)
    return [round(float(v), 1) for v in np.percentile(100 * (1 - s[:, 1] / s[:, 0]), [2.5, 97.5])]


def evaluate(con, zone: str = "CH", valid_year: int = 2025, test_year: int = 2026) -> dict:
    """Choose the settings on the validation year, then measure once on the test year."""
    df = features(grid(con), zone)
    last = df.index.get_level_values("day").max()
    scores = []
    for params in GRID:
        p = walk_forward(df, f"{valid_year}-01-01", f"{valid_year}-12-31", params)
        scores.append(float((df["y"].loc[p.index] - p).abs().mean()))
    best = GRID[int(np.argmin(scores))]

    pred = walk_forward(df, f"{test_year}-01-01", str(last.date()), best)
    rel = relative(df)
    pred_rel = walk_forward(rel, f"{test_year}-01-01", str(last.date()), best) + df["week_mean"].loc[pred.index]
    part = df.loc[pred.index]
    y = part["y"]
    preds = {"yesterday": part["d1"], "last_week": part["d7"], "naive": naive(part), "lightgbm": pred,
             "lightgbm_relative": pred_rel}
    err = {k: (y - v).abs() for k, v in preds.items()}
    metrics = {
        k: {"mae": round(float(e.mean()), 2), "rmse": round(float(np.sqrt((e**2).mean())), 2)}
        for k, e in err.items()
    }
    month = y.index.get_level_values("day").to_period("M").astype(str)
    monthly = pd.DataFrame({k: e.groupby(month).mean() for k, e in err.items()}).round(2)
    best_ref = min(("yesterday", "last_week", "naive"), key=lambda k: metrics[k]["mae"])
    valid = df["y"].loc[f"{valid_year}-01-01":f"{valid_year}-12-31"]
    rel_valid = walk_forward(rel, f"{valid_year}-01-01", f"{valid_year}-12-31", best) + df["week_mean"].loc[valid.index]
    result = {
        "zone": zone,
        "validation": {"year": valid_year, "mae_by_setting": [round(s, 2) for s in scores], "chosen": best,
                       "mae_relative": round(float((valid - rel_valid).abs().mean()), 2)},
        "test": {"first_day": str(y.index[0][0].date()), "last_day": str(last.date()), "hours": len(y),
                 "mean_price": round(float(y.mean()), 2)},
        "metrics": metrics,
        "best_reference": best_ref,
        "gain_vs_best_reference_pct": round(100 * (1 - metrics["lightgbm"]["mae"] / metrics[best_ref]["mae"]), 1),
        "gain_95ci_pct": bootstrap_gain(err[best_ref], err["lightgbm"]),
        "relative_gain_vs_best_reference_pct": round(
            100 * (1 - metrics["lightgbm_relative"]["mae"] / metrics[best_ref]["mae"]), 1),
        "relative_gain_vs_best_reference_95ci_pct": bootstrap_gain(err[best_ref], err["lightgbm_relative"]),
        "relative_gain_vs_lightgbm_pct": round(
            100 * (1 - metrics["lightgbm_relative"]["mae"] / metrics["lightgbm"]["mae"]), 1),
        "relative_gain_95ci_pct": bootstrap_gain(err["lightgbm"], err["lightgbm_relative"]),
        "mae_by_month": monthly.to_dict(orient="index"),
        "worst_days": {str(d.date()): round(float(v), 1) for d, v in
                       err["lightgbm"].groupby(level="day").mean().nlargest(5).items()},
    }
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / f"forecast_{zone}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    out = part[["y"]].assign(naive=preds["naive"], lightgbm=pred, lightgbm_relative=pred_rel).reset_index()
    con.register("f_df", out.assign(zone=zone))
    con.execute("create or replace table fct_forecast as select * from f_df")
    con.unregister("f_df")
    return result
