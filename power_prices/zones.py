"""How often two zones have the same price, and how far apart they are, per year.

Inside the European market coupling, two neighbouring zones have the same price as long as the grid between them has
room. A different price means that a limit was reached. Switzerland is not part of the coupling.
"""

import pandas as pd

QUERY = """
select a.zone as zone_a, b.zone as zone_b, year(a.delivery_day) as year,
       round(100 * avg(case when abs(a.price - b.price) < 0.01 then 1 else 0 end), 1) as same_price_pct,
       round(avg(abs(a.price - b.price)), 1) as mean_gap,
       round(100 * avg(abs(a.price - b.price)) / avg((abs(a.price) + abs(b.price)) / 2), 1) as gap_pct_of_price,
       count(*) as hours
from fct_hourly a
join fct_hourly b on a.hour_utc = b.hour_utc and a.zone < b.zone
group by all
order by all
"""


def compare(con) -> pd.DataFrame:
    return con.execute(QUERY).df()
