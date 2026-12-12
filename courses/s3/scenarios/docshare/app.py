"""docshare: a small document platform built on S3, for the S3 course's incidents.

One process runs five services. Each signs its requests with an RGW user of its
own (access key ``DOCSHARE<SERVICE>``) and sends them through the lab's request
tap, which counts them per service (``s3tap_*`` metrics):

- uploads      stores tenants' documents in ``docshare-docs`` (multipart for scans
               over 5 MiB), writes a scratch manifest under ``tmp/`` and rewrites the
               tenant's index in ``docshare-state`` after every upload. The load generator.
- thumbnailer  reads each new document and writes a preview under ``previews/``.
- reports      every 30 s, lists each tenant's documents and totals their size.
- links        hands out presigned download links for older documents and follows them.
- retention    owns both buckets: applies the platform's lifecycle, bucket policy and
               versioning settings, and deletes documents past the platform's retention.

``/svc/<service>/_stats``, ``/_chaos`` and ``/_load`` are the platform's scenario
contract. A reset re-applies the healthy configuration and reads it back.
"""

from __future__ import annotations

import collections
import contextlib
import json
import logging
import os
import queue
import random
import threading
import time
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import boto3
import httpx
from botocore.auth import S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials
from botocore.exceptions import ClientError
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse

log = logging.getLogger("docshare")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

S3_ENDPOINT = os.environ.get("DOCSHARE_S3_ENDPOINT", "http://127.0.0.1:7481")  # the request tap
RGW_URL = os.environ.get("DOCSHARE_RGW_URL", "http://127.0.0.1:7480")  # admin API, direct
ADMIN_KEY = os.environ.get("RGW_ADMIN_KEY", "LABADMIN")
ADMIN_SECRET = os.environ.get("RGW_ADMIN_SECRET", "LABADMINSECRET")
SECRET = os.environ.get("DOCSHARE_SECRET", "docshare-lab-secret")
PREFIX = os.environ.get("DOCSHARE_KEY_PREFIX", "DOCSHARE")
DOCS = os.environ.get("DOCSHARE_DOCS_BUCKET", "docshare-docs")
STATE = os.environ.get("DOCSHARE_STATE_BUCKET", "docshare-state")
RETAIN_S = float(os.environ.get("DOCSHARE_RETAIN_S", "1200"))  # documents are deleted after 20 minutes
BASELINE_SLOWDOWN = float(os.environ.get("DOCSHARE_BASELINE_SLOWDOWN", "0.03"))
TENANTS = ["fernwood", "halcyon", "tidewater", "marlow", "quarrystone", "brightwell"]
SERVICES = ["uploads", "thumbnailer", "reports", "links", "retention"]
USERS = SERVICES + ["auditor"]
MIB = 1024 * 1024

DEFAULTS: dict[str, dict[str, Any]] = {
    "uploads": {"rate": float(os.environ.get("DOCSHARE_RPS", "2")), "retries": 5, "orphan_parts": False, "slowdown": BASELINE_SLOWDOWN},
    "thumbnailer": {},
    "reports": {"list_everything": False},
    "links": {},
    "retention": {"lifecycle_everything": False, "days": 2, "policy_deny": False, "versioned_rewrites": False},
}


def arn(user: str) -> str:
    return f"arn:aws:iam:::user/docshare-{user}"


def s3_client(user: str, retries: int = 5, pool: int = 16):
    cfg = Config(s3={"addressing_style": "path"}, signature_version="s3v4", max_pool_connections=pool, connect_timeout=5, read_timeout=30,
                 retries={"mode": "standard", "total_max_attempts": max(1, retries)})
    return boto3.client("s3", endpoint_url=S3_ENDPOINT, aws_access_key_id=f"{PREFIX}{user.upper()}", aws_secret_access_key=SECRET,
                        region_name="us-east-1", config=cfg)


def admin(method: str, path: str, params: dict) -> httpx.Response:
    q = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    url = f"{RGW_URL}{path}?{q}"
    req = AWSRequest(method=method, url=url)
    S3SigV4Auth(Credentials(ADMIN_KEY, ADMIN_SECRET), "s3", "us-east-1").add_auth(req)
    return httpx.request(method, url, headers=dict(req.headers), timeout=20)


