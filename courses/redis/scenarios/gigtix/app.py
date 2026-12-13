"""gigtix: a small ticketing site on Redis, for the Redis course's incidents.

One process runs gigtix's Redis and its services. The Redis is a primary, a replica
and three Sentinels started with the course lab's ``Sandbox`` (real ``redis-server``
and ``redis-sentinel`` processes, a tap in front of each, the same faults the
lessons use). Every service connects through Sentinel with a client of its own,
named after the service:

- web       event pages, cached with cache-aside over ``eventdb`` (TTL 5 min plus
            jitter, one rebuild at a time per page), and sessions (30 min, sliding).
- eventdb   an in-process database: 40-80 ms a query, four at a time.
- holds     seat holds: a lock per seat (``SET NX PX`` with an owner token, released
            with a compare-and-delete script).
- checkout  takes the hold, charges through a simulated payment provider, records the
            capture in the ``payments`` stream and the order in ``orders``.
- mailer    a consumer group of two workers that send each order's confirmation.
- trending  a sorted-set leaderboard of event views.
- reports   an admin job: every 2 minutes, counts keys by family with SCAN.

The load generator is part of the app: about 30 page views, 4 logins and 1 checkout a
second. ``/svc/<service>/_stats``, ``/_chaos`` and ``/_load`` are the platform's
scenario contract; ``/metrics`` is scraped by VictoriaMetrics (gigtix's own counters
and an exporter that reads INFO from every node on its real port, not through the
taps); ``/console`` is the read-only redis-cli the incidents use.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import logging
import os
import random
import secrets
import sys
import time
from pathlib import Path
from typing import Any

import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from redis.asyncio.retry import Retry
from redis.asyncio.sentinel import Sentinel
from redis.backoff import ExponentialWithJitterBackoff

# The lab lives in the platform's server package; in the image it is on the path already.
sys.path.insert(0, os.environ.get("BENCHTOP_SERVER_DIR", str(Path(__file__).resolve().parents[4] / "server")))
from benchtop.engines.redis import console as rconsole  # noqa: E402
from benchtop.engines.redis.lab import Lab, LabSettings  # noqa: E402

log = logging.getLogger("gigtix")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

EVENTS = [f"e{i}" for i in range(1, 41)]
HEADLINER = "e1"  # the sold-out show: most checkouts try its front rows
HOT_SEATS = [f"A{i}" for i in range(1, 31)]
USERS = int(os.environ.get("GIGTIX_USERS", "150000"))
ACTIVE = 2000  # people browsing at any time
SESSION_TTL = 1800
PAGE_TTL, PAGE_JITTER = 300, 60
LOCK_TTL_MS = 5000
SOLD_TTL = 60  # a sold seat is released for resale after a minute (keeps the show "selling")
SERVICES = ["web", "eventdb", "holds", "checkout", "mailer", "trending", "reports", "redis"]

DEFAULTS: dict[str, dict[str, Any]] = {
    "web": {"rate": float(os.environ.get("GIGTIX_RPS", "30")), "eviction_allkeys": False, "ttl_sync": False, "ttl_s": 120},
    "eventdb": {},
    "holds": {},
    "checkout": {"payment_slow_ms": 0, "redis_stall": False, "stall_ms": 700},
    "mailer": {"crash": False},
    "trending": {},
    "reports": {"heavy": False, "every_s": 60},
    "redis": {"partition": False, "for_s": 20},
}


# ------------------------------------------------------------------ metrics

class Histogram:
    BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

    def __init__(self) -> None:
        self.counts = [0] * (len(self.BUCKETS) + 1)
        self.sum = 0.0
        self.n = 0

    def observe(self, v: float) -> None:
        self.sum += v
        self.n += 1
        for i, b in enumerate(self.BUCKETS):
            if v <= b:
                self.counts[i] += 1
                return
        self.counts[-1] += 1

    def lines(self, name: str, labels: str = "") -> list[str]:
        out, acc = [], 0
        sep = "," if labels else ""
        for b, c in zip(self.BUCKETS, self.counts):
            acc += c
            out.append(f'{name}_bucket{{{labels}{sep}le="{b}"}} {acc}')
        out.append(f'{name}_bucket{{{labels}{sep}le="+Inf"}} {self.n}')
        lab = f"{{{labels}}}" if labels else ""
        out += [f"{name}_sum{lab} {self.sum:.6f}", f"{name}_count{lab} {self.n}"]
        return out


class Metrics:
    def __init__(self) -> None:
        self.c: collections.Counter = collections.Counter()  # (name, labels) -> value
        self.h: dict[tuple[str, str], Histogram] = collections.defaultdict(Histogram)
        self.g: dict[tuple[str, str], float] = {}

    def inc(self, name: str, labels: str = "", n: float = 1) -> None:
        self.c[(name, labels)] += n

    def observe(self, name: str, v: float, labels: str = "") -> None:
        self.h[(name, labels)].observe(v)

    def text(self) -> str:
        out: list[str] = []
        for name in sorted({k[0] for k in self.c}):
            out.append(f"# TYPE {name} counter")
            out += [f"{name}{{{lab}}} {v:g}" if lab else f"{name} {v:g}" for (n, lab), v in sorted(self.c.items()) if n == name]
        for name in sorted({k[0] for k in self.h}):
            out.append(f"# TYPE {name} histogram")
            for (n, lab), h in sorted(self.h.items()):
                if n == name:
                    out += h.lines(name, lab)
        for name in sorted({k[0] for k in self.g}):
            out.append(f"# TYPE {name} gauge")
            out += [f"{name}{{{lab}}} {v:g}" if lab else f"{name} {v:g}" for (n, lab), v in sorted(self.g.items()) if n == name]
        return "\n".join(out) + "\n"


M = Metrics()


class TimedRedis(aioredis.Redis):
    """A client that times every command for gigtix_redis_command_duration_seconds{service}."""

    svc = "?"

    async def execute_command(self, *args, **options):
        t = time.perf_counter()
        try:
            return await super().execute_command(*args, **options)
        except Exception as e:
            M.inc("gigtix_redis_errors_total", f'service="{self.svc}",error="{type(e).__name__}"')
            raise
        finally:
            M.observe("gigtix_redis_command_duration_seconds", time.perf_counter() - t, f'service="{self.svc}"')


class CountingRetry(Retry):
    """redis-py's default retry policy, counting each retry as gigtix_redis_retries_total{service}."""

    def __init__(self, svc: str):
        super().__init__(ExponentialWithJitterBackoff(base=0.008, cap=0.512), 3)
        self.svc = svc

    async def call_with_retry(self, do, fail, *a, **kw):
        async def counted(error, *rest):
            M.inc("gigtix_redis_retries_total", f'service="{self.svc}",error="{type(error).__name__}"')
            r = fail(error, *rest)
            if asyncio.iscoroutine(r):
                await r

        return await super().call_with_retry(do, counted, *a, **kw)

    def __deepcopy__(self, memo):  # connections deep-copy their retry; keep the counter's identity simple
        return CountingRetry(self.svc)


