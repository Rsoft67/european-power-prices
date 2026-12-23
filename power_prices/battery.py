"""What a battery would have earned on the day-ahead market, zone by zone.

A battery of 1 MW buys and sells on the day-ahead auction only, one full cycle per day at most, and is empty at the
end of each day. Two plans are compared on the same days:

- "perfect": the plan knows the prices of the day. This is the upper limit, nobody can earn more with these rules.
- "past": the plan is made with the prices of the day before (the week before for Saturday, Sunday and Monday),
  the same reference as in the forecast. It uses no information from day D.
"""

import json

import numpy as np
import pandas as pd

from .config import REPORTS
from .forecast import grid

HOURS = (1, 2, 4)  # storage duration at full power
EFFICIENCY = 0.88  # energy sold / energy bought, assumption


def schedule(prices: np.ndarray, hours: int, efficiency: float = EFFICIENCY) -> np.ndarray:
    """Best plan for each day (rows) by dynamic programming. -1 = buy 1 MWh, +efficiency = sell, 0 = wait."""
    days, n = prices.shape
    # value[soc][used]: best income from hour h to the end of the day, with soc hours stored and used hours bought
    value = np.full((hours + 1, hours + 1, days), -np.inf)
    value[0, :, :] = 0.0
    action = np.zeros((n, hours + 1, hours + 1, days), dtype=np.int8)
    for h in range(n - 1, -1, -1):
        p, new = prices[:, h], value.copy()
        for soc in range(hours + 1):
            for used in range(soc, hours + 1):
                if soc < hours and used < hours:
                    v = value[soc + 1, used + 1] - p
                    better = v > new[soc, used]
                    new[soc, used][better], action[h, soc, used][better] = v[better], -1
                if soc > 0:
                    v = value[soc - 1, used] + efficiency * p
                    better = v > new[soc, used]
                    new[soc, used][better], action[h, soc, used][better] = v[better], 1
        value = new
    plan = np.zeros((days, n))
    soc, used, d = np.zeros(days, int), np.zeros(days, int), np.arange(days)
    for h in range(n):
        a = action[h, soc, used, d]
        plan[:, h] = np.where(a == 1, efficiency, a)
        soc, used = soc - a, used + (a == -1)
    return plan


def reference_day(day: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Day before, or week before for Saturday, Sunday and Monday."""
    weekend = day.dayofweek.isin([5, 6, 0])
    return day - pd.to_timedelta(np.where(weekend, 7, 1), unit="D")


def evaluate(con) -> pd.DataFrame:
    rows = []
    for zone, t in grid(con).items():
        t = t.astype(float)
        past = t.reindex(reference_day(t.index)).to_numpy()
        real = t.to_numpy()
        keep = ~(np.isnan(real).any(axis=1) | np.isnan(past).any(axis=1))
        real, past, year = real[keep], past[keep], t.index.year[keep]
        for hours in HOURS:
            perfect = (schedule(real, hours) * real).sum(axis=1)
            planned = (schedule(past, hours) * real).sum(axis=1)
            for y in np.unique(year):
                m = year == y
                rows.append({"zone": zone, "hours": hours, "year": int(y), "days": int(m.sum()),
                             "perfect_eur_kw_year": perfect[m].mean() * 365 / 1000,
                             "past_eur_kw_year": planned[m].mean() * 365 / 1000,
                             "days_with_loss_pct": 100 * (planned[m] < 0).mean()})
    r = pd.DataFrame(rows)
    r["captured_pct"] = 100 * r.past_eur_kw_year / r.perfect_eur_kw_year
    r = r.round(1)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "battery.json").write_text(
        json.dumps({"efficiency": EFFICIENCY, "results": r.to_dict("records")}, indent=1), encoding="utf-8")
    return r
