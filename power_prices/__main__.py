"""Command line: python -m power_prices [extract|build|check|forecast|battery|zones|publish|all]"""

import argparse
import json
import sys

from . import battery, cloud, extract, forecast, load, quality, zones
from .config import DATA


def main() -> int:
    ap = argparse.ArgumentParser(prog="power_prices")
    ap.add_argument("step", choices=["extract", "build", "check", "forecast", "battery", "zones", "publish", "all"])
    ap.add_argument("--zone", default="CH")
    ap.add_argument("--to", help="publish: s3://bucket/prefix or az://container/prefix")
    a = ap.parse_args()
    if a.step == "publish" and not a.to:
        ap.error("publish needs --to")
    every = a.step == "all"
    if every or a.step == "extract":
        print("downloaded:", ", ".join(extract.run()) or "nothing new")
    if a.step == "extract":
        return 0
    DATA.mkdir(parents=True, exist_ok=True)
    con = load.connect()
    if every or a.step == "build":
        load.build(con, load.read_raw())
        print("hours loaded:", con.execute("select count(*) from fct_hourly").fetchone()[0])
    if every or a.step in ("build", "check"):
        failed = False
        for c in quality.run(con):
            status = "ok" if c.ok else ("FAILED" if c.blocking else "warning")
            print(f"[{status}] {c.name}" + ("" if c.ok else f" ({len(c.rows)} rows)"))
            if not c.ok:
                print(c.rows.head(5).to_string(index=False))
                failed |= c.blocking
        if failed:
            return 1  # bad data never reaches the forecast
    if every or a.step == "forecast":
        r = forecast.evaluate(con, a.zone)
        print(json.dumps({k: r[k] for k in ("validation", "test", "metrics", "best_reference",
                                            "gain_vs_best_reference_pct", "gain_95ci_pct",
                                            "relative_gain_vs_best_reference_pct",
                                            "relative_gain_vs_best_reference_95ci_pct")}, indent=2))
    if every or a.step == "battery":
        print(battery.evaluate(con).to_string(index=False))
    if every or a.step == "zones":
        print(zones.compare(con).to_string(index=False))
    if a.step == "publish":
        if any(c.blocking and not c.ok for c in quality.run(con)):
            print("Blocking quality error: nothing is published")
            return 1
        store = cloud.open_store(a.to)
        print(json.dumps(cloud.publish(con, store)))
        print(f"read back and verified: {len(cloud.read(store))} hours")
    return 0


if __name__ == "__main__":
    sys.exit(main())