# ------------------------------------------------------------------ state

class State:
    def __init__(self) -> None:
        self.started = time.time()
        self.chaos = {s: dict(d) for s, d in DEFAULTS.items()}
        self.counts: dict[str, collections.Counter] = {s: collections.Counter() for s in SERVICES}
        self.recent: dict[str, collections.deque] = {s: collections.deque(maxlen=4000) for s in SERVICES}
        self.errors: dict[str, str | None] = {s: None for s in SERVICES}
        self.ready = False
        self.setup_error: str | None = None
        self.lab: Lab | None = None
        self.sb = None
        self.sentinel: Sentinel | None = None
        self.clients: dict[str, TimedRedis] = {}
        self.sessions: list[tuple[int, str | None]] = [(random.randrange(USERS), None) for _ in range(ACTIVE)]
        self.ledger: collections.OrderedDict[str, float] = collections.OrderedDict()  # order id -> written at
        self.lost: set[str] = set()
        self.mailer_tasks: dict[str, asyncio.Task] = {}
        self.mailer_gen = 0
        self.original_primary = "primary"
        self.master_addr: tuple[str, int] | None = None
        self.tasks: list[asyncio.Task] = []
        self.heal_task: asyncio.Task | None = None
        self.stall_task: asyncio.Task | None = None
        self.db_sem = asyncio.Semaphore(4)

    def ok(self, svc: str, op: str) -> None:
        self.counts[svc][f"{op}_ok"] += 1
        self.recent[svc].append(time.time())

    def fail(self, svc: str, op: str, e: BaseException | str) -> None:
        self.counts[svc][f"{op}_error"] += 1
        self.errors[svc] = (e if isinstance(e, str) else f"{type(e).__name__}: {e}")[:240]


S = State()


def r(svc: str) -> TimedRedis:
    return S.clients[svc]


def make_client(svc: str, timeout: float = 1.0) -> TimedRedis:
    c = S.sentinel.master_for("lab", redis_class=TimedRedis, client_name=f"gigtix-{svc}", socket_timeout=timeout,
                              socket_connect_timeout=1.0, retry=CountingRetry(svc), health_check_interval=0)
    c.svc = svc
    return c


async def admin(node: str) -> aioredis.Redis:
    return S.sb.nodes[node].client(timeout=2)


