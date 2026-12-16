import duckdb
import numpy as np
import pandas as pd
import pytest

from power_prices.config import ZONES
from power_prices.load import build


def make_raw(days=60, start="2026-02-20", zones=ZONES):
    """Synthetic prices. The period includes the clock change of 29 March 2026."""
    ts = pd.date_range(start, periods=days * 24, freq="h", tz="Europe/Zurich").tz_convert("UTC")
    rng = np.random.default_rng(0)
    return pd.concat([
        pd.DataFrame({"zone": z, "ts": ts, "price": pd.array(80 + rng.normal(0, 10, len(ts)), dtype="Float64"),
                      "source_file": f"{z}_2026.json"}) for z in zones], ignore_index=True)


def database(raw):
    con = duckdb.connect()
    con.execute("set timezone = 'UTC'")
    build(con, raw)
    return con


@pytest.fixture
def raw():
    return make_raw()
