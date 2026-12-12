"""Minimal RGW Admin Ops client (SigV4-signed), shared by the evidence scripts."""
import os, urllib.parse, requests
from botocore.auth import S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

E = os.getenv("S3_ENDPOINT", "http://localhost:7480")
CRED = Credentials(os.getenv("RGW_ADMIN_KEY", "LABADMIN"), os.getenv("RGW_ADMIN_SECRET", "LABADMINSECRET"))

def admin(method, path, params=None):
    url = E + path + ("?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote) if params else "")
    req = AWSRequest(method=method, url=url)
    S3SigV4Auth(CRED, "s3", "us-east-1").add_auth(req)
    r = requests.request(method, url, headers=dict(req.headers))
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text
