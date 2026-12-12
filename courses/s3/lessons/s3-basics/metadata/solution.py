import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# 1. Upload with the right Content-Type and user metadata.
s3.put_object(
    Bucket=bucket,
    Key="reports/2026-11.csv",
    Body=b"month,total\n2026-11,48200\n",
    ContentType="text/csv",
    Metadata={"owner": "billing", "source": "nightly-export"},
)

# 2. Fix pages stored as application/octet-stream: copy each onto itself with
#    new headers. REPLACE replaces all metadata, so carry the old user metadata over.
for key in ("site/index.html", "site/about.html", "site/pricing.html"):
    head = s3.head_object(Bucket=bucket, Key=key)
    s3.copy_object(
        Bucket=bucket,
        Key=key,
        CopySource={"Bucket": bucket, "Key": key},
        MetadataDirective="REPLACE",
        ContentType="text/html",
        Metadata=head["Metadata"],
    )
    after = s3.head_object(Bucket=bucket, Key=key)
    print(key, after["ContentType"], after["Metadata"])
