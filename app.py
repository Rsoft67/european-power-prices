"""Dashboard: streamlit run app.py"""

import plotly.express as px
import streamlit as st

from power_prices.config import DB
from power_prices.load import connect

COLOURS = {"CH": "#D1495B", "FR": "#2E6FBB", "DE-LU": "#3A3A3A", "IT-North": "#2A9D6F", "AT": "#E09F3E"}

st.set_page_config(page_title="European power prices", layout="wide")
st.title("European day-ahead power prices")
if not DB.exists():
    st.error("No database yet. Run: python -m power_prices all")
    st.stop()


@st.cache_data(ttl=600)
def query(sql: str, params: list | None = None):
    with connect(read_only=True) as con:
        return con.execute(sql, params or []).df()


def tidy(fig, unit="EUR/MWh"):
    fig.update_layout(yaxis_title=unit, xaxis_title=None, legend_title=None, height=360, margin=dict(t=20, b=10))
    return fig


last = query("select max(delivery_day) as d from mart_daily")["d"][0]
st.caption(f"Data up to {last:%d %B %Y}. Source: Bundesnetzagentur | SMARD.de via energy-charts.info, CC BY 4.0.")
zones = st.multiselect("Zones", list(COLOURS), default=["CH", "FR", "DE-LU"])
if not zones:
    st.info("Choose at least one zone.")
    st.stop()
marks = ",".join("?" * len(zones))

year = query(f"""select zone, avg(base_price) as base, avg(spread) as spread, sum(negative_hours)::int as neg
                 from mart_daily where zone in ({marks}) and year(delivery_day) = {last.year} group by zone""", zones)
for col, row in zip(st.columns(len(year)), year.itertuples(), strict=True):
    col.metric(f"{row.zone}, {last.year} average", f"{row.base:.0f} EUR/MWh")
    col.caption(f"{row.neg} hours below zero")

left, right = st.columns(2)
left.subheader("Monthly average price")
left.plotly_chart(tidy(px.line(query(
    f"""select zone, date_trunc('month', delivery_day) as month, avg(base_price) as price
        from mart_daily where zone in ({marks}) group by all order by month""", zones),
    x="month", y="price", color="zone", color_discrete_map=COLOURS)), width="stretch")
right.subheader(f"Average price by hour of the day, {last.year}")
right.plotly_chart(tidy(px.line(query(
    f"""select zone, delivery_hour as hour, avg(price) as price from fct_hourly
        where zone in ({marks}) and year(delivery_day) = {last.year} group by all order by hour""", zones),
    x="hour", y="price", color="zone", color_discrete_map=COLOURS)), width="stretch")

left, right = st.columns(2)
left.subheader("Hours below zero per year")
left.plotly_chart(tidy(px.bar(query(
    f"""select zone, year(delivery_day)::varchar as year, sum(negative_hours)::int as hours
        from mart_daily where zone in ({marks}) group by all order by year""", zones),
    x="year", y="hours", color="zone", barmode="group", color_discrete_map=COLOURS), "hours"), width="stretch")
right.subheader("Price difference with Switzerland")
right.plotly_chart(tidy(px.line(query(
    "select zone, month, avg_spread from mart_spread_ch order by month"),
    x="month", y="avg_spread", color="zone", color_discrete_map=COLOURS)), width="stretch")

if query("select count(*) as n from information_schema.tables where table_name = 'fct_forecast'")["n"][0]:
    st.subheader("Next-day forecast for Switzerland")
    f = query("select * from fct_forecast order by day, hour")
    days = f["day"].dt.date
    chosen = st.date_input("Delivery day", days.max(), min_value=days.min(), max_value=days.max())
    one = f[days == chosen].rename(columns={"y": "actual", "naive": "simple reference", "lightgbm_relative": "model"})
    if one.empty:
        st.info("No forecast for this day.")
    else:
        st.plotly_chart(tidy(px.line(one, x="hour", y=["actual", "model", "simple reference"],
                        color_discrete_sequence=["#3A3A3A", "#D1495B", "#A8A8A8"])), width="stretch")
        err = (one["actual"] - one["model"]).abs().mean()
        st.caption(f"Mean absolute error of the model on this day: {err:.1f} EUR/MWh")
