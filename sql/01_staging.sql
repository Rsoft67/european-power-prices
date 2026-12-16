-- One row per zone and delivery period, as published (60-minute or 15-minute products).
create or replace table stg_prices as
with numbered as (
    select zone, ts, price, source_file,
           row_number() over (partition by zone, ts order by source_file desc) as rn
    from raw_prices
)
select
    zone,
    ts,
    price,
    date_diff('minute', ts, lead(ts) over (partition by zone order by ts)) as minutes_to_next
from numbered
where rn = 1 and price is not null;
