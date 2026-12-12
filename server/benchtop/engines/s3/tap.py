"""The request tap: a pass-through proxy between S3 clients and the gateway.

Learner code and the docshare scenario reach RGW through the tap
(``AWS_ENDPOINT_URL``). It forwards each request unchanged, so SigV4
signatures stay valid (the Host header is kept; ``Expect`` is answered by the
tap's own server and not forwarded, as SigV4 never signs it), and records what
happened: operation, bucket, key, status, bytes each way, start and end, and
how many requests the same client had in flight.

Requests are attributed by the access key in the signature
(``Credential=AK.../...`` in ``Authorization`` or ``X-Amz-Credential`` in a
presigned URL). Keys registered for a run land in that run's record list; keys
registered for a scenario service count towards ``/_tap/metrics``.

Faults are per key: ``slowdown`` answers a share of requests with 503
SlowDown, ``slowdown_over`` answers 503 while a client has more than N
requests in flight. RGW 19.2 stores per-user rate limits without enforcing
them (``courses/s3/docs/evidence/throttling.out``), so throttling is
injected here, with the status and body S3 gateways send.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import re
import time
import urllib.parse
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx
import uvicorn
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse

log = logging.getLogger("benchtop.s3.tap")

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "expect"}
CRED = re.compile(r"Credential=([^/,\s]+)/")
MAX_RECORDS = 20000

# Sub-resources that name a bucket- or object-level operation: ?<query> -> suffix.
BUCKET_SUB = {
    "lifecycle": "BucketLifecycleConfiguration", "policy": "BucketPolicy", "versioning": "BucketVersioning",
    "cors": "BucketCors", "tagging": "BucketTagging", "notification": "BucketNotificationConfiguration",
    "object-lock": "ObjectLockConfiguration", "acl": "BucketAcl", "encryption": "BucketEncryption",
    "publicAccessBlock": "PublicAccessBlock", "location": "BucketLocation", "logging": "BucketLogging",
    "replication": "BucketReplication", "website": "BucketWebsite", "policyStatus": "BucketPolicyStatus",
}
OBJECT_SUB = {"tagging": "ObjectTagging", "acl": "ObjectAcl", "retention": "ObjectRetention", "legal-hold": "ObjectLegalHold", "attributes": "ObjectAttributes"}


def classify(method: str, path: str, query: dict[str, list[str]], headers: dict[str, str]) -> tuple[str, str, str]:
    """(operation, bucket, key) for a path-style request."""
    parts = urllib.parse.unquote(path).lstrip("/").split("/", 1)
    bucket = parts[0] if parts and parts[0] else ""
    key = parts[1] if len(parts) > 1 else ""
    q = set(query)
    m = method.upper()
    if m == "OPTIONS":
        return "Preflight", bucket, key
    if not bucket:
        return ("ListBuckets" if m == "GET" else f"{m.title()}Service"), "", ""
    if not key:
        sub = next((s for s in BUCKET_SUB if s in q), None)
        if m == "GET":
            if sub:
                return "Get" + BUCKET_SUB[sub], bucket, ""
            if "versions" in q:
                return "ListObjectVersions", bucket, ""
            if "uploads" in q:
                return "ListMultipartUploads", bucket, ""
            return ("ListObjectsV2" if query.get("list-type") == ["2"] else "ListObjects"), bucket, ""
        if m == "PUT":
            return ("Put" + BUCKET_SUB[sub] if sub else "CreateBucket"), bucket, ""
        if m == "DELETE":
            return ("Delete" + BUCKET_SUB[sub] if sub else "DeleteBucket"), bucket, ""
        if m == "HEAD":
            return "HeadBucket", bucket, ""
        if m == "POST":
            return ("DeleteObjects" if "delete" in q else "PostObject"), bucket, ""
    sub = next((s for s in OBJECT_SUB if s in q), None)
    if m == "GET":
        if sub:
            return "Get" + OBJECT_SUB[sub], bucket, key
        return ("ListParts" if "uploadId" in q else "GetObject"), bucket, key
    if m == "HEAD":
        return "HeadObject", bucket, key
    if m == "PUT":
        if sub:
            return "Put" + OBJECT_SUB[sub], bucket, key
        copy = "x-amz-copy-source" in headers
        if "partNumber" in q and "uploadId" in q:
            return ("UploadPartCopy" if copy else "UploadPart"), bucket, key
        return ("CopyObject" if copy else "PutObject"), bucket, key
    if m == "POST":
        if "uploads" in q:
            return "CreateMultipartUpload", bucket, key
        if "uploadId" in q:
            return "CompleteMultipartUpload", bucket, key
        return "PostObject", bucket, key
    if m == "DELETE":
        if sub:
            return "Delete" + OBJECT_SUB[sub], bucket, key
        return ("AbortMultipartUpload" if "uploadId" in q else "DeleteObject"), bucket, key
    return m.title(), bucket, key


def access_key_of(headers: dict[str, str], query: dict[str, list[str]]) -> str:
    m = CRED.search(headers.get("authorization", ""))
    if m:
        return m.group(1)
    cred = (query.get("X-Amz-Credential") or [""])[0]
    if cred:
        return cred.split("/", 1)[0]
    if (query.get("AWSAccessKeyId") or [""])[0]:  # SigV2 presigned URLs
        return query["AWSAccessKeyId"][0]
    a = headers.get("authorization", "")
    if a.startswith("AWS ") and ":" in a:  # SigV2 header
        return a[4:].split(":", 1)[0]
    return ""


SLOWDOWN_BODY = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<Error><Code>SlowDown</Code>'
    "<Message>Please reduce your request rate.</Message><RequestId>{rid}</RequestId>"
    "<HostId>benchtop-tap</HostId></Error>"
)


@dataclass
class Client:
    """Who a key belongs to: a run's identity, or a scenario service."""

    key: str
    run_id: str | None = None
    identity: str = "owner"
    service: str | None = None


