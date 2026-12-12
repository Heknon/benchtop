import os

import boto3

import sensorlog

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")
sensorlog.publish(s3, bucket)  # makes sure the log exists; not part of the exercise


def read_range(spec: str) -> bytes:
    return s3.get_object(Bucket=bucket, Key=sensorlog.KEY, Range=f"bytes={spec}")["Body"].read()


# The header: the first 64 bytes (byte positions 0 to 63, both included).
header = read_range(f"0-{sensorlog.HEADER_SIZE - 1}").decode()
fields = dict(part.split("=", 1) for part in header.split() if "=" in part)
print("station", fields["station"])
print("records", fields["records"])

# The last three records: a suffix range counts back from the end.
tail = read_range(f"-{3 * sensorlog.RECORD_SIZE}").decode()
for line in tail.splitlines():
    print("record", line.strip())
