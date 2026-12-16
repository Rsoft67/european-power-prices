-- Daily indicators used by the dashboard.
create or replace table mart_daily as
select
    zone,
    delivery_day,
    count(*)                                                          as n_hours,
    avg(price)                                                        as base_price,
    avg(price) filter (where delivery_hour between 8 and 19)          as peak_price,
    max(price) - min(price)                                           as spread,
    count(*) filter (where price < 0)                                 as negative_hours
from fct_hourly
group by zone, delivery_day;

-- How far each zone is from Switzerland, and how often the prices are the same.
create or replace table mart_spread_ch as
select
    n.zone,
    date_trunc('month', n.delivery_day)                 as month,
    avg(n.price - c.price)                              as avg_spread,
    avg(case when abs(n.price - c.price) < 0.01 then 1 else 0 end) as share_equal,
    corr(n.price, c.price)                              as correlation,
    count(*)                                            as n_hours
from fct_hourly n
join fct_hourly c on c.hour_utc = n.hour_utc and c.zone = 'CH'
where n.zone <> 'CH'
group by n.zone, month;