# ------------------------------------------------------------------ services

FRAGMENTS = ["", ":seatmap", ":lineup", ":venue", ":reviews"]  # an event page is built from five cached parts
db_waiting = 0


async def eventdb_query(event: str) -> dict:
    """40-80 ms, four at a time; like any database, slower the longer its queue."""
    global db_waiting
    db_waiting += 1
    try:
        async with S.db_sem:
            t = time.perf_counter()
            await asyncio.sleep(random.uniform(0.04, 0.08) * (1 + min(db_waiting, 60) / 30))
            M.inc("gigtix_eventdb_queries_total")
            M.observe("gigtix_eventdb_query_seconds", time.perf_counter() - t)
            S.ok("eventdb", "query")
    finally:
        db_waiting -= 1
    return {"event": event, "title": f"Event {event[1:]}", "venue": random.choice(["Hall 1", "Hall 2", "Arena"]), "body": "x" * 360}


def page_ttl() -> int:
    c = S.chaos["web"]
    if c["ttl_sync"]:
        # "Cache until the next refresh": every page expires on the same ttl_s boundary.
        every = int(c["ttl_s"])
        return max(1, every - int(time.time()) % every)
    return PAGE_TTL + random.randint(0, PAGE_JITTER)


async def rebuild(cl: TimedRedis, key: str, event: str, big: bool) -> None:
    if not S.chaos["web"]["ttl_sync"]:
        # One rebuild at a time: the others wait briefly for it instead of all querying eventdb.
        if not await cl.set(f"rebuild:{key}", "1", nx=True, px=2000):
            for _ in range(20):
                await asyncio.sleep(0.05)
                if await cl.exists(key):
                    return
    row = await eventdb_query(event)
    await cl.set(key, row["body"] * (45 if big else 1), ex=page_ttl())


async def render_page(event: str, user: int | None) -> None:
    c = S.chaos["web"]
    cl = r("web")
    # With the eviction fault, the main page is cached per visitor and without the size cap.
    per_user = c["eviction_allkeys"] and user is not None
    keys = [f"page:{event}{f}" + (f":u{user}" if per_user and not f else "") for f in FRAGMENTS]
    parts = await cl.mget(keys)
    missing = [k for k, v in zip(keys, parts) if v is None]
    M.inc("gigtix_web_cache_hits_total", n=len(keys) - len(missing))
    if missing:
        M.inc("gigtix_web_cache_misses_total", n=len(missing))
        await asyncio.gather(*(rebuild(cl, k, event, per_user and k == keys[0]) for k in missing))


async def page_view() -> None:
    t = time.perf_counter()
    event = random.choice(EVENTS[:10]) if random.random() < 0.6 else random.choice(EVENTS)
    i = random.randrange(len(S.sessions))
    user, token = S.sessions[i]
    cl = r("web")
    try:
        if token is not None:
            uid = await cl.get(f"session:{token}")
            if uid is None:
                M.inc("gigtix_web_session_misses_total")  # this visitor was just logged out
                S.counts["web"]["logged_out"] += 1
                S.sessions[i] = (user, None)
                user = None
            else:
                await cl.expire(f"session:{token}", SESSION_TTL)
        await render_page(event, user)
        await r("trending").zincrby("trending", 1, event)
        M.inc("gigtix_page_views_total")
        S.ok("web", "page")
    except Exception as e:
        S.fail("web", "page", e)
        M.inc("gigtix_page_errors_total")
    finally:
        M.observe("gigtix_page_duration_seconds", time.perf_counter() - t)


async def login() -> None:
    i = random.randrange(len(S.sessions))
    user = random.randrange(USERS) if random.random() < 0.3 else S.sessions[i][0]
    token = secrets.token_hex(12)
    try:
        await r("web").set(f"session:{token}", str(user), ex=SESSION_TTL)
        S.sessions[i] = (user, token)
        M.inc("gigtix_logins_total")
        S.ok("web", "login")
    except Exception as e:
        S.fail("web", "login", e)


RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


