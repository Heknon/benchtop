import os

import boto3

import sensorlog

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")
sensorlog.publish(s3, bucket)  # makes sure the log exists; not part of the exercise

# TODO: this downloads the whole 4 MiB log to look at 160 bytes of it.
# Fetch only the header and the last three records.
data = s3.get_object(Bucket=bucket, Key=sensorlog.KEY)["Body"].read()

header = data[:sensorlog.HEADER_SIZE].decode()
fields = dict(part.split("=", 1) for part in header.split() if "=" in part)
print("station", fields["station"])
print("records", fields["records"])

tail = data[-3 * sensorlog.RECORD_SIZE:].decode()
for line in tail.splitlines():
    print("record", line.strip())
