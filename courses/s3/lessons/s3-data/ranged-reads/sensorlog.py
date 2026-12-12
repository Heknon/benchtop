"""Publishes the station's sensor log: a 64-byte header, then fixed-width records.

Layout (all ASCII):
  bytes 0-63     header, e.g. "SENSORLOG v2 station=north-7 records=131072 width=32", padded with spaces, ending in "\\n"
  then           one 32-byte record per reading: "<seq:08d>,<unix time>,<value:.2f>", padded, ending in "\\n"
"""

import random

from botocore.exceptions import ClientError

KEY = "sensors/north-7.log"
HEADER_SIZE = 64
RECORD_SIZE = 32
RECORDS = 131072


def build() -> bytes:
    rnd = random.Random(42)
    header = f"SENSORLOG v2 station=north-7 records={RECORDS} width={RECORD_SIZE}".ljust(HEADER_SIZE - 1) + "\n"
    out = [header.encode()]
    t = 1796000000
    value = 12.0
    for seq in range(RECORDS):
        t += 15
        value = round(value + rnd.uniform(-0.5, 0.5), 2)
        out.append(f"{seq:08d},{t},{value:.2f}".ljust(RECORD_SIZE - 1).encode() + b"\n")
    return b"".join(out)


def publish(s3, bucket: str) -> None:
    """Write the log to the bucket, unless it is already there."""
    try:
        s3.head_object(Bucket=bucket, Key=KEY)
    except ClientError:
        s3.put_object(Bucket=bucket, Key=KEY, Body=build(), ContentType="text/plain")