async def checkout() -> None:
    t = time.perf_counter()
    order = secrets.token_hex(6)
    event = HEADLINER if random.random() < 0.7 else random.choice(EVENTS[1:])
    holds, co = r("holds"), r("checkout")
    try:
        seat = None
        for s in random.sample(HOT_SEATS, 6):
            if await holds.exists(f"sold:{event}:{s}"):
                continue
            if await holds.set(f"hold:{event}:{s}", order, nx=True, px=LOCK_TTL_MS):
                seat = s
                break
        if seat is None:
            M.inc("gigtix_checkouts_total", 'result="seat_taken"')
            S.counts["checkout"]["seat_taken"] += 1
            return
        S.ok("holds", "hold")
        # The payment provider: usually a few hundred milliseconds.
        slow = S.chaos["checkout"]["payment_slow_ms"]
        await asyncio.sleep((slow / 1000 + random.uniform(-0.3, 0.3)) if slow else random.uniform(0.2, 0.6))
        await co.xadd("payments", {"order": order, "type": "capture", "amount": "49.00"}, maxlen=20000, approximate=True)
        M.inc("gigtix_payments_total")
        prev = await co.set(f"sold:{event}:{seat}", order, ex=SOLD_TTL, get=True)
        if prev is not None and prev != order:
            M.inc("gigtix_double_bookings_total")
            S.counts["checkout"]["double_booked"] += 1
        await co.xadd("orders", {"order": order, "event": event, "seat": seat, "email": f"fan{random.randrange(USERS)}@example.com"}, maxlen=20000, approximate=True)
        S.ledger[order] = time.time()
        while len(S.ledger) > 5000:
            S.ledger.popitem(last=False)
        if not await holds.eval(RELEASE, 1, f"hold:{event}:{seat}", order):
            M.inc("gigtix_holds_lock_lost_total")  # the hold expired while we were still working on it
            S.counts["holds"]["lock_lost"] += 1
        M.inc("gigtix_bookings_total")
        M.inc("gigtix_checkouts_total", 'result="ok"')
        S.ok("checkout", "order")
    except Exception as e:
        M.inc("gigtix_checkouts_total", 'result="error"')
        S.fail("checkout", "order", e)
    finally:
        M.observe("gigtix_checkout_duration_seconds", time.perf_counter() - t)


async def mailer_worker(name: str) -> None:
    cl = r("mailer")
    while True:
        try:
            got = await cl.xreadgroup("mailer", name, {"orders": ">"}, count=10, block=1000)
            for _stream, entries in got or []:
                if S.chaos["mailer"]["crash"] and name.startswith("worker-1"):
                    # The worker dies after reading a batch; the supervisor starts a new one under a new name.
                    S.counts["mailer"]["crashes"] += 1
                    M.inc("gigtix_mailer_crashes_total")
                    return
                for eid, _fields in entries:
                    await asyncio.sleep(0.01)  # send the email
                    await cl.xack("orders", "mailer", eid)
                    M.inc("gigtix_mailer_sent_total")
                    S.ok("mailer", "sent")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            S.fail("mailer", "read", e)
            await asyncio.sleep(0.5)


async def mailer_supervisor() -> None:
    while True:
        for slot in ("worker-1", "worker-2"):
            task = S.mailer_tasks.get(slot)
            if task is None or task.done():
                if task is not None:
                    M.inc("gigtix_mailer_restarts_total")
                    await asyncio.sleep(5)
                S.mailer_gen += 1
                # Pods get a new name when they restart (as on Kubernetes); worker-2 keeps its own.
                name = f"{slot}-{secrets.token_hex(2)}" if slot == "worker-1" else slot
                S.mailer_tasks[slot] = asyncio.create_task(mailer_worker(name))
        await asyncio.sleep(1)


async def trending_job() -> None:
    while True:
        await asyncio.sleep(5)
        try:
            await r("trending").zrevrange("trending", 0, 9, withscores=True)
            S.ok("trending", "top10")
        except Exception as e:
            S.fail("trending", "top10", e)


async def reports_job() -> None:
    last = 0.0
    while True:
        await asyncio.sleep(1)
        c = S.chaos["reports"]
        every = float(c["every_s"]) if c["heavy"] else 120.0
        if time.time() - last < every:
            continue
        last = time.time()
        cl = r("reports")
        t = time.perf_counter()
        try:
            if c["heavy"]:
                keys = await cl.keys("*")
                await cl.hgetall("report:all-customers")
                families = collections.Counter(k.split(":", 1)[0] for k in keys)
            else:
                families: collections.Counter = collections.Counter()
                async for k in cl.scan_iter(count=1000):
                    families[k.split(":", 1)[0]] += 1
            M.inc("gigtix_reports_runs_total")
            M.g[("gigtix_report_seconds", "")] = time.perf_counter() - t
            S.ok("reports", "run")
            S.counts["reports"]["families"] = len(families)
        except Exception as e:
            S.fail("reports", "run", e)


async def ledger_audit() -> None:
    """Orders gigtix believes it wrote, compared with what Redis holds now."""
    while True:
        await asyncio.sleep(15)
        try:
            entries = await r("audit").xrevrange("orders", count=5000)
            present = {f.get("order") for _, f in entries}
            cutoff = time.time() - 5
            oldest = time.time() - 600
            for oid, t in list(S.ledger.items()):
                if oldest < t < cutoff and oid not in present:
                    S.lost.add(oid)
            M.g[("gigtix_orders_lost", "")] = len(S.lost)
        except Exception as e:
            S.fail("checkout", "audit", e)