@dataclass
class Faults:
    slowdown: float = 0.0  # share of requests answered 503
    slowdown_over: int = 0  # 503 while more than this many requests are in flight (0: off)
    rng: random.Random = field(default_factory=lambda: random.Random(7))


class Hist:
    BOUNDS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

    def __init__(self) -> None:
        self.counts = [0] * (len(self.BOUNDS) + 1)
        self.total = 0.0
        self.n = 0

    def observe(self, v: float) -> None:
        self.total += v
        self.n += 1
        for i, b in enumerate(self.BOUNDS):
            if v <= b:
                self.counts[i] += 1
                return
        self.counts[-1] += 1


class Tap:
    def __init__(self, upstream: str, on_record: Callable[[str, dict], None]):
        self.upstream = upstream.rstrip("/")
        self.on_record = on_record  # (run_id, record) -> None
        self.clients: dict[str, Client] = {}
        self.faults: dict[str, Faults] = {}  # per run id or per service name
        self.inflight: dict[str, int] = defaultdict(int)  # per run id or service
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10), limits=httpx.Limits(max_connections=400, max_keepalive_connections=100))
        # Prometheus counters for scenario services.
        self.requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self.seconds: dict[tuple[str, str], Hist] = defaultdict(Hist)
        self.bytes: dict[tuple[str, str], int] = defaultdict(int)
        self.extra_metrics: Callable[[], str] | None = None
        self.service_prefix = ""
        self.server: uvicorn.Server | None = None

    # ---- registration
    def register(self, key: str, run_id: str | None = None, identity: str = "owner", service: str | None = None) -> None:
        self.clients[key] = Client(key, run_id, identity, service)

    def service_client(self, ak: str) -> Client | None:
        """Scenario services use keys ``<SERVICE_PREFIX><SERVICE>`` (``DOCSHAREUPLOADS``): no registration needed."""
        if self.service_prefix and ak.startswith(self.service_prefix) and len(ak) > len(self.service_prefix):
            c = Client(ak, None, "service", ak[len(self.service_prefix):].lower())
            self.clients[ak] = c
            return c
        return None

    def unregister_run(self, run_id: str) -> None:
        for k in [k for k, c in self.clients.items() if c.run_id == run_id]:
            del self.clients[k]
        self.faults.pop(run_id, None)
        self.inflight.pop(run_id, None)

    def set_faults(self, owner: str, slowdown: float = 0.0, slowdown_over: int = 0, seed: int = 7) -> None:
        if not slowdown and not slowdown_over:
            self.faults.pop(owner, None)
            return
        self.faults[owner] = Faults(float(slowdown), int(slowdown_over), random.Random(seed))

    # ---- metrics
    def metrics(self) -> str:
        out = ["# HELP s3tap_requests_total S3 requests seen by the lab's request tap, per scenario service.",
               "# TYPE s3tap_requests_total counter"]
        for (svc, op, code), n in sorted(self.requests.items()):
            out.append(f's3tap_requests_total{{service="{svc}",op="{op}",code="{code}"}} {n}')
        out += ["# HELP s3tap_request_seconds Time from request to the end of the response body.", "# TYPE s3tap_request_seconds histogram"]
        for (svc, op), h in sorted(self.seconds.items()):
            acc = 0
            for b, c in zip(Hist.BOUNDS, h.counts):
                acc += c
                out.append(f's3tap_request_seconds_bucket{{service="{svc}",op="{op}",le="{b}"}} {acc}')
            out.append(f's3tap_request_seconds_bucket{{service="{svc}",op="{op}",le="+Inf"}} {h.n}')
            out.append(f's3tap_request_seconds_sum{{service="{svc}",op="{op}"}} {h.total:.6f}')
            out.append(f's3tap_request_seconds_count{{service="{svc}",op="{op}"}} {h.n}')
        out += ["# HELP s3tap_bytes_total Body bytes per scenario service: in (to the store), out (from it).", "# TYPE s3tap_bytes_total counter"]
        for (svc, d), n in sorted(self.bytes.items()):
            out.append(f's3tap_bytes_total{{service="{svc}",direction="{d}"}} {n}')
        text = "\n".join(out) + "\n"
        if self.extra_metrics:
            try:
                text += self.extra_metrics()
            except Exception as e:  # never fail a scrape
                log.warning("bucket exporter: %s", e)
        return text

    # ---- the proxy
    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        request = Request(scope, receive)
        if scope["path"] == "/_tap/metrics":
            await PlainTextResponse(self.metrics(), media_type="text/plain; version=0.0.4")(scope, receive, send)
            return
        if scope["path"] == "/_tap/healthz":
            await PlainTextResponse("ok")(scope, receive, send)
            return
        if scope["path"] == "/_tap/faults" and scope["method"] == "POST":
            # Scenario services set their own faults (a SlowDown rate). Run ids can't be named here.
            try:
                body = json.loads(await request.body() or b"{}")
                svc = str(body.get("service", ""))
                if not re.fullmatch(r"[a-z]{2,32}", svc):
                    raise ValueError("service must be a scenario service name")
                self.set_faults(svc, slowdown=float(body.get("slowdown", 0)), slowdown_over=int(body.get("slowdown_over", 0)))
                await JSONResponse({"ok": True, "service": svc})(scope, receive, send)
            except (ValueError, TypeError) as e:
                await JSONResponse({"ok": False, "error": str(e)}, status_code=400)(scope, receive, send)
            return
        response = await self.forward(request)
        await response(scope, receive, send)

    async def forward(self, request: Request) -> Response:
        raw_path = request.scope.get("raw_path", b"").decode("latin-1") or request.url.path
        qs = request.scope.get("query_string", b"").decode("latin-1")
        query = urllib.parse.parse_qs(qs, keep_blank_values=True)
        headers = {k.lower(): v for k, v in request.headers.items()}
        op, bucket, key = classify(request.method, raw_path, query, headers)
        ak = access_key_of(headers, query)
        client = self.clients.get(ak) or self.service_client(ak)
        owner = client.run_id if client and client.run_id else (client.service if client and client.service else None)
        t0 = time.time()
        conc = 0
        if owner:
            self.inflight[owner] += 1
            conc = self.inflight[owner]
        rec: dict[str, Any] = {"t0": t0, "op": op, "method": request.method, "bucket": bucket, "key": key, "identity": client.identity if client else "anonymous" if not ak else "unknown",
                               "concurrency": conc, "range": headers.get("range"), "bytes_in": 0, "bytes_out": 0, "status": 0}
        if "partNumber" in query:
            rec["part"] = int(query["partNumber"][0] or 0)
        if "x-amz-copy-source" in headers:
            rec["copy_source"] = urllib.parse.unquote(headers["x-amz-copy-source"])
        if op.startswith("List") and "prefix" in query:
            rec["prefix"] = query["prefix"][0]
        fault = self.faults.get(owner) if owner else None
        if fault and op != "Preflight" and ((fault.slowdown and fault.rng.random() < fault.slowdown) or (fault.slowdown_over and conc > fault.slowdown_over)):
            body = b""
            async for chunk in request.stream():
                body += chunk
            rec["bytes_in"] = len(body)
            rid = f"tap-{int(t0 * 1000) % 10**9:09d}"
            self.finish(client, owner, rec, 503, t0, injected=True)
            return Response(SLOWDOWN_BODY.format(rid=rid), status_code=503, media_type="application/xml", headers={"x-amz-request-id": rid, "Retry-After": "1"})

        fwd_headers = [(k, v) for k, v in request.headers.items() if k.lower() not in HOP]
        url = self.upstream + raw_path + (f"?{qs}" if qs else "")

        async def body_iter():
            async for chunk in request.stream():
                rec["bytes_in"] += len(chunk)
                yield chunk

        has_body = request.method in ("PUT", "POST") or "content-length" in headers
        try:
            upstream_req = self.http.build_request(request.method, url, headers=fwd_headers, content=body_iter() if has_body else None)
            r = await self.http.send(upstream_req, stream=True)
        except httpx.HTTPError as e:
            self.finish(client, owner, rec, 502, t0)
            return Response(f"tap: upstream unreachable ({type(e).__name__})", status_code=502)
        resp_headers = [(k, v) for k, v in r.headers.multi_items() if k.lower() not in HOP]

        async def out():
            try:
                async for chunk in r.aiter_raw():
                    rec["bytes_out"] += len(chunk)
                    yield chunk
            finally:
                await r.aclose()
                self.finish(client, owner, rec, r.status_code, t0)

        if request.method == "HEAD" or r.status_code in (204, 304):
            await r.aread()
            await r.aclose()
            self.finish(client, owner, rec, r.status_code, t0)
            return Response(status_code=r.status_code, headers=dict(resp_headers))
        return StreamingResponse(out(), status_code=r.status_code, headers=dict(resp_headers))

    def finish(self, client: Client | None, owner: str | None, rec: dict, status: int, t0: float, injected: bool = False) -> None:
        if rec.get("status"):
            return
        t1 = time.time()
        rec["status"] = status
        rec["t1"] = t1
        if injected:
            rec["injected"] = True
        if owner:
            self.inflight[owner] = max(0, self.inflight[owner] - 1)
        if client and client.run_id:
            self.on_record(client.run_id, rec)
        elif client and client.service:
            svc = client.service
            self.requests[(svc, rec["op"], str(status))] += 1
            self.seconds[(svc, rec["op"])].observe(t1 - t0)
            self.bytes[(svc, "in")] += rec["bytes_in"]
            self.bytes[(svc, "out")] += rec["bytes_out"]

    # ---- serving
    async def serve(self, host: str, port: int) -> None:
        class Quiet(uvicorn.Server):
            def capture_signals(self):  # the API server owns the process's signals
                return contextlib.nullcontext()

        config = uvicorn.Config(self, host=host, port=port, log_level="warning", lifespan="on", access_log=False, timeout_keep_alive=30, limit_concurrency=1000)
        self.server = Quiet(config)
        await self.server.serve()

    async def close(self) -> None:
        if self.server:
            self.server.should_exit = True
        await self.http.aclose()


