-- Hourly price = average of the periods inside the hour.
-- An hour holds 1 value (hourly product) or 4 values (15-minute product). Anything else is flagged.
create or replace table fct_hourly as
select
    zone,
    date_trunc('hour', ts)                                         as hour_utc,
    timezone('Europe/Zurich', date_trunc('hour', ts))              as hour_local,
    cast(timezone('Europe/Zurich', date_trunc('hour', ts)) as date) as delivery_day,
    hour(timezone('Europe/Zurich', date_trunc('hour', ts)))        as delivery_hour,
    avg(price)                                                     as price,
    min(price)                                                     as price_min,
    max(price)                                                     as price_max,
    count(*)                                                       as n_periods
from stg_prices
group by all;
