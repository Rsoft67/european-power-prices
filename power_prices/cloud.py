"""Publish the hourly table to object storage: Amazon S3 or Azure Blob Storage.

One Parquet file per zone and year, plus a manifest with the size and fingerprint of each file.
A file is sent only when its fingerprint changed, and the manifest goes last: a reader that follows it
never sees a file that is not there yet.

Credentials never appear in the code. S3 uses the usual AWS chain (variables, profile, role); Azure uses
AZURE_STORAGE_CONNECTION_STRING.
"""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

import duckdb
import pandas as pd

MANIFEST = "manifest.json"


class Store(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes | None: ...  # None when the object does not exist


class S3Store:
    def __init__(self, bucket: str, prefix: str = ""):
        import boto3

        self.bucket, self.prefix = bucket, prefix
        self.client = boto3.client("s3", endpoint_url=os.getenv("AWS_ENDPOINT_URL"))

    def put(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=self.prefix + key, Body=data, ServerSideEncryption="AES256")

    def get(self, key: str) -> bytes | None:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=self.prefix + key)["Body"].read()
        except self.client.exceptions.NoSuchKey:
            return None


class AzureStore:
    def __init__(self, container: str, prefix: str = ""):
        from azure.storage.blob import BlobServiceClient

        service = BlobServiceClient.from_connection_string(os.environ["AZURE_STORAGE_CONNECTION_STRING"])
        self.client, self.prefix = service.get_container_client(container), prefix

    def put(self, key: str, data: bytes) -> None:
        self.client.upload_blob(self.prefix + key, data, overwrite=True)

    def get(self, key: str) -> bytes | None:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return self.client.download_blob(self.prefix + key).readall()
        except ResourceNotFoundError as e:
            if e.error_code == "ContainerNotFound":
                raise
            return None


def open_store(url: str) -> Store:
    """s3://bucket/prefix or az://container/prefix"""
    u = urlparse(url)
    prefix = u.path.strip("/")
    prefix = prefix + "/" if prefix else ""
    if u.scheme not in ("s3", "az") or not u.netloc:
        raise ValueError(f"Expected s3://bucket/prefix or az://container/prefix, got {url!r}")
    return S3Store(u.netloc, prefix) if u.scheme == "s3" else AzureStore(u.netloc, prefix)


def partitions(con: duckdb.DuckDBPyConnection) -> dict[str, tuple[bytes, int]]:
    """Parquet bytes and number of rows of each zone and year (UTC)."""
    out = {}
    groups = con.execute("select distinct zone, year(hour_utc) from fct_hourly order by 1, 2").fetchall()
    with tempfile.TemporaryDirectory() as tmp:
        for zone, year in groups:
            path = Path(tmp) / "part.parquet"
            con.execute("create or replace temp table part as select * from fct_hourly "
                        "where zone = ? and year(hour_utc) = ? order by hour_utc", [zone, year])
            con.execute(f"copy part to '{path.as_posix()}' (format parquet)")
            rows = con.execute("select count(*) from part").fetchone()[0]
            out[f"hourly/zone={zone}/year={year}/prices.parquet"] = (path.read_bytes(), rows)
    con.execute("drop table if exists part")
    return out


def publish(con: duckdb.DuckDBPyConnection, store: Store) -> dict[str, int]:
    old = json.loads(store.get(MANIFEST) or b"{}").get("files", {})
    files, sent = {}, 0
    for key, (data, rows) in partitions(con).items():
        files[key] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "rows": rows}
        if old.get(key) != files[key]:
            store.put(key, data)
            sent += 1
    store.put(MANIFEST, json.dumps({"files": files}, indent=2).encode())
    return {"files": len(files), "sent": sent, "unchanged": len(files) - sent,
            "rows": sum(f["rows"] for f in files.values())}


def read(store: Store) -> pd.DataFrame:
    """Read everything back, and refuse a file that is missing or altered."""
    manifest = store.get(MANIFEST)
    if manifest is None:
        raise FileNotFoundError("No manifest: nothing was published here")
    frames = []
    with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as con:
        con.execute("set timezone = 'UTC'")
        for key, info in json.loads(manifest)["files"].items():
            data = store.get(key)
            if data is None or hashlib.sha256(data).hexdigest() != info["sha256"]:
                raise ValueError(f"Missing or altered file: {key}")
            path = Path(tmp) / "part.parquet"
            path.write_bytes(data)
            query = f"select * from read_parquet('{path.as_posix()}', hive_partitioning = false)"
            frames.append(con.execute(query).df())
    return pd.concat(frames, ignore_index=True)