async def master_watch() -> None:
    while True:
        await asyncio.sleep(1)
        try:
            addr = await S.sentinel.discover_master("lab")
            if S.master_addr and addr != S.master_addr:
                M.inc("gigtix_redis_failovers_total")
                log.info("primary moved: %s -> %s", S.master_addr, addr)
            S.master_addr = addr
            await S.sb.refresh_roles()
        except Exception as e:
            S.fail("redis", "discover", e)


async def stall_loop() -> None:
    """While redis-stall is on: now and then, the primary is slow to answer one of checkout's XADD payments."""
    while True:
        await asyncio.sleep(random.uniform(4, 9))
        try:
            await S.sb.op("hold", {"node": S.sb.current_primary_name(), "cmd": "XADD", "key": "payments", "client": "gigtix-checkout", "ms": S.chaos["checkout"]["stall_ms"], "count": 1})
        except Exception as e:
            S.fail("redis", "stall", e)


async def loadgen() -> None:
    """About 30 page views, 4 logins and 1 checkout a second (page views scale with the rate)."""
    next_t = time.monotonic()
    tick = 0.1
    inflight: set[asyncio.Task] = set()
    while True:
        next_t += tick
        await asyncio.sleep(max(0, next_t - time.monotonic()))
        if not S.ready:
            continue
        rate = float(S.chaos["web"]["rate"])
        jobs = []
        for _ in range(int(rate * tick) + (1 if random.random() < (rate * tick) % 1 else 0)):
            jobs.append(page_view())
        if random.random() < 4 * tick * rate / 30:
            jobs.append(login())
        if random.random() < 1 * tick * max(rate, 1) / 30:
            jobs.append(checkout())
        for j in jobs:
            if len(inflight) > 400:  # don't pile up forever when Redis stalls
                j.close()
                M.inc("gigtix_loadgen_dropped_total")
                continue
            task = asyncio.create_task(j)
            inflight.add(task)
            task.add_done_callback(inflight.discard)


# ------------------------------------------------------------------ setup and reset

async def seed() -> dict:
    """Customer profiles, the trending board, the mailer's group, and a session for everyone browsing."""
    cl = await admin(S.sb.current_primary_name())
    try:
        p = cl.pipeline(transaction=False)
        for i, (user, _tok) in enumerate(S.sessions):
            token = secrets.token_hex(12)
            S.sessions[i] = (user, token)
            p.set(f"session:{token}", str(user), ex=SESSION_TTL)
        await p.execute()
        if await cl.exists("user:0") and await cl.exists(f"user:{USERS - 1}"):
            return {"sessions": len(S.sessions)}
        p = cl.pipeline(transaction=False)
        for i in range(USERS):
            p.set(f"user:{i}", f"fan{i}")
            if i % 5000 == 4999:
                await p.execute()
                p = cl.pipeline(transaction=False)
        await p.execute()
        for e in EVENTS:
            await cl.zadd("trending", {e: random.randint(0, 50)})
        with contextlib.suppress(aioredis.ResponseError):
            await cl.xgroup_create("orders", "mailer", id="$", mkstream=True)
        return {"sessions": len(S.sessions), "profiles": USERS}
    finally:
        await cl.aclose()


async def warm() -> dict:
    """Render every event page once, so a fresh start does not begin with a stampede."""
    for e in EVENTS:
        await render_page(e, None)
    return {"pages": len(EVENTS)}


async def apply_config(policy: str) -> None:
    for n in S.sb.nodes.values():
        if n.kind != "redis" or n.state != "running":
            continue
        cl = n.client(timeout=2)
        try:
            await cl.config_set("maxmemory-policy", policy)
        finally:
            await cl.aclose()


