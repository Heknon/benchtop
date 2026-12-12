"""Evidence: Ceph Squid IAM accounts. An account root creates IAM users, attaches identity policies,
and RGW evaluates identity policy + bucket policy together."""
import json, time, boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from rgwadmin import E
kw = dict(endpoint_url=E, region_name="us-east-1")
iam = boto3.client("iam", aws_access_key_id="AKACMEROOT", aws_secret_access_key="SKACMEROOT", **kw)
root = boto3.client("s3", aws_access_key_id="AKACMEROOT", aws_secret_access_key="SKACMEROOT", config=Config(s3={"addressing_style": "path"}), **kw)
B = f"acme-data-{int(time.time())}"; root.create_bucket(Bucket=B)
for k in ["reports/q1.csv", "payroll/jan.csv"]: root.put_object(Bucket=B, Key=k, Body=b"x")
iam.create_user(UserName="analyst")
key = iam.create_access_key(UserName="analyst")["AccessKey"]
an = boto3.client("s3", aws_access_key_id=key["AccessKeyId"], aws_secret_access_key=key["SecretAccessKey"], config=Config(s3={"addressing_style": "path"}), **kw)
def t(name, f):
    try: r = f(); print("ALLOW", name)
    except ClientError as e: print("DENY ", name, e.response["Error"]["Code"])
time.sleep(1)
t("no policy: get reports/q1.csv", lambda: an.get_object(Bucket=B, Key="reports/q1.csv"))
iam.put_user_policy(UserName="analyst", PolicyName="read-reports", PolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{B}/reports/*"},
    {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": f"arn:aws:s3:::{B}", "Condition": {"StringLike": {"s3:prefix": ["reports/*"]}}}]}))
time.sleep(1)
t("identity policy: get reports/q1.csv", lambda: an.get_object(Bucket=B, Key="reports/q1.csv"))
t("identity policy: get payroll/jan.csv", lambda: an.get_object(Bucket=B, Key="payroll/jan.csv"))
t("identity policy: list prefix reports/", lambda: an.list_objects_v2(Bucket=B, Prefix="reports/"))
t("identity policy: list whole bucket", lambda: an.list_objects_v2(Bucket=B))
root.put_bucket_policy(Bucket=B, Policy=json.dumps({"Version": "2012-10-17", "Statement": [
    {"Effect": "Deny", "Principal": "*", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{B}/reports/*", "Condition": {"StringNotEquals": {"s3:ExistingObjectTag/classification": "public"}}}]}))
t("bucket deny (untagged): get reports/q1.csv", lambda: an.get_object(Bucket=B, Key="reports/q1.csv"))
root.put_object_tagging(Bucket=B, Key="reports/q1.csv", Tagging={"TagSet": [{"Key": "classification", "Value": "public"}]})
t("bucket deny (tagged public): get reports/q1.csv", lambda: an.get_object(Bucket=B, Key="reports/q1.csv"))
print("users:", [u["UserName"] for u in iam.list_users()["Users"]])
