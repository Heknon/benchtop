import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

for u in s3.list_multipart_uploads(Bucket=bucket).get("Uploads", []):
    parts = s3.list_parts(Bucket=bucket, Key=u["Key"], UploadId=u["UploadId"]).get("Parts", [])
    print(f"open upload {u['Key']} started {u['Initiated']:%H:%M:%S}, {sum(p['Size'] for p in parts):,} bytes in {len(parts)} part(s)")

rules = [
    {
        # An empty prefix: every upload in the bucket, whatever its key.
        # No Expiration here, so no object is touched.
        "ID": "abort-stale-uploads",
        "Status": "Enabled",
        "Filter": {"Prefix": ""},
        "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1},
    }
]
s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": rules})
print(json.dumps(s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"], indent=2))
