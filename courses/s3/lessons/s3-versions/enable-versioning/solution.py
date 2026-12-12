import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
print("versioning:", s3.get_bucket_versioning(Bucket=bucket).get("Status"))

for theme in ["light", "dark", "solarized"]:
    r = s3.put_object(Bucket=bucket, Key="settings.json", Body=f'{{"theme": "{theme}"}}'.encode())
    print("wrote", theme, "as version", r.get("VersionId"))

# Versions of a key are listed newest first.
versions = s3.list_object_versions(Bucket=bucket, Prefix="settings.json")["Versions"]
versions = [v for v in versions if v["Key"] == "settings.json"]
oldest = versions[-1]
body = s3.get_object(Bucket=bucket, Key="settings.json", VersionId=oldest["VersionId"])["Body"].read()
print("first:", body.decode())
