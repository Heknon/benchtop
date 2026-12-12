"""The life of one code run against the real object store.

1. setup: RGW users for the run (owner, and a peer or an IAM account when the
   lesson asks), buckets ``run-<id>-<name>`` with the lesson's configuration
   and seeded objects; the run's keys are registered with the request tap.
2. during: the program runs with boto3 pointed at the tap, so every request it
   makes is recorded against the run.
3. collect: checks read the store directly as the owner. Lifecycle lessons poll
   until the checks pass or ``s3.wait_days`` lab days have gone by.
4. cleanup: buckets and users are purged after a grace period, so the learner
   can still look at what their program left.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .admin import AdminError, RGWAdmin
from .store import Identity, Run, Store
from .tap import Tap

log = logging.getLogger("benchtop.s3.runs")

KEEP_S = 600  # buckets and users outlive the run this long
ORPHAN_S = 3600
AWS_CONFIG = "[default]\ns3 =\n    addressing_style = path\n    signature_version = s3v4\n"
RUN_USER = re.compile(r"^run-?([0-9a-f]{10})")
POOL = ThreadPoolExecutor(max_workers=48, thread_name_prefix="s3-engine")


def client(endpoint: str, ak: str, sk: str, service: str = "s3", retries: int = 3):
    cfg = Config(s3={"addressing_style": "path"}, retries={"max_attempts": retries, "mode": "standard"}, connect_timeout=5, read_timeout=60,
                 max_pool_connections=48, signature_version="s3v4" if service == "s3" else None)
    return boto3.client(service, endpoint_url=endpoint, aws_access_key_id=ak, aws_secret_access_key=sk, region_name="us-east-1", config=cfg)


async def blocking(fn, *a, **kw):
    return await asyncio.get_running_loop().run_in_executor(POOL, lambda: fn(*a, **kw))


def body_bytes(spec: dict, key: str, i: int = 0) -> bytes:
    """Bytes for a seeded object: literal ``body``, ``json``, or ``size`` deterministic random bytes."""
    if "json" in spec:
        return json.dumps(fill(spec["json"], i, spec)).encode()
    if "body" in spec:
        return str(fill(spec["body"], i, spec)).encode()
    size = int(spec.get("size", 0))
    if size <= 0:
        return b""
    seed = int(hashlib.sha256(f"{spec.get('seed', '')}:{key}".encode()).hexdigest()[:12], 16)
    rnd = random.Random(seed)
    if spec.get("text"):
        line = (f"{key},{seed}\n" * 4).encode()
        return (line * (size // len(line) + 1))[:size]
    return rnd.randbytes(size)


def fill(v: Any, i: int, spec: dict) -> Any:
    """Template strings: ``{i}`` (0-based), ``{n}`` (1-based), ``{i:04d}``, and each name in ``vars``
    (a list, picked by ``i % len``)."""
    if isinstance(v, str):
        vars_ = {k: (x[i % len(x)] if isinstance(x, list) else x) for k, x in (spec.get("vars") or {}).items()}
        try:
            return v.format(i=i, n=i + 1, **vars_) if "{" in v else v
        except (KeyError, ValueError, IndexError):
            return v
    if isinstance(v, dict):
        return {k: fill(x, i, spec) for k, x in v.items()}
    if isinstance(v, list):
        return [fill(x, i, spec) for x in v]
    return v


class Lifecycle:
    def __init__(self, admin: RGWAdmin, tap: Tap, store: Store, s):
        self.admin = admin
        self.tap = tap
        self.store = store
        self.s = s  # S3Settings

    # ------------------------------------------------------------ clients
    def s3(self, run: Run, who: str = "owner", retries: int = 3):
        ident = run.identities[who]
        return client(self.s.rgw_url, ident.access_key, ident.secret_key, retries=retries)

    def iam(self, run: Run):
        ident = run.identities["owner"]
        return client(self.s.rgw_url, ident.access_key, ident.secret_key, service="iam")

    def anonymous(self):
        from botocore import UNSIGNED

        return boto3.client("s3", endpoint_url=self.s.rgw_url, region_name="us-east-1", config=Config(signature_version=UNSIGNED, s3={"addressing_style": "path"}, retries={"max_attempts": 1}))

    # ------------------------------------------------------------ setup
    async def new_identity(self, run: Run, name: str, uid: str, account_id: str | None = None, account_root: bool = False) -> Identity:
        ak = f"RUN{run.id.upper()}{name.upper()[:6]}{secrets.token_hex(2).upper()}"
        sk = secrets.token_urlsafe(30)
        # Account users may not have spaces in their display name (RGW answers 400 InvalidArgument).
        await self.admin.create_user(uid, f"benchtop-run-{run.id}-{name}", ak, sk, account_id=account_id, account_root=account_root)
        ident = Identity(name=name, uid=uid, access_key=ak, secret_key=sk, account_id=account_id)
        run.identities[name] = ident
        self.tap.register(ak, run.id, name)
        return ident

    async def setup(self, run: Run, lesson) -> None:
        spec = lesson.meta.get("s3") or {}
        if spec.get("account"):
            acct = await self.admin.create_account(f"run-{run.id}")
            run.account_id = acct.get("id")
            # Account users' uids may not contain hyphens.
            await self.new_identity(run, "owner", f"run{run.id}root", account_id=run.account_id, account_root=True)
        else:
            await self.new_identity(run, "owner", f"run-{run.id}")
        for name in spec.get("identities") or []:
            await self.new_identity(run, name, f"run-{run.id}-{name}")
        if spec.get("iam_users"):
            await self.iam_users(run, spec["iam_users"])
        tap = spec.get("tap") or {}
        if tap:
            self.tap.set_faults(run.id, slowdown=tap.get("slowdown", 0), slowdown_over=tap.get("slowdown_over", 0), seed=int(tap.get("seed", 7)))
        buckets = spec.get("buckets")
        if buckets is None:
            buckets = [{"name": "data"}]
        for b in buckets:
            await self.make_bucket(run, b)
        if spec.get("pause_s"):
            await asyncio.sleep(float(spec["pause_s"]))

    async def iam_users(self, run: Run, names: list) -> None:
        iam = self.iam(run)
        for n in names:
            name = n if isinstance(n, str) else n["name"]
            await blocking(iam.create_user, UserName=name)
            key = (await blocking(iam.create_access_key, UserName=name))["AccessKey"]
            ident = Identity(name=name, uid=f"iam:{name}", access_key=key["AccessKeyId"], secret_key=key["SecretAccessKey"], account_id=run.account_id)
            run.identities[name] = ident
            self.tap.register(ident.access_key, run.id, name)
            if not isinstance(n, str) and n.get("policy"):
                await blocking(iam.put_user_policy, UserName=name, PolicyName=n.get("policy_name", "seeded"), PolicyDocument=self.template(run, n["policy"]))

    def arn(self, run: Run, name: str) -> str:
        ident = run.identities.get(name)
        if not ident:
            return ""
        if ident.uid.startswith("iam:"):
            return f"arn:aws:iam::{run.account_id}:user/{name}"
        if ident.account_id:
            return f"arn:aws:iam::{run.account_id}:root"
        return f"arn:aws:iam:::user/{ident.uid}"

    def template(self, run: Run, doc: Any) -> str:
        text = doc if isinstance(doc, str) else json.dumps(doc)
        subs = {"{owner}": self.arn(run, "owner"), "{account}": run.account_id or ""}
        for name in run.identities:
            subs["{" + name + "}"] = self.arn(run, name)
        for lname, real in run.buckets.items():
            subs["{bucket:" + lname + "}"] = real
        if run.buckets:
            subs["{bucket}"] = next(iter(run.buckets.values()))
        for k, v in subs.items():
            text = text.replace(k, v)
        return text

    async def make_bucket(self, run: Run, b: dict) -> None:
        lname = b["name"]
        real = f"{run.prefix}{lname}"
        run.buckets[lname] = real
        s3 = self.s3(run)
        kw: dict = {"Bucket": real}
        if b.get("object_lock"):
            kw["ObjectLockEnabledForBucket"] = True
        await blocking(s3.create_bucket, **kw)
        v = b.get("versioning")
        if v:
            await blocking(s3.put_bucket_versioning, Bucket=real, VersioningConfiguration={"Status": "Enabled" if v is True else v})
        if b.get("object_lock_config"):
            await blocking(s3.put_object_lock_configuration, Bucket=real, ObjectLockConfiguration=b["object_lock_config"])
        seeded = run.seeded.setdefault(lname, {"objects": {}, "uploads": []})
        objects = list(self.expand(b.get("objects") or []))
        await self.put_objects(s3, real, objects, seeded)
        for _ in range(int(b.get("rewrite", 0))):  # extra versions of every seeded object
            await self.put_objects(s3, real, [dict(o, body=f"{o['_body'].decode(errors='replace')}+rewrite") for o in objects], seeded, record=False)
        for up in b.get("uploads") or []:
            mpu = await blocking(s3.create_multipart_upload, Bucket=real, Key=up["key"])
            for p in range(int(up.get("parts", 1))):
                await blocking(s3.upload_part, Bucket=real, Key=up["key"], UploadId=mpu["UploadId"], PartNumber=p + 1, Body=b"\0" * int(up.get("part_size", 5 * 1024 * 1024)))
            seeded["uploads"].append({"key": up["key"], "upload_id": mpu["UploadId"]})
        for key in b.get("delete") or []:
            await blocking(s3.delete_object, Bucket=real, Key=key)
        if b.get("policy"):
            await blocking(s3.put_bucket_policy, Bucket=real, Policy=self.template(run, b["policy"]))
        if b.get("cors"):
            await blocking(s3.put_bucket_cors, Bucket=real, CORSConfiguration=b["cors"])
        if b.get("lifecycle"):
            await blocking(s3.put_bucket_lifecycle_configuration, Bucket=real, LifecycleConfiguration=json.loads(self.template(run, b["lifecycle"])))
        if b.get("public_access_block"):
            await blocking(s3.put_public_access_block, Bucket=real, PublicAccessBlockConfiguration=b["public_access_block"])
        if b.get("notification_topic"):
            pass  # topics are the program's to create

    def expand(self, objects: list[dict]):
        for o in objects:
            gen = o.get("generate")
            if gen:
                for i in range(int(gen.get("count", 1))):
                    key = fill(gen["key"], i, gen)
                    yield self.obj(dict(gen, key=key), key, i)
            else:
                for v in range(int(o.get("versions", 1))):
                    spec = dict(o)
                    if v and "body" in o:
                        spec["body"] = f"{o['body']} (v{v + 1})"
                    yield self.obj(spec, o["key"], 0)

    def obj(self, spec: dict, key: str, i: int) -> dict:
        out = {"key": key, "_body": body_bytes(spec, key, i)}
        for k in ("content_type", "metadata", "tags", "storage_class", "cache_control", "content_disposition", "sse", "retain_s", "legal_hold"):
            if k in spec:
                out[k] = fill(spec[k], i, spec)
        return out

    async def put_objects(self, s3, bucket: str, objects: list[dict], seeded: dict, record: bool = True) -> None:
        def put(o: dict) -> tuple[str, str | None]:
            kw: dict = {"Bucket": bucket, "Key": o["key"], "Body": o["_body"]}
            if o.get("content_type"):
                kw["ContentType"] = o["content_type"]
            if o.get("metadata"):
                kw["Metadata"] = {k: str(v) for k, v in o["metadata"].items()}
            if o.get("tags"):
                kw["Tagging"] = "&".join(f"{k}={v}" for k, v in o["tags"].items())
            if o.get("storage_class"):
                kw["StorageClass"] = o["storage_class"]
            if o.get("cache_control"):
                kw["CacheControl"] = o["cache_control"]
            if o.get("sse") == "aws:kms":
                kw |= {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "lab-key"}
            if o.get("retain_s"):
                from datetime import datetime, timedelta, timezone

                kw |= {"ObjectLockMode": "GOVERNANCE", "ObjectLockRetainUntilDate": datetime.now(timezone.utc) + timedelta(seconds=int(o["retain_s"]))}
            if o.get("legal_hold"):
                kw["ObjectLockLegalHoldStatus"] = "ON"
            r = s3.put_object(**kw)
            return o["key"], r.get("VersionId")

        loop = asyncio.get_running_loop()
        results = await asyncio.gather(*(loop.run_in_executor(POOL, put, o) for o in objects)) if len(objects) > 1 else [put(o) for o in objects]
        if record:
            for key, vid in results:
                seeded["objects"].setdefault(key, []).append(vid)

    # ------------------------------------------------------------ environment
    def env(self, run: Run, lesson) -> dict[str, str]:
        spec = lesson.meta.get("s3") or {}
        owner = run.identities.get("owner")
        env = {
            "AWS_ENDPOINT_URL": self.s.runner_endpoint,
            "AWS_ACCESS_KEY_ID": owner.access_key if owner else "<access-key>",
            "AWS_SECRET_ACCESS_KEY": owner.secret_key if owner else "<secret-key>",
            "AWS_DEFAULT_REGION": "us-east-1",
            "AWS_CONFIG_FILE": "aws_config",
            "AWS_EC2_METADATA_DISABLED": "true",
            "BUCKET_PREFIX": run.prefix,
            "PYTHONUNBUFFERED": "1",
            # The runner's memory limit counts address space; glibc reserves an arena per
            # thread, so without this a program can't start more than about 12 threads.
            "MALLOC_ARENA_MAX": "2",
        }
        names = [b["name"] for b in (spec.get("buckets") if spec.get("buckets") is not None else [{"name": "data"}])]
        for i, name in enumerate(names):
            real = run.buckets.get(name, f"{run.prefix}{name}")
            env[f"BUCKET_{re.sub(r'[^A-Z0-9]', '_', name.upper())}"] = real
            if i == 0:
                env["BUCKET"] = real
        for name, ident in run.identities.items():
            if name == "owner":
                continue
            p = re.sub(r"[^A-Z0-9]", "_", name.upper())
            env[f"{p}_ACCESS_KEY_ID"] = ident.access_key
            env[f"{p}_SECRET_ACCESS_KEY"] = ident.secret_key
            env[f"{p}_ARN"] = self.arn(run, name)
        for name in (spec.get("identities") or []) + [n if isinstance(n, str) else n["name"] for n in spec.get("iam_users") or []]:
            p = re.sub(r"[^A-Z0-9]", "_", name.upper())
            env.setdefault(f"{p}_ACCESS_KEY_ID", "<access-key>")
            env.setdefault(f"{p}_SECRET_ACCESS_KEY", "<secret-key>")
            env.setdefault(f"{p}_ARN", f"arn:aws:iam:::user/{run.prefix}{name}")
        if owner:
            env["OWNER_ARN"] = self.arn(run, "owner")
        if run.account_id or spec.get("account"):
            env["ACCOUNT_ID"] = run.account_id or "<account-id>"
        if spec.get("webhook"):
            env["WEBHOOK_URL"] = f"{self.s.sink_base}/s3sink/{run.id}"
        env |= {k: str(v) for k, v in ((lesson.meta.get("runtime") or {}).get("env") or {}).items()}
        return env

    # ------------------------------------------------------------ after the run
    async def snapshot(self, run: Run) -> dict:
        """What the run's buckets hold now, for the UI (not for grading)."""
        out = {}
        s3 = self.s3(run)
        names = dict(run.buckets)
        try:
            listed = await blocking(s3.list_buckets)
            for b in listed.get("Buckets", []):
                if b["Name"].startswith(run.prefix) and b["Name"] not in names.values():
                    names[b["Name"][len(run.prefix):]] = b["Name"]
        except ClientError:
            pass
        for lname, real in names.items():
            try:
                r = await blocking(s3.list_object_versions, Bucket=real, MaxKeys=200)
                ups = await blocking(s3.list_multipart_uploads, Bucket=real)
            except ClientError as e:
                out[lname] = {"bucket": real, "error": e.response["Error"]["Code"]}
                continue
            objs = [{"key": v["Key"], "size": v["Size"], "class": v.get("StorageClass", "STANDARD"), "version": v.get("VersionId"), "latest": v.get("IsLatest", True)} for v in r.get("Versions", [])]
            markers = [{"key": m["Key"], "version": m.get("VersionId"), "latest": m.get("IsLatest")} for m in r.get("DeleteMarkers", [])]
            out[lname] = {"bucket": real, "objects": objs, "delete_markers": markers, "truncated": r.get("IsTruncated", False),
                          "uploads": [{"key": u["Key"], "initiated": str(u.get("Initiated"))} for u in ups.get("Uploads", [])]}
        return out

    # ------------------------------------------------------------ cleanup
    async def purge_run(self, run_id: str, run: Run | None = None) -> None:
        self.tap.unregister_run(run_id)
        prefix = f"run-{run_id}-"
        try:
            buckets = await self.admin.call("GET", "/admin/bucket")
        except AdminError:
            buckets = []
        for name in [b for b in buckets if isinstance(b, str) and b.startswith(prefix)]:
            try:
                await self.admin.call("DELETE", "/admin/bucket", {"bucket": name, "purge-objects": "true", "bypass-gc": "true"}, ok=(200, 404))
            except Exception as e:
                log.warning("could not delete bucket %s: %s", name, e)
        if run and "owner" in run.identities:
            try:  # topics live in one namespace per tenant: the lab names them after the run's buckets
                o = run.identities["owner"]
                sns = client(self.s.rgw_url, o.access_key, o.secret_key, service="sns")
                for t in (await blocking(sns.list_topics)).get("Topics", []):
                    if prefix in t["TopicArn"]:
                        await blocking(sns.delete_topic, TopicArn=t["TopicArn"])
            except Exception as e:
                log.warning("could not delete topics of %s: %s", run_id, e)
        if run and run.account_id:
            try:
                iam = self.iam(run)
                for u in (await blocking(iam.list_users)).get("Users", []):
                    n = u["UserName"]
                    for k in (await blocking(iam.list_access_keys, UserName=n)).get("AccessKeyMetadata", []):
                        await blocking(iam.delete_access_key, UserName=n, AccessKeyId=k["AccessKeyId"])
                    for p in (await blocking(iam.list_user_policies, UserName=n)).get("PolicyNames", []):
                        await blocking(iam.delete_user_policy, UserName=n, PolicyName=p)
                    await blocking(iam.delete_user, UserName=n)
            except Exception as e:
                log.warning("could not delete IAM users of %s: %s", run_id, e)
        try:
            users = await self.admin.list_users()
        except AdminError:
            users = []
        for uid in [u for u in users if RUN_USER.match(u) and RUN_USER.match(u).group(1) == run_id]:
            try:
                await self.admin.delete_user(uid)
            except Exception as e:
                log.warning("could not delete user %s: %s", uid, e)
        if run and run.account_id:
            try:
                await self.admin.delete_account(run.account_id)
            except Exception as e:
                log.warning("could not delete account %s: %s", run.account_id, e)

    async def sweep(self) -> None:
        """Purge runs past their grace period, and users no live run owns (left by a restart)."""
        await asyncio.sleep(5)
        while True:
            try:
                now = time.time()
                for run in list(self.store.runs.values()):
                    if run.status in ("done", "error") and not getattr(run, "purged", False) and now - (run.ended_at or run.created) > self.s.keep_s:
                        run.purged = True  # type: ignore[attr-defined]
                        await self.purge_run(run.id, run)
                users = await self.admin.list_users()
                for uid in users:
                    m = RUN_USER.match(uid)
                    if m and m.group(1) not in self.store.runs:
                        await self.purge_run(m.group(1))
            except Exception as e:  # never let the sweeper die
                log.warning("s3 sweep: %s", e)
            await asyncio.sleep(min(120, max(20, self.s.keep_s / 3)))