async def build() -> None:
    settings = LabSettings()
    settings.data_dir = Path(os.environ.get("GIGTIX_DIR", settings.data_dir.parent / "gigtix"))
    settings.per_owner = 1
    S.lab = Lab(settings)
    spec = {"topology": "sentinel", "replicas": 1,
            "config": {"maxmemory": os.environ.get("GIGTIX_MAXMEMORY", "48mb"), "maxmemory-policy": "volatile-lru", "slowlog-log-slower-than": 10000},
            "sentinel": {"down_after_ms": 3000, "failover_timeout_ms": 10000}}
    S.sb = await S.lab.create("gigtix", "gigtix", spec)
    sb = S.sb
    sentinels = [(sb.ip, n.front_port) for n in sb.nodes.values() if n.kind == "sentinel"]
    S.sentinel = Sentinel(sentinels, sentinel_kwargs={"password": sb.password, "socket_timeout": 1.0}, password=sb.password, decode_responses=True)
    for svc in ("web", "holds", "checkout", "mailer", "trending", "reports"):
        S.clients[svc] = make_client(svc, timeout={"checkout": 0.5, "mailer": 3.0, "reports": 10.0}.get(svc, 1.0))
    S.clients["console"] = make_client("console", timeout=2.0)
    # The ledger audit reads 5000 orders at a time: its own client, so it never borrows
    # checkout's tight timeout (or shows up in checkout's latency and retries).
    S.clients["audit"] = make_client("audit", timeout=5.0)
    await seed()
    await warm()
    S.master_addr = await S.sentinel.discover_master("lab")


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    async def start() -> None:
        try:
            await build()
            S.tasks += [asyncio.create_task(f()) for f in (loadgen, mailer_supervisor, trending_job, reports_job, ledger_audit, master_watch)]
            S.ready = True
            log.info("gigtix ready: primary %s", S.master_addr)
        except Exception as e:
            S.setup_error = f"{type(e).__name__}: {e}"
            log.exception("gigtix setup failed")

    boot = asyncio.create_task(start())
    yield
    boot.cancel()
    for t in S.tasks:
        t.cancel()
    if S.lab:
        await S.lab.close()


app = FastAPI(title="gigtix", lifespan=lifespan)


def stats(svc: str) -> dict:
    now = time.time()
    rate = sum(1 for t in S.recent[svc] if t > now - 10) / 10
    changed = {k: v for k, v in S.chaos[svc].items() if v != DEFAULTS[svc].get(k)}
    faults = {k: v for k, v in changed.items() if k not in ("rate", "ttl_s", "stall_ms", "every_s", "for_s")}
    out = {"role": "loadgen" if svc == "web" else svc, "rate_per_s": round(rate, 1), "counts": dict(S.counts[svc]), "chaos": changed,
           "last_error": S.errors[svc], "uptime_s": round(now - S.started), "ready": S.ready, "active": bool(faults)}
    if S.setup_error:
        out["setup_error"] = S.setup_error
    if svc == "redis" and S.sb:
        out["nodes"] = [{"name": n.name, "kind": n.kind, "role": n.role, "state": n.state} for n in S.sb.nodes.values()]
        out["primary"] = S.sb.current_primary_name()
    if svc == "mailer":
        out["workers"] = sorted(S.mailer_tasks)
    if svc == "checkout":
        out["orders_lost"] = len(S.lost)
    return out


def known(svc: str) -> str:
    if svc not in SERVICES:
        raise HTTPException(404, f"no service {svc}")
    return svc


@app.get("/svc/{svc}/_stats")
def get_stats(svc: str) -> dict:
    return stats(known(svc))


async def reset_service(svc: str, steps: list[dict]) -> None:
    async def step(name: str, coro) -> None:
        try:
            res = await coro
            steps.append({"step": name, "ok": True} | (res if isinstance(res, dict) else {}))
        except Exception as e:
            steps.append({"step": name, "ok": False, "error": f"{type(e).__name__}: {e}"[:240]})

    rate = S.chaos[svc].get("rate")
    S.chaos[svc] = dict(DEFAULTS[svc])
    if rate is not None:
        S.chaos[svc]["rate"] = rate  # traffic is the load generator's, not a fault
    if svc == "web":
        await step("maxmemory-policy volatile-lru", apply_config("volatile-lru"))
        await step("profiles and sessions", seed())
        # Rewrite the cached pages in place (a flush would leave every page missing at
        # once while traffic runs: the stampede this reset is meant to end).
        await step("refresh cached pages", refresh_pages())
    if svc == "checkout":
        if S.stall_task:
            S.stall_task.cancel()
            S.stall_task = None
        await step("clear held replies", S.sb.op("heal", {}))
    if svc == "mailer":
        await step("restart workers and claim their entries", restart_mailer())
    if svc == "reports":
        await step("remove the report hash", r("reports").delete("report:all-customers"))
    if svc == "redis":
        await step("heal the network", S.sb.op("heal", {}))
        await step("original primary back", restore_primary())
        S.lost.clear()
        M.g[("gigtix_orders_lost", "")] = 0


async def refresh_pages() -> dict:
    """Rebuild every event page part with a fresh (jittered) TTL, then drop per-visitor pages."""
    cl = r("web")
    for e in EVENTS:
        rows = await asyncio.gather(*(eventdb_query(e) for _ in FRAGMENTS))
        p = cl.pipeline(transaction=False)
        for f, row in zip(FRAGMENTS, rows):
            p.set(f"page:{e}{f}", row["body"], ex=page_ttl())
        await p.execute()
    dropped = 0
    async for k in cl.scan_iter("page:*:u*", count=1000):
        await cl.unlink(k)
        dropped += 1
    return {"pages": len(EVENTS) * len(FRAGMENTS), "per_visitor_dropped": dropped}


