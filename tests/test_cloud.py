"""The same tests run on Amazon S3 (simulated by moto) and on Azure Blob Storage (Microsoft's emulator, Azurite)."""

import os
import uuid

import boto3
import pandas as pd
import pytest
from conftest import database, make_raw
from moto import mock_aws

from power_prices import cloud

AZURE = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")


@pytest.fixture(params=["s3", "azure"])
def store(request, monkeypatch):
    name = f"test-{uuid.uuid4().hex[:12]}"
    if request.param == "s3":
        monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
        for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
            monkeypatch.setenv(k, "testing")
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        with mock_aws():
            boto3.client("s3").create_bucket(Bucket=name)
            yield cloud.open_store(f"s3://{name}/power")
    else:
        if "devstoreaccount1" not in AZURE:  # never run on a real account
            pytest.skip("Azurite is not running")
        from azure.storage.blob import BlobServiceClient

        service = BlobServiceClient.from_connection_string(AZURE)
        service.create_container(name)
        yield cloud.open_store(f"az://{name}/power")
        service.delete_container(name)


def test_what_is_read_is_what_was_published(store, raw):
    con = database(raw)
    r = cloud.publish(con, store)
    assert r["files"] == r["sent"] == 5  # five zones, one year
    expected = con.execute("select * from fct_hourly order by zone, hour_utc").df()
    got = cloud.read(store).sort_values(["zone", "hour_utc"], ignore_index=True)
    pd.testing.assert_frame_equal(got, expected)


def test_only_changed_files_are_sent_again(store, raw):
    cloud.publish(database(raw), store)
    assert cloud.publish(database(raw), store)["sent"] == 0
    raw.loc[raw.zone == "FR", "price"] += 1
    assert cloud.publish(database(raw), store)["sent"] == 1


def test_an_altered_file_is_refused(store):
    cloud.publish(database(make_raw(days=3)), store)
    store.put("hourly/zone=FR/year=2026/prices.parquet", b"something else")
    with pytest.raises(ValueError, match="zone=FR"):
        cloud.read(store)


def test_reading_an_empty_place_says_so(store):
    with pytest.raises(FileNotFoundError):
        cloud.read(store)


@pytest.mark.parametrize("url", ["gs://bucket/x", "bucket/x", "s3://"])
def test_unknown_address(url):
    with pytest.raises(ValueError):
        cloud.open_store(url)
