import hashlib
import os
import random

import boto3
from boto3.s3.transfer import TransferConfig

bucket = os.environ["BUCKET"]
MB = 1024 * 1024

# A 25 MiB export file, the same every run.
with open("export.bin", "wb") as f:
    f.write(random.Random(7).randbytes(25 * MB))

config = TransferConfig(
    multipart_threshold=8 * MB,   # files above this go up in parts
    multipart_chunksize=5 * MB,   # the part size
    max_concurrency=8,            # parts in flight at once
)

s3 = boto3.client("s3")
s3.upload_file("export.bin", bucket, "exports/export.bin", Config=config)
s3.download_file(bucket, "exports/export.bin", "copy.bin", Config=config)

h = hashlib.sha256()
with open("copy.bin", "rb") as f:
    for block in iter(lambda: f.read(1024 * 1024), b""):
        h.update(block)
print("sha256", h.hexdigest())