async def flush_pages() -> dict:
    cl = r("web")
    n = 0
    async for k in cl.scan_iter("page:*", count=1000):
        await cl.unlink(k)
        n += 1
    return {"flushed": n}


async def restart_mailer() -> dict:
    for t in S.mailer_tasks.values():
        t.cancel()
    S.mailer_tasks.clear()
    cl = r("mailer")
    claimed = 0
    start = "0-0"
    while True:
        start, entries, *_ = await cl.xautoclaim("orders", "mailer", "worker-2", 0, start, count=500)
        for eid, _ in entries:
            await cl.xack("orders", "mailer", eid)
            claimed += 1
        if start in ("0-0", b"0-0"):
            break
    # Forget consumers that no longer exist.
    for c in await cl.xinfo_consumers("orders", "mailer"):
        if c["name"] != "worker-2" and c["pending"] == 0:
            await cl.xgroup_delconsumer("orders", "mailer", c["name"])
    return {"claimed": claimed}


async def restore_primary() -> dict:
    deadline = time.time() + 40
    asked = False
    while time.time() < deadline:
        addr = await S.sentinel.discover_master("lab")
        orig = S.sb.nodes[S.original_primary]
        if addr[1] == orig.front_port:
            # Both Sentinels' view agrees and the replica is linked again.
            rep = next(n for n in S.sb.nodes.values() if n.kind == "redis" and n.name != S.original_primary)
            cl = rep.client(timeout=2)
            try:
                info = await cl.info("replication")
            finally:
                await cl.aclose()
            if info.get("master_link_status") == "up":
                await S.sb.refresh_roles()
                return {"primary": S.original_primary}
        elif not asked:
            await asyncio.sleep(3)  # let the old primary rejoin as a replica first
            await S.sb.op("failover", {})
            asked = True
        await asyncio.sleep(1)
    raise RuntimeError("the original primary did not come back within 40 s")


async def partition(for_s: float) -> None:
    node = S.sb.current_primary_name()
    await S.sb.op("isolate", {"node": node})
    log.info("primary %s isolated for %ss", node, for_s)
    try:
        await asyncio.sleep(for_s)
    finally:
        await S.sb.op("heal", {"node": node})
        log.info("primary %s healed", node)


@app.post("/svc/{svc}/_chaos")
async def chaos(svc: str, body: dict) -> dict:
    known(svc)
    if not S.ready:
        raise HTTPException(503, S.setup_error or "gigtix is still starting")
    steps: list[dict] = []
    if body.get("reset"):
        await reset_service(svc, steps)
        out = stats(svc)
        out["steps"] = steps
        out["ok"] = all(s["ok"] for s in steps)
        return out
    for k, v in body.items():
        if k in DEFAULTS[svc]:
            S.chaos[svc][k] = v
    c = S.chaos[svc]
    if svc == "web" and "eviction_allkeys" in body:
        await apply_config("allkeys-lru" if c["eviction_allkeys"] else "volatile-lru")
    if svc == "web" and body.get("ttl_sync"):
        steps.append({"step": "flush cached pages", "ok": True} | await flush_pages())
    if svc == "checkout" and "redis_stall" in body:
        if c["redis_stall"] and not S.stall_task:
            S.stall_task = asyncio.create_task(stall_loop())
        elif not c["redis_stall"] and S.stall_task:
            S.stall_task.cancel()
            S.stall_task = None
    if svc == "reports" and body.get("heavy"):
        cl = r("reports")
        if not await cl.exists("report:all-customers"):
            p = cl.pipeline(transaction=False)
            for i in range(0, 100_000, 5000):
                p.hset("report:all-customers", mapping={f"c{j}": "1" for j in range(i, i + 5000)})
            await p.execute()
    if svc == "redis" and body.get("partition"):
        if S.heal_task and not S.heal_task.done():
            raise HTTPException(409, "a partition is already in progress")
        S.heal_task = asyncio.create_task(partition(float(c["for_s"])))
    out = stats(svc)
    out["steps"] = steps
    return out


class LoadBody(BaseModel):
    rps: float


@app.post("/svc/{svc}/_load")
def load(svc: str, body: LoadBody) -> dict:
    if svc != "web":
        raise HTTPException(400, "only web generates load")
    S.chaos["web"]["rate"] = max(0.0, min(body.rps, 80.0))
    return stats("web")


class ConsoleBody(BaseModel):
    line: str


