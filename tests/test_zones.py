import pandas as pd
from conftest import database, make_raw

from power_prices.zones import compare


def test_same_price_share_and_gap():
    raw = make_raw(days=10, zones=["FR", "AT"])
    fr = raw.zone == "FR"
    raw.loc[fr, "price"] = raw.loc[~fr, "price"].to_numpy()
    half = raw[fr].index[: fr.sum() // 2]
    raw["price"] = raw["price"].astype("Float64")
    raw.loc[half, "price"] += 10.0
    r = compare(database(raw))
    assert len(r) == 1 and r.zone_a[0] == "AT" and r.zone_b[0] == "FR"
    assert r.same_price_pct[0] == 50.0 and r.mean_gap[0] == 5.0
    assert isinstance(r, pd.DataFrame) and r.hours[0] == 240