def tap_faults(service: str, slowdown: float) -> None:
    try:
        httpx.post(f"{S3_ENDPOINT}/_tap/faults", json={"service": service, "slowdown": slowdown}, timeout=5)
    except httpx.HTTPError as e:
        log.warning("could not set tap faults: %s", e)


# ------------------------------------------------------------------ shared state

class State:
    def __init__(self) -> None:
        self.started = time.time()
        self.chaos = {s: dict(d) for s, d in DEFAULTS.items()}
        self.counts: dict[str, collections.Counter] = {s: collections.Counter() for s in SERVICES}
        self.recent: dict[str, collections.deque] = {s: collections.deque(maxlen=2000) for s in SERVICES}
        self.errors: dict[str, str | None] = {s: None for s in SERVICES}
        self.lock = threading.Lock()
        self.docs: collections.OrderedDict[str, tuple[float, int]] = collections.OrderedDict()  # key -> (t, size)
        self.thumbs: queue.Queue = queue.Queue(maxsize=20000)
        self.tenant_index: dict[str, collections.deque] = {t: collections.deque(maxlen=100) for t in TENANTS}
        self.report: dict[str, Any] = {}
        self.ready = False
        self.setup_error: str | None = None

    def ok(self, svc: str, op: str) -> None:
        self.counts[svc][f"{op}_ok"] += 1
        self.recent[svc].append(time.time())

    def fail(self, svc: str, op: str, e: Exception) -> None:
        code = e.response.get("Error", {}).get("Code") if isinstance(e, ClientError) else type(e).__name__
        self.counts[svc][f"{op}_error"] += 1
        self.errors[svc] = f"{op}: {code}"


S = State()


# ------------------------------------------------------------------ configuration (retention owns the buckets)

def healthy_policy(deny_thumbnailer: bool = False) -> dict:
    read_cfg = ["s3:ListBucket", "s3:ListBucketVersions", "s3:ListBucketMultipartUploads", "s3:GetBucketPolicy", "s3:GetLifecycleConfiguration",
                "s3:GetBucketVersioning", "s3:GetBucketCORS", "s3:GetBucketNotification"]
    st = [
        {"Sid": "UploadsWrite", "Effect": "Allow", "Principal": {"AWS": [arn("uploads")]},
         "Action": ["s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"],
         "Resource": [f"arn:aws:s3:::{DOCS}/docs/*", f"arn:aws:s3:::{DOCS}/tmp/*"]},
        {"Sid": "ThumbnailerRead", "Effect": "Allow", "Principal": {"AWS": [arn("thumbnailer")]}, "Action": ["s3:GetObject"], "Resource": [f"arn:aws:s3:::{DOCS}/docs/*"]},
        {"Sid": "ThumbnailerWrite", "Effect": "Allow", "Principal": {"AWS": [arn("thumbnailer")]}, "Action": ["s3:PutObject"], "Resource": [f"arn:aws:s3:::{DOCS}/previews/*"]},
        {"Sid": "ReportsList", "Effect": "Allow", "Principal": {"AWS": [arn("reports")]}, "Action": ["s3:ListBucket"], "Resource": [f"arn:aws:s3:::{DOCS}"]},
        {"Sid": "LinksRead", "Effect": "Allow", "Principal": {"AWS": [arn("links")]}, "Action": ["s3:GetObject"], "Resource": [f"arn:aws:s3:::{DOCS}/docs/*"]},
        {"Sid": "LinksList", "Effect": "Allow", "Principal": {"AWS": [arn("links")]}, "Action": ["s3:ListBucket"], "Resource": [f"arn:aws:s3:::{DOCS}"]},
        {"Sid": "AuditorRead", "Effect": "Allow", "Principal": {"AWS": [arn("auditor")]}, "Action": read_cfg, "Resource": [f"arn:aws:s3:::{DOCS}"]},
        {"Sid": "AuditorObjects", "Effect": "Allow", "Principal": {"AWS": [arn("auditor")]}, "Action": ["s3:GetObject", "s3:GetObjectTagging", "s3:GetObjectVersion"],
         "Resource": [f"arn:aws:s3:::{DOCS}/*"]},
    ]
    if deny_thumbnailer:
        st.append({"Sid": "QuarantineUnscannedDocuments", "Effect": "Deny", "Principal": {"AWS": [arn("thumbnailer"), arn("reports")]},
                   "Action": ["s3:GetObject"], "Resource": [f"arn:aws:s3:::{DOCS}/docs/*"]})
    return {"Version": "2012-10-17", "Statement": st}


