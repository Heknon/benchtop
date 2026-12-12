"""Evidence: an RGW per-user rate limit answers 503 SlowDown; what each boto3 retry mode does with it.
Run against the lab: python3 throttling.py  (needs labadmin and user carol)."""
import time, boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from rgwadmin import admin, E
admin("POST", "/admin/ratelimit", {"ratelimit-scope": "user", "uid": "carol", "max-read-ops": "20", "max-write-ops": "20", "enabled": "true"})
def client(mode, attempts):
    return boto3.client("s3", endpoint_url=E, aws_access_key_id="AKCAROL", aws_secret_access_key="SKCAROL", region_name="us-east-1",
                        config=Config(retries={"mode": mode, "max_attempts": attempts}, s3={"addressing_style": "path"}))
c = client("standard", 1)
try: c.create_bucket(Bucket="carol-throttle")
except ClientError: pass
time.sleep(61)
for mode, attempts in [("standard", 1), ("legacy", 5), ("standard", 10), ("adaptive", 10)]:
    time.sleep(61)  # let the one-minute window reset
    c = client(mode, attempts)
    ok = err = 0; codes = {}; t0 = time.time()
    for i in range(60):
        try:
            c.put_object(Bucket="carol-throttle", Key=f"k{i}", Body=b"x"); ok += 1
        except ClientError as e:
            err += 1; code = e.response["Error"]["Code"]; codes[code] = codes.get(code, 0) + 1
    print(f"mode={mode:8} max_attempts={attempts:2}  ok={ok:2} failed={err:2} codes={codes} elapsed={time.time()-t0:5.1f}s")
admin("POST", "/admin/ratelimit", {"ratelimit-scope": "user", "uid": "carol", "enabled": "false"})
