"""Data quality checks. Each check returns the offending rows, so a failure can be read directly."""

from dataclasses import dataclass

import duckdb
import pandas as pd

from .config import PRICE_MAX, PRICE_MIN, TZ, ZONES


@dataclass
class Check:
    name: str
    blocking: bool
    rows: pd.DataFrame

    @property
    def ok(self) -> bool:
        return self.rows.empty


def hours_in_day(day) -> int:
    """23, 24 or 25: the two clock-change days are not 24 hours long."""
    start = pd.Timestamp(day).tz_localize(TZ)
    end = (pd.Timestamp(day) + pd.Timedelta(days=1)).tz_localize(TZ)
    return round((end - start) / pd.Timedelta(hours=1))


def missing_hours(con) -> pd.DataFrame:
    """Hours absent from the table although the source did not declare them empty.

    Hours the source publishes with an empty price are reported by another check: nobody can fix
    them here, and blocking the run every day for them would only teach people to ignore the alert.
    """
    # The first and last days can be cut by the query window, so they are not judged.
    df = con.execute(
        """with h as (select zone, delivery_day, hour_utc from fct_hourly
                      union
                      select zone, cast(timezone('Europe/Zurich', ts) as date), date_trunc('hour', ts)
                      from raw_prices where price is null),
                d as (select zone, delivery_day, count(*) as n from h group by zone, delivery_day)
           select * from d
           qualify delivery_day > min(delivery_day) over (partition by zone)
               and delivery_day < max(delivery_day) over (partition by zone)"""
    ).df()
    found = {(z, pd.Timestamp(d)): n for z, d, n in df.itertuples(index=False)}
    out = []
    for zone in df["zone"].unique():
        days = pd.to_datetime(df.loc[df.zone == zone, "delivery_day"])
        for day in pd.date_range(days.min(), days.max()):
            n, expected = found.get((zone, day), 0), hours_in_day(day)
            if n != expected:
                out.append((zone, day.date(), n, expected))
    return pd.DataFrame(out, columns=["zone", "delivery_day", "n_hours", "expected"])


def run(con: duckdb.DuckDBPyConnection) -> list[Check]:
    q = lambda sql: con.execute(sql).df()  # noqa: E731
    present = set(q("select distinct zone from fct_hourly")["zone"])
    return [
        Check("every zone is present", True, pd.DataFrame({"zone": sorted(set(ZONES) - present)})),
        Check("prices within auction limits", True, q(
            f"select * from stg_prices where price < {PRICE_MIN} or price > {PRICE_MAX}")),
        Check("one or four periods per hour", True, q(
            "select zone, hour_utc, n_periods from fct_hourly where n_periods not in (1, 4)")),
        Check("no missing hour", True, missing_hours(con)),
        Check("no empty price in the source", False, q(
            """select zone, cast(timezone('Europe/Zurich', ts) as date) as delivery_day, count(*) as n_empty
               from raw_prices where price is null group by all order by all""")),
        Check("no hourly value after the switch to 15-minute prices", False, q(
            """with s as (select zone, min(hour_utc) as switch from fct_hourly where n_periods = 4 group by zone)
               select zone, hour_utc, n_periods from fct_hourly join s using (zone)
               where hour_utc > switch and n_periods = 1""")),
        Check("no flat line of 12 hours or more", False, q(
            """with g as (
                 select zone, hour_utc, price,
                        row_number() over (partition by zone order by hour_utc)
                      - row_number() over (partition by zone, price order by hour_utc) as grp
                 from fct_hourly)
               select zone, min(hour_utc) as start, price, count(*) as n_hours
               from g group by zone, price, grp having count(*) >= 12""")),
    ]
