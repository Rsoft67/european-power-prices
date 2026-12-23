# European power prices

[![tests](https://github.com/Rsoft67/european-power-prices/actions/workflows/ci.yml/badge.svg)](https://github.com/Rsoft67/european-power-prices/actions/workflows/ci.yml)

A small data product on day-ahead electricity prices in five zones: Switzerland, France, Germany-Luxembourg,
Northern Italy and Austria. It downloads the prices, checks them, builds tables in SQL, forecasts the next day for
Switzerland and shows everything in a dashboard.

173,376 hourly prices from January 2023 to 15 December 2026.

![Dashboard](docs/dashboard.jpg)

**In short**

- **Problem**: what will electricity cost tomorrow, hour by hour, and can the source data be trusted?
- **Result**: 27.5% less forecast error than the usual reference on 2026 prices in Switzerland.
- **Skills shown**: SQL pipeline (DuckDB), data quality checks that stop the run, time series forecasting (LightGBM),
  Streamlit, Docker, publishing to Amazon S3 or Azure Blob Storage, 30 tests, automatic run every Monday with GitHub
  Actions.
- **Weak point**: the final model was found after seeing the 2026 results, so its score is a little optimistic.

## Results

Forecast of the 24 Swiss prices of the next day, January to 15 December 2026 (8,376 hours, average price 148 EUR/MWh):

| Method | Mean absolute error | Root mean squared error |
|---|---|---|
| Same hour last week | 28.25 | 44.30 |
| Same hour yesterday | 21.93 | 37.44 |
| Usual reference (yesterday, or last week for Sat, Sun, Mon) | 21.57 | 35.32 |
| LightGBM on price levels | 18.25 | 29.53 |
| **LightGBM on distances to the weekly average** | **15.63** | **26.46** |

In EUR/MWh. The last model makes 27.5% less error than the usual reference (95% interval: 22.9% to 32.1%, bootstrap
by week). Full figures: [`reports/forecast_CH.json`](reports/forecast_CH.json).

### What went wrong, and the fix

The first model was chosen on 2025 and looked good, except in October 2026, where it was much worse than the simple
reference (30.7 against 18.9). Prices were rising above every level seen before. A tree model averages values from its
training data, so it cannot predict higher than what it has seen: on 29 October the real average was 305 EUR/MWh and
the model said 213.

The second model predicts the distance to the average of the last seven days instead of the price itself. October
falls to 14.4. This idea came **after** looking at the 2026 results, so its 2026 score is a little optimistic. It is
also better on 2025, which was not used to design it (9.95 against 10.24), but only new months can confirm it.

## What a battery would have earned

`python -m power_prices battery` computes the income of a 1 MW battery on the day-ahead auction, one cycle per day at
most, 88% efficiency (assumption). The best plan of each day comes from dynamic programming, and a test compares it with
every possible plan on small cases. 2-hour battery, January to 15 December 2026, in EUR per kW and per year:

| Zone | Perfect knowledge of prices | Plan made with past prices only | Share captured |
|---|---|---|---|
| Germany-Luxembourg | 90.1 | 79.9 | 88.6% |
| Austria | 83.7 | 70.8 | 84.6% |
| **France** | **79.1** | **69.5** | **87.8%** |
| Switzerland | 59.3 | 52.1 | 87.8% |
| Northern Italy | 46.0 | 35.5 | 77.2% |

In France the second figure was 35.4 in 2023, 34.3 in 2024 and 42.3 in 2025. All zones, years and durations (1, 2 and
4 hours): [`reports/battery.json`](reports/battery.json).

This is gross income from one market only: no intraday, no balancing or ancillary services, no capacity market, no grid
fees, no battery wear. The 2026 figures are scaled to a full year from the days available. Plans use hourly averages,
even where the market now trades 15-minute products.

## Zones move apart

`python -m power_prices zones` counts how often two zones have the same price. Inside the European market coupling,
prices are equal as long as the grid has room; a difference means that a limit was reached somewhere.

| Germany-Luxembourg and Austria | 2023 | 2024 | 2025 | 2026 (to 15 December) |
|---|---|---|---|---|
| Hours with the same price | 31.0% | 15.5% | 11.0% | 8.3% |
| Mean gap, EUR/MWh | 9.0 | 11.4 | 13.0 | 24.3 |
| Mean gap, share of the price | 9.0% | 14.0% | 13.6% | 17.0% |

Germany and France follow the same path (29.1% of equal hours in 2023, 8.7% in 2026). Switzerland, outside the
coupling, almost never has the price of a neighbour.

Two limits. Since October 2025 these zones trade 15-minute products, and an hourly average is equal only when the four
quarters are, so the last two columns of the first row are pushed down. The drop from 2023 to 2024 does not have this
problem. And prices alone do not say which line or which limit is the cause: this needs grid data.

## Data problems found in the source

| Problem | What the pipeline does |
|---|---|
| Zones moved from 60-minute to 15-minute prices at different dates (1 October 2025 for four zones, 4 November 2026 for the Swiss series) | Hourly average, number of periods kept for each hour |
| France has no price for 21 November 2026 | Warning. The day is left empty, not invented |
| One Swiss hour on 30 November 2026 has one value instead of four | Warning |
| Clock changes: days of 23 or 25 hours | Completeness is checked against the real length of each day |
| The API limits the number of calls | Waits and retries; past years are downloaded once |

Errors that make the data wrong (missing hour, impossible price, missing zone) stop the run before the forecast.

## How it works

```
energy-charts API ─► raw JSON (one file per zone and year)
                        │
                        ▼
              DuckDB: staging ─► hourly ─► daily indicators      sql/*.sql
                        │
                        ▼
                 quality checks ──► stop if blocking
                        │
              ┌─────────┴─────────┐
              ▼                   ▼
      next-day forecast    Streamlit dashboard
```

**No look-ahead.** Prices for day D are fixed around noon on D-1. The forecast is meant for the morning of D-1, so it
only uses prices up to the end of D-1. A test changes every price from day D onwards and verifies that the inputs do
not move. The model is retrained each month on earlier days only.

## Publish to S3 or Azure

```bash
pip install -e ".[cloud]"
python -m power_prices publish --to s3://my-bucket/prices     # usual AWS credentials
python -m power_prices publish --to az://my-container/prices  # AZURE_STORAGE_CONNECTION_STRING
```

The hourly table becomes one Parquet file per zone and year (25 files), plus a manifest with the fingerprint of each
file. A second run sends only the files that changed. After each run everything is read back and checked against the
manifest. Data that fails a blocking quality check is not published.

The same tests run on both services: S3 simulated by [moto](https://github.com/getmoto/moto), Azure with
[Azurite](https://github.com/Azure/Azurite), Microsoft's emulator. The 173,376 hours were published and read back this
way on both. It has not been run on a paid AWS or Azure account.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m power_prices all      # about 2 minutes, most of it waiting for the API limit
streamlit run app.py
```

With Docker:

```bash
docker build -t power-prices .
docker run --rm -v power-data:/app/data power-prices python -m power_prices all
docker run -p 8501:8501 -v power-data:/app/data power-prices
```

GitHub Actions runs the linter and 30 tests, builds the Docker image and checks that the container answers. Another
workflow runs the whole pipeline on fresh data every Monday.

## Limits

- Only past prices are used. Weather, demand, gas prices and power plant outages would help, mostly on days with a
  sudden change.
- One zone is forecast. The command accepts `--zone`, but only Switzerland was studied; the holidays are those of Zurich.
- The forecast is a single value, without a range of possible prices.

## Sources and tools

Prices: Bundesnetzagentur | SMARD.de through [energy-charts.info](https://energy-charts.info), licence CC BY 4.0.
The data is downloaded by the code and is not stored in this repository.

Personal project, written with the help of an AI coding assistant.
