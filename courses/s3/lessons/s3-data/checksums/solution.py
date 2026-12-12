import base64
import hashlib
import os

import boto3
from botocore.exceptions import ClientError

import wire

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def invoice(n: int) -> bytes:
    return (f"%PDF-1.7 invoice 2026-11-{n:04d}\n" + f"line item {n}\n" * 200).encode()


# Upload: checksums computed from the original bytes, before they travel.
for n in (5, 6, 7, 8):
    key = f"invoices/2026-11-{n:04d}.pdf"
    data = invoice(n)
    md5 = base64.b64encode(hashlib.md5(data).digest()).decode()
    sha256 = hashlib.sha256(data).hexdigest()
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=wire.send(key, data), ContentMD5=md5, Metadata={"sha256": sha256})
        print("stored", key)
    except ClientError as e:
        print("refused", key, e.response["Error"]["Code"])

# Read back and verify every invoice against the hash stored with it.
for obj in s3.list_objects_v2(Bucket=bucket, Prefix="invoices/").get("Contents", []):
    r = s3.get_object(Bucket=bucket, Key=obj["Key"])
    actual = hashlib.sha256(r["Body"].read()).hexdigest()
    expected = r["Metadata"].get("sha256")
    print("ok" if actual == expected else "corrupt", obj["Key"])
