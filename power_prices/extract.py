"""Download raw prices, one JSON file per zone and year."""

import json
import time
from datetime import date, timedelta

import requests

from .config import API, FIRST_YEAR, RAW, ZONES


def fetch(zone: str, start: date, end: date, retries: int = 6, session=requests) -> dict:
    """Call the API and wait when it answers 429 (it limits the request rate)."""
    for attempt in range(retries):
        r = session.get(
            API, params={"bzn": zone, "start": start.isoformat(), "end": end.isoformat()}, timeout=60
        )
        if r.status_code == 429 or r.status_code >= 500:
            wait = int(r.headers.get("Retry-After", 0) or 0)
            time.sleep(max(wait, 5 * 2**attempt))
            continue
        r.raise_for_status()
        payload = r.json()
        if len(payload["unix_seconds"]) != len(payload["price"]):
            raise ValueError(f"{zone}: timestamps and prices have different lengths")
        return payload
    raise RuntimeError(f"{zone} {start}: still refused after {retries} attempts")


def run(today: date | None = None) -> list[str]:
    """Past years are downloaded once; the current year is refreshed on every run."""
    today = today or date.today()
    RAW.mkdir(parents=True, exist_ok=True)
    written = []
    for zone in ZONES:
        for year in range(FIRST_YEAR, today.year + 1):
            path = RAW / f"{zone}_{year}.json"
            if path.exists() and year < today.year:
                continue
            end = min(date(year, 12, 31), today - timedelta(days=1))
            if end < date(year, 1, 1):
                continue
            payload = fetch(zone, date(year, 1, 1), end)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            tmp.replace(path)  # atomic: a crash never leaves half a file
            written.append(path.name)
            time.sleep(2)
    return written
