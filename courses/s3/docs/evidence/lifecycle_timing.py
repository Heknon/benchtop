"""Evidence: lifecycle on RGW with rgw_lc_debug_interval=10 (one "day" = 10 s).
Measures when an Expiration Days=1 rule removes objects, what NoncurrentVersionExpiration does,
and that AbortIncompleteMultipartUpload clears uploads (visible as rgw.multimeta in bucket stats)."""
import time, boto3
from botocore.config import Config
from rgwadmin import admin, E
s3 = boto3.client("s3", endpoint_url=E, aws_access_key_id="AKALICE", aws_secret_access_key="SKALICE", region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))
B = f"lc-ev-{int(time.time())}"
s3.create_bucket(Bucket=B)
s3.put_bucket_versioning(Bucket=B, VersioningConfiguration={"Status": "Enabled"})
for k in ["tmp/a", "tmp/b", "reports/2026.csv"]: s3.put_object(Bucket=B, Key=k, Body=b"x")
for i in range(3): s3.put_object(Bucket=B, Key="reports/latest.json", Body=str(i).encode())
up = s3.create_multipart_upload(Bucket=B, Key="uploads/big.bin")["UploadId"]
s3.upload_part(Bucket=B, Key="uploads/big.bin", UploadId=up, PartNumber=1, Body=b"z" * 1024 * 1024)
s3.put_bucket_lifecycle_configuration(Bucket=B, LifecycleConfiguration={"Rules": [
    {"ID": "expire-tmp", "Status": "Enabled", "Filter": {"Prefix": "tmp/"}, "Expiration": {"Days": 1}},
    {"ID": "old-versions", "Status": "Enabled", "Filter": {"Prefix": "reports/"}, "NoncurrentVersionExpiration": {"NoncurrentDays": 1}},
    {"ID": "abort-mpu", "Status": "Enabled", "Filter": {"Prefix": ""}, "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}]})
t0 = time.time(); seen = {}
def state():
    v = s3.list_object_versions(Bucket=B)
    cur = sorted(x["Key"] for x in v.get("Versions", []) if x["IsLatest"])
    nonc = sum(1 for x in v.get("Versions", []) if not x["IsLatest"])
    dm = sorted(x["Key"] for x in v.get("DeleteMarkers", []))
    ups = len(s3.list_multipart_uploads(Bucket=B).get("Uploads", []))
    mm = admin("GET", "/admin/bucket", {"bucket": B, "stats": "true"})[1]["usage"].get("rgw.multimeta", {}).get("num_objects", 0)
    return {"current": cur, "noncurrent": nonc, "delete_markers": dm, "uploads": ups, "multimeta_objects": mm}
last = None
while time.time() - t0 < 150:
    s = state()
    if s != last:
        print(f"t={time.time()-t0:5.1f}s {s}"); last = s
    time.sleep(2)
