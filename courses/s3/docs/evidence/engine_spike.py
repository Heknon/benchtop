"""Evidence for the engine's design: Admin Ops users and accounts, a COLD transition, lifecycle size
filters, a Deny requiring SSE, CORS preflight and a presigned POST policy, all on the lab store."""
import json, time, urllib.request, requests, boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from rgwadmin import admin, E
run = f"spike{int(time.time()) % 100000}"
print("create user:", admin("PUT", "/admin/user", {"uid": f"run-{run}", "display-name": run, "access-key": f"AK{run}", "secret-key": f"SK{run}"})[0])
print("create peer:", admin("PUT", "/admin/user", {"uid": f"run-{run}-peer", "display-name": run + " peer", "access-key": f"AK{run}P", "secret-key": f"SK{run}P"})[0])
st, acct = admin("POST", "/admin/account", {"name": f"run-{run}"}); print("create account:", st, acct if st != 200 else acct.get("id"))
def cli(ak, sk, svc="s3"): return boto3.client(svc, endpoint_url=E, aws_access_key_id=ak, aws_secret_access_key=sk, region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))
s3, peer = cli(f"AK{run}", f"SK{run}"), cli(f"AK{run}P", f"SK{run}P")
B = f"run-{run}-data"; s3.create_bucket(Bucket=B)
for k, size in [("archive/a.bin", 10), ("archive/b.bin", 10), ("logs/small.txt", 100), ("logs/big.txt", 200000), ("keep.txt", 5)]:
    s3.put_object(Bucket=B, Key=k, Body=b"x" * size)
s3.put_bucket_lifecycle_configuration(Bucket=B, LifecycleConfiguration={"Rules": [
    {"ID": "cold", "Status": "Enabled", "Filter": {"Prefix": "archive/"}, "Transitions": [{"Days": 1, "StorageClass": "COLD"}]},
    {"ID": "big-logs", "Status": "Enabled", "Filter": {"And": {"Prefix": "logs/", "ObjectSizeGreaterThan": 100000}}, "Expiration": {"Days": 1}}]})
t0 = time.time()
while time.time() - t0 < 90:
    keys = {o["Key"]: o.get("StorageClass") for o in s3.list_objects_v2(Bucket=B).get("Contents", [])}
    if keys.get("archive/a.bin") == "COLD" and "logs/big.txt" not in keys: break
    time.sleep(3)
print(f"after {time.time()-t0:.0f}s:", keys)
print("COLD object readable:", s3.get_object(Bucket=B, Key="archive/a.bin")["Body"].read() == b"x" * 10, s3.head_object(Bucket=B, Key="archive/a.bin").get("StorageClass"))
pol = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"AWS": [f"arn:aws:iam:::user/run-{run}-peer"]}, "Action": ["s3:PutObject"], "Resource": [f"arn:aws:s3:::{B}/*"]},
    {"Effect": "Deny", "Principal": "*", "Action": "s3:PutObject", "Resource": f"arn:aws:s3:::{B}/*", "Condition": {"StringNotEquals": {"s3:x-amz-server-side-encryption": "aws:kms"}}}]}
s3.put_bucket_policy(Bucket=B, Policy=json.dumps(pol))
def code(f):
    try: f(); return "allowed"
    except ClientError as e: return "denied " + e.response["Error"]["Code"]
print("peer PUT without SSE:", code(lambda: peer.put_object(Bucket=B, Key="in/a", Body=b"x")))
print("peer PUT with SSE-KMS:", code(lambda: peer.put_object(Bucket=B, Key="in/b", Body=b"x", ServerSideEncryption="aws:kms", SSEKMSKeyId="lab-key")))
pol["Statement"][1]["Condition"] = {"Null": {"s3:x-amz-server-side-encryption": "true"}}
s3.put_bucket_policy(Bucket=B, Policy=json.dumps(pol))
print("Null-condition variant, PUT without SSE:", code(lambda: peer.put_object(Bucket=B, Key="in/c", Body=b"x")))
s3.delete_bucket_policy(Bucket=B)
s3.put_bucket_cors(Bucket=B, CORSConfiguration={"CORSRules": [{"AllowedOrigins": ["https://app.example.com"], "AllowedMethods": ["PUT", "POST"], "AllowedHeaders": ["*"], "MaxAgeSeconds": 600}]})
for origin in ["https://app.example.com", "https://evil.example.net"]:
    r = requests.options(f"{E}/{B}/up.txt", headers={"Origin": origin, "Access-Control-Request-Method": "PUT"})
    print("preflight", origin, r.status_code, r.headers.get("Access-Control-Allow-Origin"))
post = s3.generate_presigned_post(B, "uploads/${filename}", Fields={"Content-Type": "image/png"},
    Conditions=[["starts-with", "$key", "uploads/"], ["content-length-range", 1, 1000], {"Content-Type": "image/png"}], ExpiresIn=120)
def do_post(key, size, ctype):
    f = dict(post["fields"]); f["key"] = key; f["Content-Type"] = ctype
    return requests.post(post["url"], data=f, files={"file": ("x", b"p" * size)}).status_code
print("POST ok:", do_post("uploads/a.png", 100, "image/png"))
print("POST too big:", do_post("uploads/b.png", 5000, "image/png"))
print("POST outside prefix:", do_post("other/c.png", 100, "image/png"))
print("POST wrong type:", do_post("uploads/d.png", 100, "text/html"))
print("delete user (purge):", admin("DELETE", "/admin/user", {"uid": f"run-{run}-peer", "purge-data": "true"})[0])
