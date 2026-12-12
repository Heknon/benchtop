import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# TODO: turn versioning on for the bucket, before the writes below
print("versioning:", s3.get_bucket_versioning(Bucket=bucket).get("Status", "never enabled"))

for theme in ["light", "dark", "solarized"]:
    r = s3.put_object(Bucket=bucket, Key="settings.json", Body=f'{{"theme": "{theme}"}}'.encode())
    print("wrote", theme, "as version", r.get("VersionId"))

# TODO: find the oldest version of settings.json and read that one, not the current one
body = s3.get_object(Bucket=bucket, Key="settings.json")["Body"].read()
print("first:", body.decode())
