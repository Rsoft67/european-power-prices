"""Load the raw files into DuckDB and build the tables with SQL."""

import json

import duckdb
import pandas as pd

from .config import DB, RAW, SQL


def connect(read_only: bool = False, path=None) -> duckdb.DuckDBPyConnection:
    path = path or DB
    con = duckdb.connect(str(path), read_only=read_only)
    con.execute("set timezone = 'UTC'")
    return con


def read_raw(folder=None) -> pd.DataFrame:
    frames = []
    for path in sorted((folder or RAW).glob("*.json")):
        p = json.loads(path.read_text(encoding="utf-8"))
        frames.append(
            pd.DataFrame(
                {
                    "zone": path.stem.rsplit("_", 1)[0],
                    "ts": pd.to_datetime(p["unix_seconds"], unit="s", utc=True),
                    "price": pd.array(p["price"], dtype="Float64"),
                    "source_file": path.name,
                }
            )
        )
    if not frames:
        raise FileNotFoundError("No raw file. Run: python -m power_prices extract")
    return pd.concat(frames, ignore_index=True)


def build(con: duckdb.DuckDBPyConnection, raw: pd.DataFrame) -> None:
    con.register("raw_df", raw)
    con.execute("create or replace table raw_prices as select * from raw_df")
    con.unregister("raw_df")
    for script in sorted(SQL.glob("*.sql")):
        con.execute(script.read_text(encoding="utf-8"))