def summarize(records: list[dict]) -> dict:
    """Counts the UI shows next to a run."""
    ops: dict[str, int] = defaultdict(int)
    codes: dict[str, int] = defaultdict(int)
    peak = 0
    for r in records:
        ops[r["op"]] += 1
        codes[str(r["status"])] += 1
        peak = max(peak, r.get("concurrency", 0))
    return {"requests": len(records), "ops": dict(sorted(ops.items(), key=lambda x: -x[1])), "codes": dict(codes), "peak_concurrency": peak,
            "bytes_in": sum(r["bytes_in"] for r in records), "bytes_out": sum(r["bytes_out"] for r in records)}


def peak_concurrency(records: list[dict]) -> int:
    """The most requests that overlapped in time (from start and end, not the counter at start)."""
    events = []
    for r in records:
        if r.get("t1"):
            events.append((r["t0"], 1))
            events.append((r["t1"], -1))
    events.sort(key=lambda e: (e[0], e[1]))
    cur = best = 0
    for _, d in events:
        cur += d
        best = max(best, cur)
    return best


__all__ = ["Tap", "classify", "access_key_of", "summarize", "peak_concurrency", "MAX_RECORDS"]


if __name__ == "__main__":  # a standalone tap for local experiments
    import os

    tap = Tap(os.getenv("UPSTREAM", "http://localhost:7480"), lambda run, rec: print(run, rec["op"], rec["status"]))
    asyncio.run(tap.serve("0.0.0.0", int(os.getenv("PORT", "7481"))))
