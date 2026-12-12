import os
from datetime import datetime, timedelta, timezone

import boto3

bucket = os.environ["BUCKET"]
STALE_AFTER = timedelta(seconds=float(os.environ["STALE_AFTER_S"]))
MiB = 1024 * 1024
PART = 5 * MiB

s3 = boto3.client("s3")


def read_parts(name):
    """Yield the dump in 5 MiB chunks. The events dump's source fails midway."""
    for i in range(2):
        if name == "events" and i == 1:
            raise OSError("source went away while reading events")
        yield bytes([65 + i]) * (PART if i == 0 else MiB)


def sweep():
    """Abort uploads that were started long enough ago to be abandoned."""
    # TODO: find this bucket's multipart uploads older than STALE_AFTER and abort them.
    pass


def upload(key, name):
    upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key)["UploadId"]
    # TODO: if anything below fails, the upload stays open. Make sure it doesn't.
    parts = []
    for n, chunk in enumerate(read_parts(name), start=1):
        r = s3.upload_part(Bucket=bucket, Key=key, UploadId=upload_id, PartNumber=n, Body=chunk)
        parts.append({"PartNumber": n, "ETag": r["ETag"]})
    s3.complete_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id, MultipartUpload={"Parts": parts})


sweep()
for name in ("users", "orders", "events"):
    key = f"backups/2026-12-12/{name}.dump"
    try:
        upload(key, name)
        print("uploaded", key)
    except OSError as e:
        print("failed", key, e)
