import pandas as pd
import pytest
from conftest import database

from power_prices import extract, quality


def failed(con):
    return {c.name: c for c in quality.run(con) if not c.ok}


def test_clean_data_passes_every_check(raw):
    assert failed(database(raw)) == {}


def test_hours_in_clock_change_days():
    assert [quality.hours_in_day(d) for d in ("2026-03-29", "2026-10-25", "2026-06-01")] == [23, 25, 24]


def test_quarter_hours_are_averaged(raw):
    hour = pd.Timestamp("2026-03-10 10:00", tz="UTC")
    raw = raw[~((raw.zone == "CH") & (raw.ts == hour))]
    quarters = pd.DataFrame({"zone": "CH", "ts": pd.date_range(hour, periods=4, freq="15min"),
                             "price": pd.array([10.0, 20.0, 30.0, 40.0], dtype="Float64"), "source_file": "x"})
    con = database(pd.concat([raw, quarters]))
    row = con.execute("select price, n_periods from fct_hourly where zone = 'CH' and hour_utc = ?", [hour]).fetchone()
    assert row == (25.0, 4)


def test_duplicates_are_removed(raw):
    n = len(raw)
    con = database(pd.concat([raw, raw.head(50)]))
    assert con.execute("select count(*) from stg_prices").fetchone()[0] == n


def test_absent_hour_blocks(raw):
    hour = pd.Timestamp("2026-03-10 10:00", tz="UTC")
    bad = failed(database(raw[~((raw.zone == "FR") & (raw.ts == hour))]))
    assert bad["no missing hour"].blocking
    assert bad["no missing hour"].rows.iloc[0]["n_hours"] == 23


def test_empty_source_price_is_only_a_warning(raw):
    raw.loc[(raw.zone == "FR") & (raw.ts == pd.Timestamp("2026-03-10 10:00", tz="UTC")), "price"] = pd.NA
    bad = failed(database(raw))
    assert set(bad) == {"no empty price in the source"}
    assert not bad["no empty price in the source"].blocking


def test_impossible_price_and_missing_zone_block(raw):
    raw.loc[raw.index[5], "price"] = 9999.0
    bad = failed(database(raw[raw.zone != "AT"]))
    assert bad["prices within auction limits"].blocking
    assert list(bad["every zone is present"].rows["zone"]) == ["AT"]


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code, self.payload, self.headers = status, payload, {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        assert self.status_code < 400


def session(*responses):
    queue = list(responses)
    return type("S", (), {"get": staticmethod(lambda *a, **k: queue.pop(0))})


def test_fetch_waits_when_the_api_limits_the_rate(monkeypatch):
    waits = []
    monkeypatch.setattr(extract.time, "sleep", waits.append)
    good = {"unix_seconds": [1], "price": [2.0]}
    s = session(FakeResponse(429), FakeResponse(429), FakeResponse(200, good))
    assert extract.fetch("CH", pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02"), session=s) == good
    assert waits == [5, 10]


def test_fetch_rejects_inconsistent_payload():
    with pytest.raises(ValueError):
        extract.fetch("CH", pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02"),
                      session=session(FakeResponse(200, {"unix_seconds": [1, 2], "price": [2.0]})))
