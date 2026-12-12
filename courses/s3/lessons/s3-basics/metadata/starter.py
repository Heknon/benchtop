import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# 1. Upload the November report.
# TODO: browsers and tools should see it as text/csv, and it should carry
#       user metadata owner=billing and source=nightly-export.
s3.put_object(
    Bucket=bucket,
    Key="reports/2026-11.csv",
    Body=b"month,total\n2026-11,48200\n",
)

# 2. These pages were uploaded without a Content-Type: browsers download them
#    instead of showing them.
for key in ("site/index.html", "site/about.html", "site/pricing.html"):
    head = s3.head_object(Bucket=bucket, Key=key)
    print(key, head["ContentType"], head["Metadata"])
    # TODO: make the store serve this page as text/html, without uploading
    #       its bytes again and without losing its user metadata.
