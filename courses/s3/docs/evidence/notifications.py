"""Evidence: bucket notifications (SNS-compatible topics with an HTTP push endpoint) and bucket logging support."""
import json, time, threading, boto3
from http.server import BaseHTTPRequestHandler, HTTPServer
from botocore.config import Config
from botocore.exceptions import ClientError
from rgwadmin import E
got = []
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))); got.append(json.loads(body)); self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
srv = HTTPServer(("127.0.0.1", 18099), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
kw = dict(endpoint_url=E, region_name="us-east-1", aws_access_key_id="AKALICE", aws_secret_access_key="SKALICE")
s3 = boto3.client("s3", config=Config(s3={"addressing_style": "path"}), **kw); sns = boto3.client("sns", **kw)
B = f"notif-ev-{int(time.time())}"; s3.create_bucket(Bucket=B)
arn = sns.create_topic(Name="uploads", Attributes={"push-endpoint": "http://127.0.0.1:18099/hook", "persistent": "false"})["TopicArn"]
print("topic", arn)
s3.put_bucket_notification_configuration(Bucket=B, NotificationConfiguration={"TopicConfigurations": [
    {"Id": "new-images", "TopicArn": arn, "Events": ["s3:ObjectCreated:*"], "Filter": {"Key": {"FilterRules": [{"Name": "prefix", "Value": "images/"}, {"Name": "suffix", "Value": ".jpg"}]}}}]})
for k in ["images/a.jpg", "images/b.png", "docs/c.jpg", "images/d.jpg"]: s3.put_object(Bucket=B, Key=k, Body=b"x")
time.sleep(3)
print("events received:", [(r["eventName"], r["s3"]["object"]["key"]) for g in got for r in g["Records"]])
try:
    s3.put_bucket_logging(Bucket=B, BucketLoggingStatus={"LoggingEnabled": {"TargetBucket": B, "TargetPrefix": "logs/"}}); print("bucket logging: accepted")
except ClientError as e: print("bucket logging:", e.response["Error"]["Code"])