def state_policy() -> dict:
    read_cfg = ["s3:ListBucket", "s3:ListBucketVersions", "s3:ListBucketMultipartUploads", "s3:GetBucketPolicy", "s3:GetLifecycleConfiguration",
                "s3:GetBucketVersioning"]
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": "UploadsIndex", "Effect": "Allow", "Principal": {"AWS": [arn("uploads")]}, "Action": ["s3:PutObject", "s3:GetObject"], "Resource": [f"arn:aws:s3:::{STATE}/index/*"]},
        {"Sid": "AuditorRead", "Effect": "Allow", "Principal": {"AWS": [arn("auditor")]}, "Action": read_cfg, "Resource": [f"arn:aws:s3:::{STATE}"]},
        {"Sid": "AuditorObjects", "Effect": "Allow", "Principal": {"AWS": [arn("auditor")]}, "Action": ["s3:GetObject", "s3:GetObjectVersion"], "Resource": [f"arn:aws:s3:::{STATE}/*"]},
    ]}


def lifecycle(everything: bool, days: int) -> dict:
    # The healthy rule expires upload scratch manifests. The faulty one lost its prefix in a refactor.
    flt = {"Prefix": ""} if everything else {"Prefix": "tmp/"}
    return {"Rules": [{"ID": "expire-scratch", "Status": "Enabled", "Filter": flt, "Expiration": {"Days": int(days) if everything else 2}}]}


def apply_retention(owner, steps: list[dict]) -> bool:
    """Apply retention's current settings and read each one back."""
    c = S.chaos["retention"]
    ok = True

    def step(name: str, fn) -> None:
        nonlocal ok
        try:
            fn()
            steps.append({"step": name, "ok": True})
        except Exception as e:
            ok = False
            steps.append({"step": name, "ok": False, "error": str(e)[:200]})

    want_lc = lifecycle(c["lifecycle_everything"], c["days"])

    def lc():
        owner.put_bucket_lifecycle_configuration(Bucket=DOCS, LifecycleConfiguration=want_lc)
        got = owner.get_bucket_lifecycle_configuration(Bucket=DOCS)["Rules"]
        if [r.get("Filter", {}).get("Prefix", r.get("Prefix")) for r in got] != [want_lc["Rules"][0]["Filter"]["Prefix"]]:
            raise RuntimeError(f"lifecycle reads back as {got}")

    def pol():
        owner.put_bucket_policy(Bucket=DOCS, Policy=json.dumps(healthy_policy(c["policy_deny"])))
        owner.put_bucket_policy(Bucket=STATE, Policy=json.dumps(state_policy()))
        got = json.loads(owner.get_bucket_policy(Bucket=DOCS)["Policy"])
        if any(s.get("Effect") == "Deny" for s in got["Statement"]) != bool(c["policy_deny"]):
            raise RuntimeError("bucket policy did not read back as applied")

    def ver():
        status = owner.get_bucket_versioning(Bucket=STATE).get("Status")
        if c["versioned_rewrites"]:
            owner.put_bucket_versioning(Bucket=STATE, VersioningConfiguration={"Status": "Enabled"})
        elif status == "Enabled":
            owner.put_bucket_versioning(Bucket=STATE, VersioningConfiguration={"Status": "Suspended"})
            purge_noncurrent(owner)
        elif status == "Suspended":
            purge_noncurrent(owner)

    step("lifecycle docshare-docs", lc)
    step("bucket policies", pol)
    step("versioning docshare-state", ver)
    return ok


def purge_noncurrent(owner) -> None:
    kw: dict = {"Bucket": STATE}
    while True:
        r = owner.list_object_versions(**kw)
        old = [{"Key": v["Key"], "VersionId": v["VersionId"]} for v in r.get("Versions", []) if not v.get("IsLatest")]
        old += [{"Key": m["Key"], "VersionId": m["VersionId"]} for m in r.get("DeleteMarkers", []) if not m.get("IsLatest")]
        for i in range(0, len(old), 1000):
            owner.delete_objects(Bucket=STATE, Delete={"Objects": old[i:i + 1000], "Quiet": True})
        if not r.get("IsTruncated"):
            return
        kw["KeyMarker"] = r.get("NextKeyMarker")
        if r.get("NextVersionIdMarker"):
            kw["VersionIdMarker"] = r["NextVersionIdMarker"]


def forget_missing(owner) -> int:
    """Stop tracking documents a fault deleted, so links doesn't keep fetching them after a reset."""
    with S.lock:
        tracked = list(S.docs)
    present: set[str] = set()
    for prefix in {k.rsplit("/", 1)[0] + "/" for k in tracked}:
        kw = {"Bucket": DOCS, "Prefix": prefix}
        while True:
            r = owner.list_objects_v2(**kw)
            present.update(o["Key"] for o in r.get("Contents", []))
            if not r.get("IsTruncated"):
                break
            kw["ContinuationToken"] = r["NextContinuationToken"]
    gone = [k for k in tracked if k not in present]
    with S.lock:
        for k in gone:
            S.docs.pop(k, None)
        for t, idx in S.tenant_index.items():
            S.tenant_index[t] = collections.deque((k for k in idx if k in S.docs), maxlen=idx.maxlen)
    return len(gone)


def abort_open_uploads(owner) -> int:
    n = 0
    for u in owner.list_multipart_uploads(Bucket=DOCS).get("Uploads", []):
        try:
            owner.abort_multipart_upload(Bucket=DOCS, Key=u["Key"], UploadId=u["UploadId"])
            n += 1
        except ClientError:
            pass
    return n


ARCHIVE_PER_TENANT = int(os.environ.get("DOCSHARE_ARCHIVE_PER_TENANT", "600"))


def seed_archive(owner) -> int:
    """Each tenant has an archive of older, small documents (docs/<tenant>/2025/...), so whole-bucket
    listings take several pages, as they would on a platform that has been running for a while."""
    added = 0
    with ThreadPoolExecutor(max_workers=16) as pool:
        for tenant in TENANTS:
            have = 0
            kw = {"Bucket": DOCS, "Prefix": f"docs/{tenant}/2025/"}
            while True:
                r = owner.list_objects_v2(**kw)
                have += r.get("KeyCount", 0)
                if not r.get("IsTruncated"):
                    break
                kw["ContinuationToken"] = r["NextContinuationToken"]
            missing = [i for i in range(have, ARCHIVE_PER_TENANT)]
            list(pool.map(lambda i: owner.put_object(Bucket=DOCS, Key=f"docs/{tenant}/2025/{(i % 12) + 1:02d}/archive-{i:05d}.pdf", Body=body_for(1500),
                                                     ContentType="application/pdf"), missing))
            added += len(missing)
    return added


def bootstrap() -> None:
    """Create the services' users and the buckets; apply the healthy configuration."""
    while True:
        try:
            for u in USERS:
                r = admin("PUT", "/admin/user", {"uid": f"docshare-{u}", "display-name": f"docshare {u}", "access-key": f"{PREFIX}{u.upper()}", "secret-key": SECRET})
                if r.status_code not in (200, 409):
                    raise RuntimeError(f"create user docshare-{u}: HTTP {r.status_code} {r.text[:200]}")
            owner = s3_client("retention")
            for b in (DOCS, STATE):
                try:
                    owner.create_bucket(Bucket=b)
                except ClientError as e:
                    if e.response["Error"]["Code"] not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                        raise
            steps: list[dict] = []
            if not apply_retention(owner, steps):
                raise RuntimeError(f"healthy configuration failed: {steps}")
            log.info("archive: %d documents added", seed_archive(owner))
            tap_faults("uploads", S.chaos["uploads"]["slowdown"])
            S.ready, S.setup_error = True, None
            log.info("docshare ready: buckets %s, %s", DOCS, STATE)
            return
        except Exception as e:
            S.setup_error = str(e)[:300]
            log.warning("bootstrap: %s (retrying)", e)
            time.sleep(5)


# ------------------------------------------------------------------ services

def body_for(n: int) -> bytes:
    line = b"%PDF-1.7 docshare document " + uuid.uuid4().hex.encode() + b"\n"
    return (line * (n // len(line) + 1))[:n]


class Uploads:
    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(max_workers=12, thread_name_prefix="uploads")
        self.client = s3_client("uploads", 5, 24)
        self.retries = 5

    def run(self) -> None:
        while True:
            rate = float(S.chaos["uploads"]["rate"])
            if not S.ready or rate <= 0:
                time.sleep(0.5)
                continue
            if int(S.chaos["uploads"]["retries"]) != self.retries:
                self.retries = int(S.chaos["uploads"]["retries"])
                self.client = s3_client("uploads", self.retries, 24)
            self.pool.submit(self.one)
            time.sleep(random.expovariate(rate))

    def one(self) -> None:
        s3 = self.client
        tenant = random.choice(TENANTS)
        doc = uuid.uuid4().hex[:16]
        now = time.gmtime()
        key = f"docs/{tenant}/{now.tm_year}/{now.tm_mon:02d}/{doc}.pdf"
        large = random.random() < 1 / 60
        size = 6 * MIB if large else random.randint(2_000, 40_000)
        try:
            s3.put_object(Bucket=DOCS, Key=f"tmp/{doc}.json", Body=json.dumps({"tenant": tenant, "key": key, "size": size}).encode())
            if large:
                self.multipart(s3, key, size)
            else:
                s3.put_object(Bucket=DOCS, Key=key, Body=body_for(size), ContentType="application/pdf")
            S.ok("uploads", "upload")
        except Exception as e:
            S.fail("uploads", "upload", e)
            return
        with S.lock:
            S.docs[key] = (time.time(), size)
            S.tenant_index[tenant].append(key)
            idx = list(S.tenant_index[tenant])
        try:
            S.thumbs.put_nowait(key)
        except queue.Full:
            pass
        try:
            s3.put_object(Bucket=STATE, Key=f"index/{tenant}.json", Body=json.dumps({"tenant": tenant, "updated": time.time(), "recent": idx}).encode(),
                          ContentType="application/json")
            S.ok("uploads", "index")
        except Exception as e:
            S.fail("uploads", "index", e)

    def multipart(self, s3, key: str, size: int) -> None:
        mpu = s3.create_multipart_upload(Bucket=DOCS, Key=key, ContentType="application/pdf")
        uid = mpu["UploadId"]
        parts = []
        try:
            data = body_for(size)
            for i, off in enumerate(range(0, size, 5 * MIB)):
                r = s3.upload_part(Bucket=DOCS, Key=key, UploadId=uid, PartNumber=i + 1, Body=data[off:off + 5 * MIB])
                parts.append({"PartNumber": i + 1, "ETag": r["ETag"]})
            if S.chaos["uploads"]["orphan_parts"]:
                # The new upload path times out before completing, and nobody aborts.
                raise TimeoutError("complete_multipart_upload timed out")
            s3.complete_multipart_upload(Bucket=DOCS, Key=key, UploadId=uid, MultipartUpload={"Parts": parts})
        except Exception:
            if not S.chaos["uploads"]["orphan_parts"]:
                try:
                    s3.abort_multipart_upload(Bucket=DOCS, Key=key, UploadId=uid)
                except ClientError:
                    pass
            raise


class Thumbnailer:
    def __init__(self) -> None:
        self.client = s3_client("thumbnailer", 3, 8)

    def run(self) -> None:
        while True:
            key = S.thumbs.get()
            if not S.ready:
                time.sleep(1)
                continue
            try:
                body = self.client.get_object(Bucket=DOCS, Key=key)["Body"].read()
                preview = key.replace("docs/", "previews/", 1).rsplit(".", 1)[0] + ".png"
                self.client.put_object(Bucket=DOCS, Key=preview, Body=b"\x89PNG preview " + body[:512], ContentType="image/png")
                S.ok("thumbnailer", "thumbnail")
            except ClientError as e:
                S.fail("thumbnailer", "thumbnail", e)
                code = e.response.get("Error", {}).get("Code")
                # A deleted document also answers AccessDenied (no ListBucket), so retry only
                # documents still tracked: retention and a reset forget the deleted ones.
                if code in ("AccessDenied", "SlowDown", "ServiceUnavailable") and key in S.docs and S.thumbs.qsize() < 15000:
                    S.thumbs.put(key)  # try again later: the preview is still owed
                    time.sleep(0.2)
            except Exception as e:
                S.fail("thumbnailer", "thumbnail", e)


class Reports:
    def __init__(self) -> None:
        self.client = s3_client("reports", 3, 4)

    def run(self) -> None:
        while True:
            if S.ready:
                self.cycle()
            time.sleep(30)

    def cycle(self) -> None:
        t0 = time.time()
        totals, pages = {}, 0
        try:
            for tenant in TENANTS:
                prefix = "" if S.chaos["reports"]["list_everything"] else f"docs/{tenant}/"
                kw = {"Bucket": DOCS, "Prefix": prefix}
                n = size = 0
                while True:
                    r = self.client.list_objects_v2(**kw)
                    pages += 1
                    for o in r.get("Contents", []):
                        if o["Key"].startswith(f"docs/{tenant}/"):
                            n += 1
                            size += o["Size"]
                    if not r.get("IsTruncated"):
                        break
                    kw["ContinuationToken"] = r["NextContinuationToken"]
                totals[tenant] = {"documents": n, "bytes": size}
            S.ok("reports", "report")
        except Exception as e:
            S.fail("reports", "report", e)
        S.report = {"t": time.time(), "seconds": round(time.time() - t0, 2), "listing_requests": pages, "tenants": totals}


class Links:
    def __init__(self) -> None:
        self.client = s3_client("links", 3, 8)
        self.http = httpx.Client(timeout=15)

    def run(self) -> None:
        while True:
            time.sleep(random.expovariate(3.0))
            if not S.ready:
                continue
            with S.lock:
                cutoff = time.time() - 30
                old = [k for k, (t, sz) in list(S.docs.items())[-3000:] if t < cutoff and sz < MIB]
            if not old:
                continue
            key = random.choice(old)
            url = self.client.generate_presigned_url("get_object", Params={"Bucket": DOCS, "Key": key}, ExpiresIn=300)
            try:
                r = self.http.get(url)
            except httpx.HTTPError as e:
                S.fail("links", "download", e)
                continue
            if r.status_code == 200:
                S.ok("links", "download")
            else:
                S.counts["links"][f"download_{r.status_code}"] += 1
                S.errors["links"] = f"download: HTTP {r.status_code}"
                if r.status_code == 404:
                    with S.lock:
                        S.docs.pop(key, None)  # gone: stop handing out links to it


class Retention:
    def __init__(self) -> None:
        self.client = s3_client("retention", 5, 8)

    def run(self) -> None:
        while True:
            time.sleep(60)
            if not S.ready:
                continue
            cutoff = time.time() - RETAIN_S
            with S.lock:
                expired = [k for k, (t, _) in S.docs.items() if t < cutoff]
                for k in expired:
                    S.docs.pop(k, None)
            keys = expired + [k.replace("docs/", "previews/", 1).rsplit(".", 1)[0] + ".png" for k in expired]
            for i in range(0, len(keys), 1000):
                try:
                    self.client.delete_objects(Bucket=DOCS, Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True})
                    S.ok("retention", "delete")
                except Exception as e:
                    S.fail("retention", "delete", e)


SVC = {"uploads": Uploads(), "thumbnailer": Thumbnailer(), "reports": Reports(), "links": Links(), "retention": Retention()}

# ------------------------------------------------------------------ the platform's contract

@contextlib.asynccontextmanager
async def lifespan(_app):
    threading.Thread(target=bootstrap, daemon=True).start()
    for name, svc in SVC.items():
        for _ in range(3 if name == "thumbnailer" else 1):
            threading.Thread(target=svc.run, daemon=True, name=name).start()
    yield


app = FastAPI(title="docshare", lifespan=lifespan)


def stats(svc: str) -> dict:
    now = time.time()
    rate = sum(1 for t in S.recent[svc] if t > now - 10) / 10
    changed = {k: v for k, v in S.chaos[svc].items() if v != DEFAULTS[svc].get(k)}
    out = {"role": svc, "rate_per_s": round(rate, 1), "counts": dict(S.counts[svc]), "chaos": changed, "last_error": S.errors[svc],
           "uptime_s": round(now - S.started), "ready": S.ready, "active": bool(changed) and set(changed) != {"rate"}}
    if S.setup_error:
        out["setup_error"] = S.setup_error
    if svc == "thumbnailer":
        out["backlog"] = S.thumbs.qsize()
    if svc == "reports" and S.report:
        out["last_report"] = {k: S.report[k] for k in ("seconds", "listing_requests")}
    if svc == "uploads":
        out["documents_tracked"] = len(S.docs)
    return out


def known(svc: str) -> str:
    if svc not in SVC:
        raise HTTPException(404, f"no service {svc}")
    return svc


@app.get("/svc/{svc}/_stats")
def get_stats(svc: str) -> dict:
    return stats(known(svc))


@app.post("/svc/{svc}/_chaos")
def chaos(svc: str, body: dict) -> dict:
    known(svc)
    steps: list[dict] = []
    owner = SVC["retention"].client
    if body.get("reset"):
        rate = S.chaos[svc].get("rate")
        S.chaos[svc] = dict(DEFAULTS[svc])
        if rate is not None:
            S.chaos[svc]["rate"] = rate  # traffic is the load generator's, not a fault
        if svc == "retention":
            apply_retention(owner, steps)
            try:
                steps.append({"step": "forget deleted documents", "ok": True, "forgotten": forget_missing(owner)})
            except Exception as e:
                steps.append({"step": "forget deleted documents", "ok": False, "error": str(e)[:200]})
            try:
                steps.append({"step": "archive", "ok": True, "added": seed_archive(owner)})
            except Exception as e:
                steps.append({"step": "archive", "ok": False, "error": str(e)[:200]})
        if svc == "uploads":
            tap_faults("uploads", DEFAULTS["uploads"]["slowdown"])
            try:
                steps.append({"step": "abort open uploads", "ok": True, "aborted": abort_open_uploads(owner)})
            except Exception as e:
                steps.append({"step": "abort open uploads", "ok": False, "error": str(e)[:200]})
        if svc == "thumbnailer":
            steps.append({"step": "thumbnailer", "ok": True})
        out = stats(svc)
        out["steps"] = steps
        out["ok"] = all(s["ok"] for s in steps)
        return out
    for k, v in body.items():
        if k in DEFAULTS[svc]:
            S.chaos[svc][k] = v
    if svc == "retention":
        apply_retention(owner, steps)
    if svc == "uploads" and "slowdown" in body:
        tap_faults("uploads", float(body["slowdown"]))
    out = stats(svc)
    out["steps"] = steps
    return out


@app.post("/svc/{svc}/_load")
def load(svc: str, body: dict) -> dict:
    if svc != "uploads":
        raise HTTPException(400, "only uploads generates load")
    S.chaos["uploads"]["rate"] = max(0.0, min(float(body.get("rps", DEFAULTS["uploads"]["rate"])), 10.0))
    return stats("uploads")


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    out = ["# HELP docshare_operations_total Application operations per service and outcome.", "# TYPE docshare_operations_total counter"]
    for svc, c in S.counts.items():
        for k, n in sorted(c.items()):
            op, _, result = k.rpartition("_")
            out.append(f'docshare_operations_total{{service="{svc}",op="{op}",result="{result}"}} {n}')
    out += ["# HELP docshare_thumbnail_backlog Documents waiting for a preview.", "# TYPE docshare_thumbnail_backlog gauge", f"docshare_thumbnail_backlog {S.thumbs.qsize()}"]
    if S.report:
        out += ["# HELP docshare_report_seconds How long the last report took.", "# TYPE docshare_report_seconds gauge", f"docshare_report_seconds {S.report['seconds']}",
                "# HELP docshare_report_listing_requests Listing requests the last report made.", "# TYPE docshare_report_listing_requests gauge",
                f"docshare_report_listing_requests {S.report['listing_requests']}"]
    out += ["# HELP docshare_upload_rate Uploads the load generator starts per second.", "# TYPE docshare_upload_rate gauge", f"docshare_upload_rate {S.chaos['uploads']['rate']}"]
    return "\n".join(out) + "\n"


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": S.ready, "setup_error": S.setup_error}




if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), log_level="warning")
