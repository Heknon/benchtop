import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

rules = [
    {
        # The class name must be one this store defines: here, COLD.
        "ID": "archive-to-cold",
        "Status": "Enabled",
        "Filter": {"Prefix": "archive/"},
        "Transitions": [{"Days": 1, "StorageClass": "COLD"}],
    }
]
s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": rules})
print(json.dumps(s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"], indent=2))

for o in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
    print(f"{o['Key']:28} {o.get('StorageClass', 'STANDARD')}")