@app.post("/console")
async def console(body: ConsoleBody) -> dict:
    if not S.ready:
        return {"ok": False, "output": "(error) gigtix is still starting"}
    clients: dict[str, Any] = {"primary": S.clients["console"]}
    replica = next((n for n in S.sb.nodes.values() if n.kind == "redis" and n.role == "replica" and n.state == "running"), None)
    sentinel = next((n for n in S.sb.nodes.values() if n.kind == "sentinel" and n.state == "running"), None)
    opened = []
    if replica:
        clients["replica"] = aioredis.Redis(host=S.sb.ip, port=replica.front_port, password=S.sb.password, decode_responses=True, socket_timeout=2, client_name="gigtix-console")
        opened.append(clients["replica"])
    if sentinel:
        clients["sentinel"] = aioredis.Redis(host=S.sb.ip, port=sentinel.front_port, password=S.sb.password, decode_responses=True, socket_timeout=2)
        opened.append(clients["sentinel"])
    try:
        return await rconsole.run_line(body.line[:500], clients)
    finally:
        for c in opened:
            await c.aclose()


# ------------------------------------------------------------------ exporter

INFO_FIELDS = {
    "used_memory": ("redis_memory_used_bytes", "gauge"), "maxmemory": ("redis_memory_max_bytes", "gauge"),
    "evicted_keys": ("redis_evicted_keys_total", "counter"), "expired_keys": ("redis_expired_keys_total", "counter"),
    "keyspace_hits": ("redis_keyspace_hits_total", "counter"), "keyspace_misses": ("redis_keyspace_misses_total", "counter"),
    "connected_clients": ("redis_connected_clients", "gauge"), "total_commands_processed": ("redis_commands_processed_total", "counter"),
    "instantaneous_ops_per_sec": ("redis_instantaneous_ops_per_sec", "gauge"), "blocked_clients": ("redis_blocked_clients", "gauge"),
    "mem_fragmentation_ratio": ("redis_mem_fragmentation_ratio", "gauge"), "connected_slaves": ("redis_connected_replicas", "gauge"),
    "master_repl_offset": ("redis_replication_offset", "gauge"),
}


async def exporter() -> list[str]:
    rows: dict[str, list[str]] = collections.defaultdict(list)
    types: dict[str, str] = {}
    for n in S.sb.nodes.values():
        lab = f'node="{n.name}"'
        if n.kind != "redis":
            continue
        cl = n.client(timeout=1)
        try:
            info = await cl.info()
            rows["redis_up"].append(f"redis_up{{{lab}}} 1")
            role = "primary" if info.get("role") == "master" else "replica"
            rows["redis_instance_info"].append(f'redis_instance_info{{{lab},role="{role}",maxmemory_policy="{info.get("maxmemory_policy")}"}} 1')
            for f, (name, typ) in INFO_FIELDS.items():
                if f in info:
                    types[name] = typ
                    rows[name].append(f"{name}{{{lab}}} {info[f]}")
            db = info.get("db0")
            rows["redis_db_keys"].append(f"redis_db_keys{{{lab}}} {db.get('keys', 0) if isinstance(db, dict) else 0}")
            if role == "replica":
                rows["redis_master_link_up"].append(f"redis_master_link_up{{{lab}}} {1 if info.get('master_link_status') == 'up' else 0}")
            rows["redis_slowlog_length"].append(f"redis_slowlog_length{{{lab}}} {await cl.slowlog_len()}")
            if role == "primary":
                for stream in ("orders", "payments"):
                    with contextlib.suppress(Exception):
                        rows["redis_stream_length"].append(f'redis_stream_length{{{lab},stream="{stream}"}} {await cl.xlen(stream)}')
                with contextlib.suppress(Exception):
                    for g in await cl.xinfo_groups("orders"):
                        rows["redis_stream_pending"].append(f'redis_stream_pending{{{lab},stream="orders",group="{g["name"]}"}} {g["pending"]}')
                        rows["redis_stream_group_consumers"].append(f'redis_stream_group_consumers{{{lab},stream="orders",group="{g["name"]}"}} {g["consumers"]}')
        except Exception:
            rows["redis_up"].append(f"redis_up{{{lab}}} 0")
        finally:
            await cl.aclose()
    out = []
    for name, lines in rows.items():
        out.append(f"# TYPE {name} {types.get(name, 'gauge')}")
        out += lines
    return out


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics() -> str:
    text = M.text()
    if S.ready:
        text += "\n".join(await exporter()) + "\n"
    text += f"# TYPE gigtix_load_rate gauge\ngigtix_load_rate {S.chaos['web']['rate']}\n"
    return text


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": S.ready, "setup_error": S.setup_error}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8095")), log_level="warning")
