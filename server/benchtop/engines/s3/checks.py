"""Checks for S3 lessons: they grade what the store holds and what it does.

Every check observes behaviour: objects and versions as the owner reads them,
access attempts made as another identity, a printed presigned URL fetched by
the checker, the requests the program made (from the tap). None reads the
learner's source. Messages say what was observed, never the answer.

Checks are async (they make requests); ``evaluate`` runs them in order.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import re
import time
import urllib.parse
from typing import Any, Awaitable, Callable

import httpx
from botocore.exceptions import ClientError

from .admin import usage_of
from .runs import blocking
from .tap import peak_concurrency

PASS, FAIL, PENDING = "pass", "fail", "pending"
DEFERRED = {"query", "answer", "backend"}
#: Checks that may change as lifecycle runs: collect polls until they pass.
SLOW = {"objects", "versions", "uploads", "stats"}


def result(check: dict, status: str, detail: str = "") -> dict:
    return {"id": check.get("id"), "title": check.get("title"), "type": check.get("type"), "status": status, "detail": detail}


def hint(check: dict) -> str:
    return (" " + check["hint"]) if check.get("hint") else ""


def _fmt(items: list[str], limit: int = 5) -> str:
    items = list(dict.fromkeys(items))
    shown = ", ".join(f"`{i}`" for i in items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def _match(actual: Any, expected: Any) -> bool:
    if expected == "*":
        return actual is not None
    if isinstance(expected, dict):
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return False
        a = float(actual)
        return all({"gt": a > v, "gte": a >= v, "min": a >= v, "lt": a < v, "lte": a <= v, "max": a <= v, "eq": a == v}.get(op, True) for op, v in expected.items())
    if isinstance(expected, str) and expected.startswith("~"):
        return re.search(expected[1:], str(actual)) is not None
    if isinstance(expected, bool) or isinstance(actual, bool):
        return str(actual).lower() == str(expected).lower()
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and float(actual) == float(expected)
    return str(actual) == str(expected)


def _count(n: int, spec: Any, default_min: int = 1) -> tuple[bool, str]:
    if spec is None:
        spec = {"min": default_min}
    if isinstance(spec, int):
        spec = {"min": spec, "max": spec}
    lo, hi = spec.get("min", 0), spec.get("max")
    if n < lo:
        return False, (f"exactly {lo}" if hi == lo else f"at least {lo}")
    if hi is not None and n > hi:
        return False, (f"exactly {hi}" if hi == lo else f"at most {hi}")
    return True, ""



# The shared runtime grades quiz queries with the engine's checks module and calls these names.
_value_matches = _match
_count_ok = _count


def _bound(spec: Any) -> str:
    if isinstance(spec, dict):
        words = {"gt": "more than", "gte": "at least", "lt": "less than", "lte": "at most", "eq": "exactly", "min": "at least", "max": "at most"}
        return " and ".join(f"{words.get(k, k)} {v:,}" if isinstance(v, (int, float)) else f"{words.get(k, k)} {v}" for k, v in spec.items())
    return str(spec)


def _subset(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and _subset(actual[k], v) for k, v in expected.items())
    return _match(actual, expected)


def _code(e: ClientError) -> str:
    return e.response.get("Error", {}).get("Code") or str(e.response.get("ResponseMetadata", {}).get("HTTPStatusCode"))


def bucket_of(check: dict, run) -> str:
    name = check.get("bucket")
    if not name:
        return next(iter(run.buckets.values()), f"{run.prefix}data")
    return run.buckets.get(name, name if name.startswith(run.prefix) else f"{run.prefix}{name}")


def short(run, bucket: str) -> str:
    return bucket[len(run.prefix):] if bucket.startswith(run.prefix) else bucket


# ------------------------------------------------------------------ store reads

async def list_all(s3, bucket: str, prefix: str = "", limit: int = 20000) -> list[dict]:
    def go() -> list[dict]:
        out: list[dict] = []
        kw = {"Bucket": bucket, "Prefix": prefix}
        while True:
            r = s3.list_objects_v2(**kw)
            out += r.get("Contents", [])
            if not r.get("IsTruncated") or len(out) >= limit:
                return out
            kw["ContinuationToken"] = r["NextContinuationToken"]
    return await blocking(go)


async def list_versions(s3, bucket: str, prefix: str = "") -> tuple[list[dict], list[dict]]:
    def go():
        vs, ms = [], []
        kw = {"Bucket": bucket, "Prefix": prefix}
        while True:
            r = s3.list_object_versions(**kw)
            vs += r.get("Versions", [])
            ms += r.get("DeleteMarkers", [])
            if not r.get("IsTruncated"):
                return vs, ms
            kw["KeyMarker"] = r.get("NextKeyMarker")
            if r.get("NextVersionIdMarker"):
                kw["VersionIdMarker"] = r["NextVersionIdMarker"]
    return await blocking(go)


# ------------------------------------------------------------------ checks

Check = Callable[[dict, Any, dict], Awaitable[dict]]
CHECKS: dict[str, Check] = {}


def check(name: str):
    def deco(fn: Check) -> Check:
        CHECKS[name] = fn
        return fn
    return deco


@check("objects")
async def objects(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    s3 = lc.s3(run)
    bucket = bucket_of(c, run)
    prefix = c.get("prefix", "")
    where = c.get("where") or {}
    try:
        objs = await list_all(s3, bucket, prefix)
    except ClientError as e:
        return result(c, FAIL, f"Could not list `{short(run, bucket)}`: {_code(e)}." + hint(c))
    keys = [o["Key"] for o in objs]
    place = f"`{short(run, bucket)}/{prefix}`" if prefix else f"`{short(run, bucket)}`"

    async def why_not(o: dict) -> str | None:
        """None when the object matches ``where``, else what differs."""
        k = o["Key"]
        if "key_regex" in where and not re.search(where["key_regex"], k):
            return f"`{k}` does not match the expected key pattern"
        if "size" in where and not _match(o["Size"], where["size"]):
            return f"`{k}` is {o['Size']:,} bytes, expected {_bound(where['size'])}"
        if "storage_class" in where and o.get("StorageClass", "STANDARD") != where["storage_class"]:
            return f"`{k}` is in storage class {o.get('StorageClass', 'STANDARD')}, expected {where['storage_class']}"
        if any(x in where for x in ("content_type", "metadata", "cache_control", "sse", "content_disposition")):
            try:
                h = await blocking(s3.head_object, Bucket=bucket, Key=k)
            except ClientError as e:
                return f"HEAD `{k}` failed: {_code(e)}"
            if "content_type" in where and not _match(h.get("ContentType"), where["content_type"]):
                return f"`{k}` has Content-Type `{h.get('ContentType')}`, expected `{where['content_type']}`"
            if "cache_control" in where and not _match(h.get("CacheControl"), where["cache_control"]):
                return f"`{k}` has Cache-Control `{h.get('CacheControl')}`, expected `{where['cache_control']}`"
            if "content_disposition" in where and not _match(h.get("ContentDisposition"), where["content_disposition"]):
                return f"`{k}` has Content-Disposition `{h.get('ContentDisposition')}`"
            if "sse" in where and not _match(h.get("ServerSideEncryption"), where["sse"]):
                return f"`{k}` is stored with server-side encryption `{h.get('ServerSideEncryption')}`, expected `{where['sse']}`"
            if "metadata" in where:
                md = h.get("Metadata") or {}
                for mk, mv in where["metadata"].items():
                    if mk not in md:
                        have = ", ".join(f"`{x}`" for x in md) or "none"
                        return f"`{k}` has no user metadata `{mk}` (it has: {have})"
                    if not _match(md[mk], mv):
                        return f"`{k}` has metadata {mk}=`{md[mk]}`, which is not what was expected"
        if "tags" in where:
            try:
                t = await blocking(s3.get_object_tagging, Bucket=bucket, Key=k)
            except ClientError as e:
                return f"reading tags of `{k}` failed: {_code(e)}"
            tags = {x["Key"]: x["Value"] for x in t.get("TagSet", [])}
            if not _subset(tags, where["tags"]):
                return f"`{k}` has tags {tags or '{}'}"
        if any(x in where for x in ("body", "body_contains", "body_json", "body_lines")):
            try:
                body = await blocking(lambda: s3.get_object(Bucket=bucket, Key=k)["Body"].read())
            except ClientError as e:
                return f"GET `{k}` failed: {_code(e)}"
            text = body.decode("utf-8", errors="replace")
            if "body" in where and text != str(where["body"]):
                return f"`{k}` holds {text[:60]!r}, not the expected content"
            if "body_contains" in where and str(where["body_contains"]) not in text:
                return f"`{k}` does not contain {where['body_contains']!r}"
            if "body_lines" in where and not _match(len(text.splitlines()), where["body_lines"]):
                return f"`{k}` has {len(text.splitlines()):,} lines, expected {_bound(where['body_lines'])}"
            if "body_json" in where:
                try:
                    j = json.loads(text)
                except ValueError:
                    return f"`{k}` is not JSON (starts {text[:40]!r})"
                if not _subset(j, where["body_json"]):
                    return f"`{k}` holds JSON {text[:120]}, which lacks the expected fields"
        return None

    for k in c.get("absent") or []:
        if k in keys or (k.endswith("/") and any(x.startswith(k) for x in keys)):
            return result(c, FAIL, f"`{k}` is still in `{short(run, bucket)}`." + hint(c))
    want = c.get("keys")
    if want:
        missing = [k for k in want if k not in keys]
        if missing:
            near = difflib.get_close_matches(missing[0], keys, n=1, cutoff=0.6)
            return result(c, FAIL, f"{place} has no {_fmt(missing)}." + (f" There is a `{near[0]}`; keys are exact, including case and slashes." if near else "") + hint(c))
        for o in objs:
            if o["Key"] in want:
                bad = await why_not(o)
                if bad:
                    return result(c, FAIL, bad[0].upper() + bad[1:] + "." + hint(c))
    if where and c.get("all"):
        for o in objs[:300]:
            bad = await why_not(o)
            if bad:
                return result(c, FAIL, bad[0].upper() + bad[1:] + "." + hint(c))
    if "count" in c:
        matching = objs
        if where and not c.get("all"):
            matching = [o for o in objs[:2000] if not await why_not(o)]
        ok, need = _count(len(matching), c["count"], 1)
        if not ok:
            what = "matching objects" if where and not c.get("all") else "objects"
            extra = f" Still there: {_fmt([o['Key'] for o in matching], 4)}." if matching and len(matching) > (c["count"] if isinstance(c["count"], int) else c["count"].get("max", 10**9)) else ""
            return result(c, FAIL, f"{place} holds {len(matching):,} {what}; expected {need}.{extra}" + hint(c))
    n = len(objs)
    return result(c, PASS, c.get("pass") or f"{place}: {n:,} object{'s' if n != 1 else ''} as expected.")


@check("versions")
async def versions(c: dict, run, ctx: dict) -> dict:
    s3 = ctx["lc"].s3(run)
    bucket = bucket_of(c, run)
    key = c.get("key")
    prefix = key if key else c.get("prefix", "")
    try:
        vs, ms = await list_versions(s3, bucket, prefix)
    except ClientError as e:
        return result(c, FAIL, f"Could not list versions in `{short(run, bucket)}`: {_code(e)}." + hint(c))
    if key:
        vs = [v for v in vs if v["Key"] == key]
        ms = [m for m in ms if m["Key"] == key]
    what = f"`{key}`" if key else (f"`{prefix}`" if prefix else f"`{short(run, bucket)}`")
    if "versions" in c:
        ok, need = _count(len(vs), c["versions"], 1)
        if not ok:
            return result(c, FAIL, f"{what} has {len(vs)} stored version{'s' if len(vs) != 1 else ''}; expected {need}." + hint(c))
    if "noncurrent" in c:
        nc = [v for v in vs if not v.get("IsLatest")]
        ok, need = _count(len(nc), c["noncurrent"], 0)
        if not ok:
            return result(c, FAIL, f"{what} has {len(nc)} noncurrent version{'s' if len(nc) != 1 else ''}; expected {need}." + hint(c))
    if "delete_markers" in c:
        ok, need = _count(len(ms), c["delete_markers"], 0)
        if not ok:
            return result(c, FAIL, f"{what} has {len(ms)} delete marker{'s' if len(ms) != 1 else ''}; expected {need}." + hint(c))
    if "current" in c:
        want = c["current"]  # object | marker | none
        latest_marker = {m["Key"] for m in ms if m.get("IsLatest")}
        latest_obj = {v["Key"] for v in vs if v.get("IsLatest")}
        keys = [key] if key else sorted({v["Key"] for v in vs} | {m["Key"] for m in ms})
        for k in keys:
            state = "object" if k in latest_obj else "marker" if k in latest_marker else "none"
            if state != want:
                words = {"object": "a readable object", "marker": "a delete marker (the object looks deleted)", "none": "nothing"}
                return result(c, FAIL, f"The current version of `{k}` is {words[state]}; expected {words[want]}." + hint(c))
    if c.get("original_ids"):
        seeded = (run.seeded.get(c.get("bucket") or next(iter(run.seeded), ""), {}) or {}).get("objects", {})
        for k, ids in seeded.items():
            if prefix and not k.startswith(prefix):
                continue
            cur = next((v for v in vs if v["Key"] == k and v.get("IsLatest")), None)
            if cur is None:
                return result(c, FAIL, f"`{k}` has no current version: it still looks deleted." + hint(c))
            if cur["VersionId"] not in ids:
                return result(c, FAIL, f"`{k}` is readable, but its current version ({cur['VersionId'][:12]}...) is new: it was written again rather than restored, so its history now has a copy instead of the original." + hint(c))
    return result(c, PASS, c.get("pass") or f"{what}: {len(vs)} version(s), {len(ms)} delete marker(s).")


@check("bucket")
async def bucket_cfg(c: dict, run, ctx: dict) -> dict:
    s3 = ctx["lc"].s3(run)
    bucket = bucket_of(c, run)
    name = short(run, bucket)
    if "versioning" in c:
        v = (await blocking(s3.get_bucket_versioning, Bucket=bucket)).get("Status", "Off (never enabled)")
        if v != c["versioning"]:
            return result(c, FAIL, f"Versioning on `{name}` is {v}; expected {c['versioning']}." + hint(c))
    if "lifecycle_rules" in c or "lifecycle_has" in c:
        try:
            rules = (await blocking(s3.get_bucket_lifecycle_configuration, Bucket=bucket)).get("Rules", [])
        except ClientError as e:
            if _code(e) != "NoSuchLifecycleConfiguration":
                raise
            rules = []
        if "lifecycle_rules" in c:
            ok, need = _count(len(rules), c["lifecycle_rules"], 1)
            if not ok:
                return result(c, FAIL, f"`{name}` has {len(rules)} lifecycle rule(s); expected {need}." + hint(c))
        for want in c.get("lifecycle_has") or []:
            if not any(_rule_has(r, want) for r in rules):
                return result(c, FAIL, (want.get("message") or f"No lifecycle rule on `{name}` does what this step asks.") + hint(c))
    if "cors" in c:
        try:
            await blocking(s3.get_bucket_cors, Bucket=bucket)
            has = True
        except ClientError:
            has = False
        if has != bool(c["cors"]):
            return result(c, FAIL, f"`{name}` {'has' if has else 'has no'} CORS configuration." + hint(c))
    if "policy" in c:
        try:
            await blocking(s3.get_bucket_policy, Bucket=bucket)
            has = True
        except ClientError:
            has = False
        if has != bool(c["policy"]):
            return result(c, FAIL, f"`{name}` {'has' if has else 'has no'} bucket policy." + hint(c))
    if "object_lock" in c:
        try:
            cfg = (await blocking(s3.get_object_lock_configuration, Bucket=bucket)).get("ObjectLockConfiguration", {})
        except ClientError:
            cfg = {}
        if not _subset(cfg, c["object_lock"]):
            return result(c, FAIL, f"Object lock on `{name}` reads back as {cfg or 'not configured'}." + hint(c))
    return result(c, PASS, c.get("pass") or f"`{name}` is configured as expected.")


def _rule_has(rule: dict, want: dict) -> bool:
    f = rule.get("Filter") or {}
    prefix = rule.get("Prefix", f.get("Prefix", (f.get("And") or {}).get("Prefix", "")))
    if rule.get("Status") != "Enabled":
        return False
    if "prefix" in want and prefix != want["prefix"]:
        return False
    if "expiration_days" in want and not _match((rule.get("Expiration") or {}).get("Days"), want["expiration_days"]):
        return False
    if "noncurrent_days" in want and not _match((rule.get("NoncurrentVersionExpiration") or {}).get("NoncurrentDays"), want["noncurrent_days"]):
        return False
    if "abort_days" in want and not _match((rule.get("AbortIncompleteMultipartUpload") or {}).get("DaysAfterInitiation"), want["abort_days"]):
        return False
    if "transition_class" in want and not any(t.get("StorageClass") == want["transition_class"] for t in rule.get("Transitions") or []):
        return False
    if "expired_marker" in want and bool((rule.get("Expiration") or {}).get("ExpiredObjectDeleteMarker")) != bool(want["expired_marker"]):
        return False
    return True


@check("uploads")
async def uploads(c: dict, run, ctx: dict) -> dict:
    s3 = ctx["lc"].s3(run)
    bucket = bucket_of(c, run)
    r = await blocking(s3.list_multipart_uploads, Bucket=bucket)
    ups = r.get("Uploads", [])
    ok, need = _count(len(ups), c.get("count", 0), 0)
    if not ok:
        names = _fmt([u["Key"] for u in ups], 4)
        if len(ups) > (c.get("count", 0) if isinstance(c.get("count", 0), int) else c["count"].get("max", 10**9)):
            return result(c, FAIL, f"{len(ups)} multipart upload(s) in `{short(run, bucket)}` were never completed or aborted: {names}. Their parts are stored and counted." + hint(c))
        return result(c, FAIL, f"`{short(run, bucket)}` has {len(ups)} open multipart upload(s); expected {need}." + hint(c))
    return result(c, PASS, c.get("pass") or f"`{short(run, bucket)}` has {len(ups)} open multipart upload(s).")


@check("stats")
async def stats(c: dict, run, ctx: dict) -> dict:
    bucket = bucket_of(c, run)
    u = usage_of(await ctx["lc"].admin.bucket_stats(bucket))
    field = c["field"]
    val = u.get(field)
    if not _match(val, c["value"]):
        return result(c, FAIL, f"Bucket stats for `{short(run, bucket)}`: {field} = {val:,}; expected {_bound(c['value'])}." + hint(c))
    return result(c, PASS, c.get("pass") or f"{field} = {val:,}.")


async def attempt(lc, run, a: dict, default_bucket: str) -> tuple[bool, str]:
    """Try one operation as someone; (allowed, code)."""
    who = a.get("as", "peer")
    s3 = lc.anonymous() if who == "anonymous" else lc.s3(run, who, retries=1)
    bucket = run.buckets.get(a.get("bucket", ""), default_bucket) if a.get("bucket") else default_bucket
    key = a.get("key", "")
    op = a.get("op", "get")
    try:
        if op == "get":
            await blocking(lambda: s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        elif op == "head":
            await blocking(s3.head_object, Bucket=bucket, Key=key)
        elif op == "put":
            kw: dict = {"Bucket": bucket, "Key": key, "Body": a.get("body", "checker").encode()}
            if a.get("sse") == "aws:kms":
                kw |= {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "lab-key"}
            if a.get("acl"):
                kw["ACL"] = a["acl"]
            if a.get("content_type"):
                kw["ContentType"] = a["content_type"]
            await blocking(s3.put_object, **kw)
        elif op == "list":
            await blocking(s3.list_objects_v2, Bucket=bucket, Prefix=a.get("prefix", ""), MaxKeys=5)
        elif op == "delete":
            await blocking(s3.delete_object, Bucket=bucket, Key=key)
        elif op == "get_policy":
            await blocking(s3.get_bucket_policy, Bucket=bucket)
        elif op == "put_policy":
            await blocking(s3.put_bucket_policy, Bucket=bucket, Policy=json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{bucket}/*"}]}))
        else:
            return False, f"unknown op {op}"
        return True, "OK"
    except ClientError as e:
        return False, _code(e)


@check("access")
async def access(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    default = bucket_of(c, run)
    for a in c.get("attempts") or []:
        allowed, code = await attempt(lc, run, a, default)
        expect = a.get("expect", "allow")
        target = a.get("key") or (f"prefix `{a['prefix']}`" if "prefix" in a else "the bucket")
        target = f"`{target}`" if a.get("key") else target
        verb = {"get": "read", "head": "HEAD", "put": "write", "list": "list", "delete": "delete", "get_policy": "read the policy of", "put_policy": "change the policy of"}.get(a.get("op", "get"), a.get("op"))
        who = {"anonymous": "An anonymous request", "owner": "The owner", "peer": "The peer"}.get(a.get("as", "peer"), f"`{a.get('as')}`")
        if expect == "allow" and not allowed:
            return result(c, FAIL, (a.get("fail") or f"{who} could not {verb} {target}: {code}; it should be allowed.") + hint(c))
        if expect != "allow" and allowed:
            return result(c, FAIL, (a.get("fail") or f"{who} could {verb} {target}; it should be refused.") + hint(c))
        if expect not in ("allow", "deny") and code != expect:
            return result(c, FAIL, f"{who} was refused {verb} {target} with {code}; expected {expect}." + hint(c))
    return result(c, PASS, c.get("pass") or f"All {len(c.get('attempts') or [])} access attempts were allowed or refused as expected.")


def _stdout(ctx: dict) -> str:
    return "\n".join(o["text"] for o in ctx.get("output", []) if o.get("stream") == "stdout")


async def _fetch(lc, method: str, url: str, **kw) -> httpx.Response:
    """Fetch a URL the program printed. It names the tap as the runner sees it; reach it at the
    engine's address but keep the original Host header, which the signature covers."""
    u = urllib.parse.urlsplit(url)
    inner = urllib.parse.urlsplit(lc.s.tap_internal)
    real = urllib.parse.urlunsplit((inner.scheme, inner.netloc, u.path, u.query, ""))
    headers = dict(kw.pop("headers", {}) or {})
    headers["Host"] = u.netloc
    async with httpx.AsyncClient(timeout=20) as h:
        return await h.request(method, real, headers=headers, **kw)


