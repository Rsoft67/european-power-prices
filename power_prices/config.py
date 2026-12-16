import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("POWER_DATA_DIR", ROOT / "data"))
RAW = DATA / "raw"
DB = DATA / "power.duckdb"
SQL = ROOT / "sql"
REPORTS = ROOT / "reports"

API = "https://api.energy-charts.info/price"
TZ = "Europe/Zurich"  # all five zones share Central European Time
ZONES = ["CH", "FR", "DE-LU", "IT-North", "AT"]
FIRST_YEAR = 2023

# Harmonised technical limits of the European day-ahead auction, EUR/MWh.
PRICE_MIN, PRICE_MAX = -500.0, 4000.0
