"""Publishes November's sales export: a CSV of about 52 MiB, generated piece by piece.

Columns: order_id, store, amount_cents. One header line, then one line per order.
"""

import random

from botocore.exceptions import ClientError

KEY = "exports/sales-2026-11.csv"
ROWS = 2_200_000
STORES = [f"{city}-{n:02d}" for city in ("berlin", "lisbon", "oslo", "porto", "riga", "turin") for n in (1, 2)]
PART = 5 * 1024 * 1024


def lines():
    rnd = random.Random(2026)
    yield "order_id,store,amount_cents\n"
    for i in range(ROWS):
        store = STORES[min(int(rnd.paretovariate(1.6)) - 1, len(STORES) - 1)] if rnd.random() < 0.3 else rnd.choice(STORES)
        yield f"{100000000 + i},{store},{rnd.randint(150, 25000)}\n"


def publish(s3, bucket: str) -> None:
    """Upload the export in 5 MiB parts as it is generated, unless it is already there."""
    try:
        s3.head_object(Bucket=bucket, Key=KEY)
        return
    except ClientError:
        pass
    upload_id = s3.create_multipart_upload(Bucket=bucket, Key=KEY, ContentType="text/csv")["UploadId"]
    parts, buf = [], bytearray()

    def send(body):
        r = s3.upload_part(Bucket=bucket, Key=KEY, UploadId=upload_id, PartNumber=len(parts) + 1, Body=bytes(body))
        parts.append({"PartNumber": len(parts) + 1, "ETag": r["ETag"]})

    try:
        for line in lines():
            buf += line.encode()
            if len(buf) >= PART:
                send(buf)
                buf = bytearray()
        if buf:
            send(buf)
        s3.complete_multipart_upload(Bucket=bucket, Key=KEY, UploadId=upload_id, MultipartUpload={"Parts": parts})
    except BaseException:
        s3.abort_multipart_upload(Bucket=bucket, Key=KEY, UploadId=upload_id)
        raise