@check("presigned")
async def presigned(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    out = _stdout(ctx)
    pat = re.compile(c.get("pattern", r"(https?://\S+X-Amz-Signature=\S+)"))
    m = pat.findall(out)
    if not m and re.search(r"https?://\S+[?&]Signature=", out):
        return result(c, FAIL, "The printed URL is signed with the old Signature Version 2 (AWSAccessKeyId=...&Signature=...). Sign with SigV4: `Config(signature_version='s3v4')`." + hint(c))
    if not m:
        return result(c, FAIL, "No presigned URL in the program's output (a URL with X-Amz-Signature on its own line)." + hint(c))
    url = m[-1] if isinstance(m[-1], str) else m[-1][0]
    ended = run.ended_at or time.time()
    for a in c.get("attempts") or []:
        if a.get("after_s"):
            wait = ended + float(a["after_s"]) - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
        method = a.get("method", "GET")
        headers = {}
        if a.get("content_type"):
            headers["Content-Type"] = a["content_type"]
        body = a.get("body", "checker upload").encode() if method == "PUT" else None
        target = url
        if a.get("swap_key"):  # same signature, another object
            target = re.sub(r"(/[^/?]+/)[^?]+", lambda mm: mm.group(1) + urllib.parse.quote(a["swap_key"]), url, count=1)
        r = await _fetch(lc, method, target, headers=headers, content=body)
        ok = 200 <= r.status_code < 300
        expect = a.get("expect", "ok")
        when = f" {a['after_s']} s after the program ended" if a.get("after_s") else ""
        desc = a.get("describe") or f"{method} with the printed URL{when}"
        if expect == "ok" and not ok:
            code = re.search(r"<Code>([^<]+)</Code>", r.text)
            return result(c, FAIL, (a.get("fail") or f"{desc} failed: HTTP {r.status_code} {code.group(1) if code else ''}.") + hint(c))
        if expect != "ok" and ok:
            return result(c, FAIL, (a.get("fail") or f"{desc} worked (HTTP {r.status_code}); it should be refused.") + hint(c))
        if a.get("body_is") and ok and r.text != a["body_is"]:
            return result(c, FAIL, f"{desc} returned {r.text[:60]!r}, not the object's content." + hint(c))
    return result(c, PASS, c.get("pass") or "The presigned URL worked and failed exactly as expected.")


@check("post_policy")
async def post_policy(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    form = None
    for line in reversed(_stdout(ctx).splitlines()):
        line = line.strip()
        if line.startswith("{") and '"fields"' in line:
            try:
                form = json.loads(line)
                break
            except ValueError:
                continue
    if not form or "url" not in form:
        return result(c, FAIL, "No presigned POST in the output: print the dict generate_presigned_post returns, as JSON on one line." + hint(c))
    for a in c.get("attempts") or []:
        fields = dict(form["fields"])
        if a.get("key"):
            fields["key"] = a["key"]
        if a.get("content_type"):
            fields["Content-Type"] = a["content_type"]
        data = b"x" * int(a.get("size", 100))
        r = await _fetch(lc, "POST", form["url"], data=fields, files={"file": ("upload.bin", data, a.get("content_type", "application/octet-stream"))})
        ok = 200 <= r.status_code < 300
        desc = f"a {len(data):,}-byte POST" + (f" to `{a['key']}`" if a.get("key") else "") + (f" as {a['content_type']}" if a.get("content_type") else "")
        if a.get("expect", "ok") == "ok" and not ok:
            code = re.search(r"<Code>([^<]+)</Code>", r.text)
            return result(c, FAIL, f"{desc} was refused: HTTP {r.status_code} {code.group(1) if code else ''}. It should be accepted." + hint(c))
        if a.get("expect", "ok") != "ok" and ok:
            return result(c, FAIL, (a.get("fail") or f"{desc} was accepted; the policy should refuse it.") + hint(c))
    return result(c, PASS, c.get("pass") or "The upload form accepted and refused uploads as expected.")


@check("cors")
async def cors(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    bucket = bucket_of(c, run)
    for a in c.get("attempts") or [c]:
        url = f"{lc.s.rgw_url}/{bucket}/{urllib.parse.quote(a.get('key', 'index.html'))}"
        headers = {"Origin": a["origin"], "Access-Control-Request-Method": a.get("method", "GET")}
        if a.get("headers"):
            headers["Access-Control-Request-Headers"] = a["headers"]
        async with httpx.AsyncClient(timeout=10) as h:
            r = await h.options(url, headers=headers)
        allowed = r.status_code == 200 and r.headers.get("access-control-allow-origin") in (a["origin"], "*")
        what = f"A {a.get('method', 'GET')} preflight from {a['origin']}" + (f" with headers {a['headers']}" if a.get("headers") else "")
        if a.get("expect", "allow") == "allow" and not allowed:
            return result(c, FAIL, f"{what} was refused (HTTP {r.status_code})." + hint(c))
        if a.get("expect", "allow") != "allow" and allowed:
            return result(c, FAIL, f"{what} was allowed." + hint(c))
    return result(c, PASS, c.get("pass") or "Browsers get exactly the cross-origin access intended.")


def _filter(records: list[dict], c: dict) -> list[dict]:
    ops = c.get("op")
    ops = [ops] if isinstance(ops, str) else ops
    out = []
    for r in records:
        if ops and r["op"] not in ops:
            continue
        if "status" in c and not _match(r["status"], c["status"]):
            continue
        if c.get("who") and r["identity"] != c["who"]:
            continue
        if c.get("key_prefix") and not str(r.get("key") or "").startswith(c["key_prefix"]):
            continue
        if c.get("ranged") is not None and bool(r.get("range")) != bool(c["ranged"]):
            continue
        if c.get("injected") is not None and bool(r.get("injected")) != bool(c["injected"]):
            continue
        out.append(r)
    return out


@check("requests")
async def requests(c: dict, run, ctx: dict) -> dict:
    recs = _filter(run.program_records(), c)
    label = c.get("label") or (f"{c['op']}" if isinstance(c.get("op"), str) else "matching")
    if "count" in c:
        ok, need = _count(len(recs), c["count"], 1)
        if not ok:
            return result(c, FAIL, (c.get("fail") or f"Your program made {len(recs):,} {label} request{'s' if len(recs) != 1 else ''}; expected {need}.") + hint(c))
    if "concurrency" in c:
        peak = peak_concurrency(recs)
        if not _match(peak, c["concurrency"]):
            return result(c, FAIL, (c.get("fail") or f"At most {peak} {label} request{'s were' if peak != 1 else ' was'} in flight at once; expected {_bound(c['concurrency'])}.") + hint(c))
    for fld in ("bytes_out", "bytes_in"):
        if fld in c:
            total = sum(r[fld] for r in recs)
            if not _match(total, c[fld]):
                word = "downloaded" if fld == "bytes_out" else "uploaded"
                return result(c, FAIL, (c.get("fail") or f"Your program {word} {total:,} bytes in {label} requests; expected {_bound(c[fld])}.") + hint(c))
    if "retries" in c:
        n = retried(run.program_records())
        if not _match(n, c["retries"]):
            got503 = sum(1 for r in run.program_records() if r["status"] == 503)
            return result(c, FAIL, (c.get("fail") or f"The store answered 503 SlowDown {got503} times and {n} of those requests were sent again; expected {_bound(c['retries'])} retried.") + hint(c))
    if "duration_s" in c and recs:
        span = max(r.get("t1") or r["t0"] for r in recs) - min(r["t0"] for r in recs)
        if not _match(span, c["duration_s"]):
            return result(c, FAIL, (c.get("fail") or f"The {label} requests took {span:.1f} s from first to last; expected {_bound(c['duration_s'])}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{len(recs):,} {label} request(s), as expected.")


def retried(records: list[dict]) -> int:
    """503 answers followed later by the same operation on the same key (and part)."""
    n = 0
    for i, r in enumerate(records):
        if r["status"] != 503:
            continue
        sig = (r["op"], r["bucket"], r["key"], r.get("part"))
        if any((x["op"], x["bucket"], x["key"], x.get("part")) == sig and x["t0"] > r["t0"] for x in records[i + 1:]):
            n += 1
    return n


@check("webhook")
async def webhook(c: dict, run, ctx: dict) -> dict:
    if c.get("uploads"):  # the checker uploads; the program only configured the notification
        s3 = ctx["lc"].s3(run)
        b = bucket_of(c, run)
        for k in c["uploads"]:
            await blocking(s3.put_object, Bucket=b, Key=k, Body=b"checker upload")
    deadline = time.time() + float(c.get("wait_s", 6))
    want = c.get("keys")
    while True:
        got = []
        for d in run.webhook:
            for rec in d.get("Records", []):
                got.append(urllib.parse.unquote_plus(((rec.get("s3") or {}).get("object") or {}).get("key", "")))
        if want is not None and sorted(set(got)) == sorted(want):
            break
        if want is None and _count(len(got), c.get("count"), 1)[0]:
            break
        if time.time() > deadline:
            break
        await asyncio.sleep(0.5)
    if want is not None:
        extra = [k for k in got if k not in want]
        missing = [k for k in want if k not in got]
        if extra:
            return result(c, FAIL, f"The webhook received {_fmt(extra)}, which the notification should not send." + hint(c))
        if missing:
            return result(c, FAIL, (f"The webhook received nothing." if not got else f"The webhook never received {_fmt(missing)}.") + hint(c))
    elif not _count(len(got), c.get("count"), 1)[0]:
        return result(c, FAIL, f"The webhook received {len(got)} event(s); expected {_count(len(got), c.get('count'), 1)[1]}." + hint(c))
    return result(c, PASS, c.get("pass") or f"The webhook received {len(got)} event(s) for exactly the expected objects.")


@check("output")
async def output(c: dict, run, ctx: dict) -> dict:
    out = _stdout(ctx)
    if "contains" in c and str(c["contains"]) not in out:
        return result(c, FAIL, (c.get("fail") or f"The output has no {c['contains']!r}.") + hint(c))
    if "regex" in c and not re.search(c["regex"], out, re.M):
        return result(c, FAIL, (c.get("fail") or "No line of output has the expected form.") + hint(c))
    if "not_contains" in c and str(c["not_contains"]) in out:
        return result(c, FAIL, (c.get("fail") or f"The output contains {c['not_contains']!r}.") + hint(c))
    if "json" in c:
        found = None
        for line in reversed(out.splitlines()):
            try:
                found = json.loads(line)
                break
            except ValueError:
                continue
        if found is None:
            return result(c, FAIL, "No line of output is JSON." + hint(c))
        if not _subset(found, c["json"]):
            return result(c, FAIL, (c.get("fail") or f"The program printed {json.dumps(found)[:200]}, which is not what the store holds.") + hint(c))
    if "number" in c:  # {regex with one group, value spec or "truth" from ctx}
        m = re.search(c["number"]["regex"], out, re.M)
        if not m:
            return result(c, FAIL, (c.get("fail") or "The output has no line with the expected number.") + hint(c))
        val = float(m.group(1).replace(",", ""))
        want = c["number"].get("value")
        if want is not None and not _match(val, want):
            return result(c, FAIL, (c.get("fail") or f"The program printed {m.group(1)}, which is not the right figure.") + hint(c))
    return result(c, PASS, c.get("pass") or "The output is as expected.")


@check("exit")
async def exit_ok(c: dict, run, ctx: dict) -> dict:
    code = ctx.get("exit_code")
    if code != 0:
        err = [o["text"] for o in ctx.get("output", []) if o.get("stream") == "stderr"]
        last = next((ln for ln in reversed(err) if ln.strip()), "")
        return result(c, FAIL, f"The program exited {code}" + (f": {last.strip()[:200]}" if last else ".") + hint(c))
    return result(c, PASS, c.get("pass") or "The program finished without an error.")


# ------------------------------------------------------------------ probes (know-your-store)

async def _probe_if_match_put(lc, run) -> bool:
    s3 = lc.s3(run)
    b = bucket_of({}, run)
    r = await blocking(s3.put_object, Bucket=b, Key="_probe/if-match", Body=b"1")
    etag = r["ETag"]
    try:
        await blocking(s3.put_object, Bucket=b, Key="_probe/if-match", Body=b"2", IfMatch=etag)
        return True
    except ClientError:
        return False


async def _probe_if_none_match_put(lc, run) -> bool:
    s3 = lc.s3(run)
    b = bucket_of({}, run)
    await blocking(s3.put_object, Bucket=b, Key="_probe/inm", Body=b"1")
    try:
        await blocking(s3.put_object, Bucket=b, Key="_probe/inm", Body=b"2", IfNoneMatch="*")
        return False
    except ClientError as e:
        return _code(e) in ("PreconditionFailed", "412")


async def _probe_sse_s3(lc, run) -> bool:
    s3 = lc.s3(run)
    try:
        await blocking(s3.put_object, Bucket=bucket_of({}, run), Key="_probe/sse-s3", Body=b"1", ServerSideEncryption="AES256")
        return True
    except ClientError:
        return False


async def _probe_sse_kms(lc, run) -> bool:
    s3 = lc.s3(run)
    try:
        await blocking(s3.put_object, Bucket=bucket_of({}, run), Key="_probe/sse-kms", Body=b"1", ServerSideEncryption="aws:kms", SSEKMSKeyId="lab-key")
        return True
    except ClientError:
        return False


async def _probe_bucket_logging(lc, run) -> bool:
    # GET answers 200 with an empty configuration even where logging isn't implemented
    # (RGW 19.2), so try to turn logging off: PUT answers 405/501 where it isn't supported.
    s3 = lc.s3(run)
    try:
        await blocking(s3.put_bucket_logging, Bucket=bucket_of({}, run), BucketLoggingStatus={})
        return True
    except ClientError as e:
        return e.response.get("ResponseMetadata", {}).get("HTTPStatusCode") not in (405, 501) and e.response["Error"].get("Code") not in ("NotImplemented", "MethodNotAllowed")


async def _probe_object_lock(lc, run) -> bool:
    s3 = lc.s3(run)
    name = f"{run.prefix}probe-lock"
    try:
        await blocking(s3.create_bucket, Bucket=name, ObjectLockEnabledForBucket=True)
        return True
    except ClientError:
        return False


PROBES: dict[str, Callable] = {
    "if_match_put": _probe_if_match_put,
    "if_none_match_put": _probe_if_none_match_put,
    "sse_s3": _probe_sse_s3,
    "sse_kms": _probe_sse_kms,
    "bucket_logging": _probe_bucket_logging,
    "object_lock": _probe_object_lock,
}


@check("probe")
async def probe(c: dict, run, ctx: dict) -> dict:
    found = None
    for line in reversed(_stdout(ctx).splitlines()):
        try:
            j = json.loads(line)
            if isinstance(j, dict):
                found = j
                break
        except ValueError:
            continue
    if found is None:
        return result(c, FAIL, "No JSON report in the output: print one JSON object of feature names and true/false." + hint(c))
    for name in c.get("features") or list(PROBES):
        if name not in found:
            return result(c, FAIL, f"Your report has no `{name}`." + hint(c))
        truth = await PROBES[name](ctx["lc"], run)
        if bool(found[name]) != bool(truth):
            return result(c, FAIL, f"You report {name}={str(bool(found[name])).lower()}, but the checker tried it and the store says {str(bool(truth)).lower()}." + hint(c))
    return result(c, PASS, c.get("pass") or "Every feature in your report matches what the store does.")


# ------------------------------------------------------------------ evaluation

async def evaluate(checks: list[dict], run, ctx: dict, only: set[str] | None = None, previous: list[dict] | None = None) -> list[dict]:
    """Run checks in order. ``only`` re-runs just those types and keeps earlier results for the rest."""
    out = []
    prev = {p["id"]: p for p in previous or []}
    for c in checks:
        if c["type"] in DEFERRED:
            continue
        if only is not None and c["type"] not in only and c.get("id") in prev:
            out.append(prev[c["id"]])
            continue
        if ctx.get("collecting"):
            out.append(result(c, PENDING, "checking..."))
            continue
        fn = CHECKS.get(c["type"])
        if not fn:
            out.append(result(c, FAIL, f"Unknown check type `{c['type']}`."))
            continue
        try:
            out.append(await fn(c, run, ctx))
        except ClientError as e:
            out.append(result(c, FAIL, f"The store refused the checker: {_code(e)}. " + hint(c).strip()))
        except Exception as e:  # a bad check definition shouldn't crash a run
            out.append(result(c, FAIL, f"Check error: {type(e).__name__}: {e}"))
    return out


def register(name: str):
    """Decorator for plugins that add check types."""
    return check(name)
