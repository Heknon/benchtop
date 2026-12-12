"""Checks for Kafka lessons: they grade what the cluster holds and what the program did.

Every check observes behaviour: the records on the run's topics as an admin reads
them (read_committed or not), topic configuration, offsets and last stable
offsets, consumer groups' committed offsets and membership history, rows the
program stored in the lab sink, the schema registry, the Connect worker, files a
connector wrote, the client statistics the program emitted, and the program's
output. None reads the learner's source. Messages say what was seen, never the fix.
"""

from __future__ import annotations

import json
import re
import struct
import time
from collections import Counter, defaultdict
from typing import Any, Awaitable, Callable

import httpx

from .admin import decode

PASS, FAIL, PENDING = "pass", "fail", "pending"
DEFERRED = {"query", "answer", "backend"}


def result(check: dict, status: str, detail: str = "") -> dict:
    return {"id": check.get("id"), "title": check.get("title"), "type": check.get("type"), "status": status, "detail": detail}


def hint(check: dict) -> str:
    return (" " + check["hint"]) if check.get("hint") else ""


def _fmt(items: list, limit: int = 5) -> str:
    items = list(dict.fromkeys(str(i) for i in items))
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
        try:
            return float(actual) == float(expected)
        except (TypeError, ValueError):
            return False
    return str(actual) == str(expected)


def _count(n: int, spec: Any, default_min: int = 1) -> tuple[bool, str]:
    if spec is None:
        spec = {"min": default_min}
    if isinstance(spec, str):  # ">=200", "<5", ">0", "12"
        m = re.fullmatch(r"\s*(>=|<=|>|<|==)?\s*(\d+)\s*", spec)
        if not m:
            raise ValueError(f"bad count {spec!r}")
        op, v = m.group(1) or "==", int(m.group(2))
        spec = {">=": {"min": v}, ">": {"min": v + 1}, "<=": {"min": 0, "max": v}, "<": {"min": 0, "max": v - 1}, "==": {"min": v, "max": v}}[op]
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


def _subset(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict) and not set(expected) <= {"gt", "gte", "lt", "lte", "eq", "min", "max"}:
        return isinstance(actual, dict) and all(k in actual and _subset(actual[k], v) for k, v in expected.items())
    return _match(actual, expected)


def field_of(rec: dict, path: str | None) -> Any:
    """``key``, ``value``, ``partition``, ``offset``, ``timestamp``, ``header:<name>`` or a
    dotted path into the JSON value (``order_id``, ``payment.amount``)."""
    if path in (None, "value"):
        return rec["v"]
    if path in ("key", "partition", "offset", "timestamp"):
        return rec["k"] if path == "key" else rec[path]
    if path.startswith("header:"):
        name = path[7:]
        for k, v in rec["headers"]:
            if k == name:
                return v.decode(errors="replace") if isinstance(v, bytes) else v
        return None
    if path.startswith("value."):
        path = path[6:]
    cur = rec["v"]
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def murmur2(data: bytes) -> int:
    """org.apache.kafka.common.utils.Utils#murmur2, as the Java client's partitioner uses it."""
    seed, m, r = 0x9747B28C, 0x5BD1E995, 24
    length = len(data)
    h = (seed ^ length) & 0xFFFFFFFF
    i = 0
    while length - i >= 4:
        k = struct.unpack_from("<I", data, i)[0]
        k = (k * m) & 0xFFFFFFFF
        k ^= k >> r
        k = (k * m) & 0xFFFFFFFF
        h = (h * m) & 0xFFFFFFFF
        h ^= k
        i += 4
    rest = length - i
    if rest == 3:
        h ^= data[i + 2] << 16
    if rest >= 2:
        h ^= data[i + 1] << 8
    if rest >= 1:
        h ^= data[i]
        h = (h * m) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * m) & 0xFFFFFFFF
    h ^= h >> 15
    return h


def java_partition(key: bytes, partitions: int) -> int:
    return (murmur2(key) & 0x7FFFFFFF) % partitions


def _stdout(ctx: dict) -> str:
    return "\n".join(o["text"] for o in ctx.get("output", []) if o.get("stream") == "stdout")


def _json_lines(ctx: dict) -> list:
    out = []
    for line in _stdout(ctx).splitlines():
        line = re.sub(r"^\[\d+\] ", "", line.strip())
        if line.startswith("{") or line.startswith("["):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


# ------------------------------------------------------------------ registry

Check = Callable[[dict, Any, dict], Awaitable[dict]]
CHECKS: dict[str, Check] = {}


def check(name: str):
    def deco(fn: Check) -> Check:
        CHECKS[name] = fn
        return fn
    return deco


async def _records(c: dict, run, ctx: dict, topic_key: str = "topic") -> tuple[str, list[dict]]:
    lc = ctx["lc"]
    name = run.topic(c.get(topic_key))
    raw = await lc.admin.read(name, committed=c.get("isolation", "read_uncommitted") == "read_committed")
    recs = [{"k": decode(r["key"]), "v": decode(r["value"]), "raw_key": r["key"], "raw_value": r["value"], "partition": r["partition"],
             "offset": r["offset"], "timestamp": r["timestamp"], "timestamp_type": r["timestamp_type"], "headers": r["headers"]} for r in raw]
    where = c.get("where")
    if where:
        recs = [r for r in recs if all(_match(field_of(r, k), v) for k, v in where.items())]
    return name, recs


# ------------------------------------------------------------------ records

@check("records")
async def records(c: dict, run, ctx: dict) -> dict:  # noqa: C901 - one check, many optional properties
    name, recs = await _records(c, run, ctx)
    short = run.short(name)
    iso = " (read_committed)" if c.get("isolation") == "read_committed" else ""
    ok, want = _count(len(recs), c.get("count"), 1)
    if not ok:
        return result(c, FAIL, (c.get("fail") or f"`{short}` holds {len(recs)} matching record(s){iso}; expected {want}.") + hint(c))
    if "keys" in c:
        n = len({json.dumps(r["k"], sort_keys=True, default=str) for r in recs})
        ok, want = _count(n, c["keys"])
        if not ok:
            return result(c, FAIL, f"`{short}` has {n} distinct key(s); expected {want}." + hint(c))
    if c.get("keyed"):
        nulls = sum(1 for r in recs if r["raw_key"] is None)
        if nulls:
            return result(c, FAIL, f"{nulls} of {len(recs)} records on `{short}` have no key." + hint(c))
    if c.get("unique"):
        f = c["unique"]
        counts = Counter(json.dumps(field_of(r, f), sort_keys=True, default=str) for r in recs)
        dups = [k for k, n in counts.items() if n > 1]
        if dups:
            return result(c, FAIL, (c.get("fail") or f"{len(dups)} value(s) of `{f}` appear more than once on `{short}`{iso}, for example {_fmt(dups, 3)}.") + hint(c))
    if c.get("sequence"):  # every value 0..N-1 (or the given range) of a field present
        f = c["sequence"]
        seen = {field_of(r, f) for r in recs}
        lo, hi = int(c.get("from", 0)), int(c.get("to", len(recs) - 1 if not c.get("expect") else int(c["expect"]) - 1))
        missing = [i for i in range(lo, hi + 1) if i not in seen and str(i) not in seen]
        if missing:
            return result(c, FAIL, (c.get("fail") or f"{len(missing)} value(s) of `{f}` between {lo} and {hi} are missing from `{short}`, for example {_fmt(missing, 4)}.") + hint(c))
    if c.get("one_partition_per_key"):
        parts: dict[str, set] = defaultdict(set)
        for r in recs:
            parts[json.dumps(r["k"], default=str)].add(r["partition"])
        split = [k for k, ps in parts.items() if len(ps) > 1]
        if split:
            return result(c, FAIL, f"{len(split)} key(s) are spread over more than one partition of `{short}`, for example {_fmt(split, 3)}." + hint(c))
    if c.get("ordered_by"):  # per key, in offset order within a partition, the field never goes down
        f = c["ordered_by"]
        last: dict[str, Any] = {}
        bad = []
        for r in sorted(recs, key=lambda r: (r["partition"], r["offset"])):
            k = json.dumps(r["k"], default=str)
            v = field_of(r, f)
            if k in last and v is not None and last[k] is not None and v < last[k]:
                bad.append(r["k"])
            last[k] = v
        if bad:
            return result(c, FAIL, f"For {len(set(map(str, bad)))} key(s) on `{short}`, `{f}` goes backwards in the log, for example {_fmt(bad, 3)}." + hint(c))
    if c.get("partitioner") == "murmur2":
        n = len({r["partition"] for r in recs}) and (await ctx["lc"].admin.describe_topic(name))["partitions"]
        wrong = [r["k"] for r in recs if r["raw_key"] is not None and java_partition(r["raw_key"], n) != r["partition"]]
        if wrong:
            return result(c, FAIL, (c.get("fail") or f"{len(wrong)} of {len(recs)} records are not on the partition the Java client would choose for their key, for example {_fmt(wrong, 3)}.") + hint(c))
    for h in c.get("headers", []):
        missing = [r["offset"] for r in recs if field_of(r, f"header:{h}") is None]
        if missing:
            return result(c, FAIL, f"{len(missing)} of {len(recs)} records on `{short}` have no `{h}` header." + hint(c))
    for f, spec in (c.get("fields") or {}).items():  # every record's field matches
        bad = [field_of(r, f) for r in recs if not _match(field_of(r, f), spec)]
        if bad:
            return result(c, FAIL, (c.get("fail") or f"{len(bad)} of {len(recs)} records on `{short}` have a `{f}` that is not as expected, for example {_fmt(bad, 3)}.") + hint(c))
    if c.get("timestamp_from"):  # record timestamp equals a field of the value (ms)
        f = c["timestamp_from"]
        bad = [r["offset"] for r in recs if str(field_of(r, f)) != str(r["timestamp"])]
        if bad:
            return result(c, FAIL, f"{len(bad)} of {len(recs)} records on `{short}` carry a timestamp that is not their `{f}`." + hint(c))
    if c.get("format"):
        fmt = c["format"]
        bad = []
        for r in recs:
            v = r["raw_value"] or b""
            if fmt == "json" and not isinstance(r["v"], (dict, list)):
                bad.append(r["offset"])
            elif fmt == "registry" and not (len(v) > 5 and v[0] == 0):
                bad.append(r["offset"])
            elif fmt == "utf8-key" and r["raw_key"] is not None:
                try:
                    r["raw_key"].decode()
                except UnicodeDecodeError:
                    bad.append(r["offset"])
        if bad:
            what = {"json": "JSON", "registry": "Schema Registry framed (magic byte 0, then a 4-byte schema id)", "utf8-key": "keyed with UTF-8 text"}[fmt]
            return result(c, FAIL, f"{len(bad)} of {len(recs)} records on `{short}` are not {what}." + hint(c))
        if fmt == "registry" and recs:
            ids = sorted({struct.unpack(">I", (r["raw_value"] or b"\0" * 5)[1:5])[0] for r in recs})
            unknown = []
            for sid in ids:
                try:
                    resp = await ctx["lc"].http.get(f"{ctx['lc'].s.registry_url}/schemas/ids/{sid}", timeout=5)
                    if resp.status_code != 200:
                        unknown.append(sid)
                except httpx.HTTPError:
                    unknown.append(sid)
            if unknown:
                return result(c, FAIL, f"Records on `{short}` name schema id(s) {_fmt(unknown)} that the registry does not know." + hint(c))
    if "max_partition_share" in c and recs:
        top_p, top_n = Counter(r["partition"] for r in recs).most_common(1)[0]
        share = top_n / len(recs)
        if share > float(c["max_partition_share"]):
            return result(c, FAIL, f"Partition {top_p} of `{short}` holds {share:.0%} of the records." + hint(c))
    if c.get("in_output"):  # the program printed each record (its `in_output` field, or the value)
        out = _stdout(ctx)
        f = c["in_output"] if isinstance(c["in_output"], str) else None
        missing = [field_of(r, f) for r in recs if str(field_of(r, f) if f else (r["raw_value"] or b"").decode(errors="replace")) not in out]
        if missing:
            return result(c, FAIL, f"The output is missing {len(missing)} of the {len(recs)} records on `{short}`, for example {_fmt(missing, 3)}." + hint(c))
    return result(c, PASS, c.get("pass") or f"`{short}` holds {len(recs)} record(s){iso}, as expected.")


@check("compare")
async def compare(c: dict, run, ctx: dict) -> dict:
    """Two topics (or a topic and the sink) hold the same set of a field, one-to-one."""
    a_name, a = await _records({"topic": c["topic"], "isolation": c.get("isolation"), "where": c.get("where")}, run, ctx)
    fa = c.get("field")
    left = Counter(json.dumps(field_of(r, fa), sort_keys=True, default=str) for r in a)
    if c.get("sink"):
        fb = c.get("sink_field", fa)
        right = Counter(json.dumps(_path(row["row"], fb), sort_keys=True, default=str) for row in run.sink)
        other = "the sink"
    else:
        b_name, b = await _records({"topic": c["other"], "isolation": c.get("other_isolation", c.get("isolation"))}, run, ctx)
        fb = c.get("other_field", fa)
        right = Counter(json.dumps(field_of(r, fb), sort_keys=True, default=str) for r in b)
        other = f"`{run.short(b_name)}`"
    missing = list((left - right).elements())
    extra = list((right - left).elements())
    if not left and not c.get("allow_empty"):  # two empty sides match, and prove nothing
        return result(c, FAIL, (c.get("fail") or f"`{run.short(a_name)}` holds no records to compare.") + hint(c))
    if missing:
        return result(c, FAIL, (c.get("fail") or f"{len(missing)} of {sum(left.values())} from `{run.short(a_name)}` are missing from {other}, for example {_fmt(missing, 3)}.") + hint(c))
    if extra and not c.get("allow_extra"):
        dup = [k for k, n in right.items() if n > 1]
        why = f"{len(dup)} appear more than once, for example {_fmt(dup, 3)}" if dup else f"{len(extra)} are not in `{run.short(a_name)}`"
        return result(c, FAIL, (c.get("fail") or f"{other.capitalize() if other[0] != '`' else other} has {sum(right.values())} where `{run.short(a_name)}` has {sum(left.values())}: {why}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{other.capitalize() if other[0] != '`' else other} matches `{run.short(a_name)}` one to one ({sum(left.values())}).")


# ------------------------------------------------------------------ topics and offsets

@check("topic")
async def topic(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    if c.get("only") is not None:  # no topics under the run's prefix other than these
        names = [run.short(t) for t in await lc.admin.topics(run.prefix)]
        stray = [n for n in names if n not in c["only"]]
        if stray:
            return result(c, FAIL, (c.get("fail") or f"The run left topic(s) nobody asked for: {_fmt(stray)}.") + hint(c))
        return result(c, PASS, c.get("pass") or "No stray topics under the run's prefix.")
    name = run.topic(c.get("topic"))
    exists = name in await lc.admin.topics(name)
    if c.get("exists", True) is False:
        return result(c, PASS if not exists else FAIL, (c.get("pass") or f"`{run.short(name)}` does not exist.") if not exists else f"`{run.short(name)}` exists." + hint(c))
    if not exists:
        return result(c, FAIL, f"There is no topic `{run.short(name)}`." + hint(c))
    d = await lc.admin.describe_topic(name)
    if "partitions" in c and not _match(d["partitions"], c["partitions"]):
        return result(c, FAIL, f"`{run.short(name)}` has {d['partitions']} partition(s)." + hint(c))
    if "replication" in c and not _match(d["replication_factor"], c["replication"]):
        return result(c, FAIL, f"`{run.short(name)}` has replication factor {d['replication_factor']}." + hint(c))
    if c.get("config"):
        cfg = await lc.admin.topic_config(name)
        for k, v in c["config"].items():
            if not _match(cfg.get(k), v):
                return result(c, FAIL, f"`{run.short(name)}` has `{k}={cfg.get(k)}`." + hint(c))
        if c.get("set_on_topic"):
            src = await lc.admin.topic_config_sources(name)
            unset = [k for k in c["config"] if src.get(k) != "DYNAMIC_TOPIC_CONFIG"]
            if unset:
                return result(c, FAIL, f"`{run.short(name)}` takes `{unset[0]}={cfg.get(unset[0])}` from the broker's default, "
                              "not from a setting on the topic: another cluster would give it another value." + hint(c))
    return result(c, PASS, c.get("pass") or f"`{run.short(name)}` has {d['partitions']} partition(s), replication factor {d['replication_factor']}, and the asked configuration.")


@check("offsets")
async def offsets(c: dict, run, ctx: dict) -> dict:
    """Log start, log end and last stable offset of a topic's partitions."""
    lc = ctx["lc"]
    name = run.topic(c.get("topic"))
    short = run.short(name)
    start, end = await lc.admin.offsets(name, "earliest"), await lc.admin.offsets(name, "latest")
    if c.get("stable"):  # no open transaction holds the last stable offset below the end
        lso = await lc.admin.offsets(name, "latest", committed=True)
        held = {p: (lso[p], end[p]) for p in end if lso.get(p, end[p]) < end[p]}
        if held:
            p, (s, e) = next(iter(held.items()))
            return result(c, FAIL, (c.get("fail") or f"Partition {p} of `{short}`: the last stable offset is {s} and the log end is {e}, so an open transaction still holds read_committed consumers back.") + hint(c))
    if "log_start" in c:
        total = sum(start.values())
        if not _match(total, c["log_start"]):
            return result(c, FAIL, f"The log start offsets of `{short}` add up to {total}." + (" " + c["fail"] if c.get("fail") else "") + hint(c))
    if "end" in c:
        total = sum(end.values())
        if not _match(total, c["end"]):
            return result(c, FAIL, f"The log end offsets of `{short}` add up to {total}." + (" " + c["fail"] if c.get("fail") else "") + hint(c))
    return result(c, PASS, c.get("pass") or f"`{short}`: log start {sum(start.values())}, log end {sum(end.values())} across {len(end)} partition(s).")


# ------------------------------------------------------------------ consumer groups

@check("group")
async def group(c: dict, run, ctx: dict) -> dict:  # noqa: C901
    lc = ctx["lc"]
    g = run.group(c.get("group"))
    short = run.short(g)
    groups = {x["group"]: x for x in await lc.admin.groups(run.prefix)}
    if c.get("exists") is False:
        return result(c, FAIL if g in groups else PASS, f"Group `{short}` exists." + hint(c) if g in groups else (c.get("pass") or f"No group `{short}`."))
    if g not in groups:
        return result(c, FAIL, (c.get("fail") or f"There is no consumer group `{short}`: nothing committed offsets for it.") + hint(c))
    committed = await lc.admin.committed(g)
    if "committed" in c:
        want = c["committed"]
        topics = c.get("topics") or ([c["topic"]] if c.get("topic") else list(run.topics))
        for t in topics:
            name = run.topic(t)
            ends = await lc.admin.offsets(name, "latest")
            for p, end in ends.items():
                got = committed.get((name, p))
                if want == "end":
                    exp = end
                elif isinstance(want, dict):
                    exp = want.get(p, want.get(str(p)))
                    if isinstance(exp, str) and exp.startswith("seeded:"):
                        exp = run.seeded.get(exp[7:], {}).get(p) if isinstance(run.seeded.get(exp[7:]), dict) else run.seeded.get(exp[7:])
                else:
                    exp = int(want)
                if exp is not None and got != exp:
                    seen = "nothing" if got is None else f"offset {got}"
                    lag = f" ({end - got} behind the end)" if got is not None and want == "end" else ""
                    return result(c, FAIL, (c.get("fail") or f"`{short}` has committed {seen} on `{run.short(name)}` partition {p}{lag}; expected {exp}.") + hint(c))
    desc = None
    if any(k in c for k in ("members", "protocol", "state", "assignor", "static")):
        desc = await lc.admin.describe_group(g)
        if "members" in c and not _count(len(desc["members"]), c["members"], 0)[0]:
            return result(c, FAIL, f"`{short}` has {len(desc['members'])} member(s) now; expected {_count(len(desc['members']), c['members'], 0)[1]}." + hint(c))
        if "protocol" in c and desc["type"].lower() != str(c["protocol"]).lower():  # classic | consumer | share
            return result(c, FAIL, f"`{short}` is a {desc['type'].lower()} group." + hint(c))
        if "state" in c and desc["state"].lower() != str(c["state"]).lower():
            return result(c, FAIL, f"`{short}` is {desc['state'].lower()}." + hint(c))
        if "assignor" in c and not _match(desc["assignor"], c["assignor"]):
            return result(c, FAIL, f"`{short}` uses the `{desc['assignor']}` assignor." + hint(c))
    hist = run.history.get(g, [])
    if "rebalances" in c:  # assignment changes the lab saw while the program ran
        changes = assignment_changes(hist)
        if not _count(changes, c["rebalances"], 0)[0]:
            return result(c, FAIL, (c.get("fail") or f"The lab saw `{short}`'s assignment change {changes} time(s) while the program ran.") + hint(c))
    if c.get("stable_assignment"):  # no partition moved between members whose instance stayed
        moved = moved_partitions(hist)
        if moved:
            return result(c, FAIL, (c.get("fail") or f"Partition(s) {_fmt(moved)} moved to another member during the restart.") + hint(c))
    return result(c, PASS, c.get("pass") or f"`{short}` is as expected.")


def assignment_changes(hist: list[dict]) -> int:
    seen, last = 0, None
    for s in hist:
        a = sorted(tuple(m["assignment"]) for m in s["members"] if m["assignment"])
        if not a:
            continue
        if last is not None and a != last:
            seen += 1
        last = a
    return seen


def moved_partitions(hist: list[dict]) -> list[str]:
    owner: dict[tuple, str] = {}
    moved = set()
    for s in hist:
        for m in s["members"]:
            who = m.get("instance") or m.get("client_id") or m["id"]
            for tp in m["assignment"]:
                tp = tuple(tp)
                if tp in owner and owner[tp] != who:
                    moved.add(f"{tp[0].rsplit('.', 1)[-1]}-{tp[1]}")
                owner[tp] = who
    return sorted(moved)


# ------------------------------------------------------------------ the sink (side effects)

def _path(row: Any, path: str | None) -> Any:
    """A dotted path into a sink row (``order.id``); the whole row for None or ``row``."""
    if path in (None, "row"):
        return row
    cur = row
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


@check("sink")
async def sink(c: dict, run, ctx: dict) -> dict:
    rows = [r for r in run.sink if all(_match(_path(r["row"], k), v) for k, v in (c.get("where") or {}).items())]
    ok, want = _count(len(rows), c.get("count"), 1)
    if not ok:
        return result(c, FAIL, (c.get("fail") or f"The sink holds {len(rows)} row(s); expected {want}.") + hint(c))
    if c.get("unique"):
        f = c["unique"]
        counts = Counter(json.dumps(_path(r["row"], f), default=str) for r in rows)
        dups = [k for k, n in counts.items() if n > 1]
        if dups:
            return result(c, FAIL, (c.get("fail") or f"{len(dups)} `{f}` value(s) were stored more than once, for example {_fmt(dups, 3)}.") + hint(c))
    if c.get("ordered_by"):
        key, f = c.get("key", "key"), c["ordered_by"]
        last: dict = {}
        bad = []
        for r in rows:
            k, v = _path(r["row"], key), _path(r["row"], f)
            if k in last and v is not None and v < last[k]:
                bad.append(k)
            last[k] = v
        if bad:
            return result(c, FAIL, f"For {len(set(map(str, bad)))} key(s), rows were stored out of order, for example {_fmt(bad, 3)}." + hint(c))
    if "attempts" in c:
        n = len({r["attempt"] for r in rows})
        if not _count(n, c["attempts"])[0]:
            return result(c, FAIL, f"Rows came from {n} program start(s)." + hint(c))
    return result(c, PASS, c.get("pass") or f"The sink holds {len(rows)} row(s), as expected.")


# ------------------------------------------------------------------ the program's own report

FACTS = ("earliest", "latest", "lso", "lag", "committed", "for_time", "seeded")


@check("report")
async def report(c: dict, run, ctx: dict) -> dict:
    """The program printed a JSON object; its ``field`` must equal what the checker measures.
    ``fact``: earliest | latest | lso (per partition of ``topic``), lag | committed (of ``group``
    on ``topic``), for_time (offsets of ``topic`` at ``seeded:<name>`` ms), seeded (``key``)."""
    lc = ctx["lc"]
    printed = None
    field = c.get("field") or c["fact"]
    for j in reversed(_json_lines(ctx)):
        if isinstance(j, dict) and field in j:
            printed = j[field]
            break
    if printed is None:
        return result(c, FAIL, f"No line of output is a JSON object with `{field}`." + hint(c))
    fact = c["fact"]
    name = run.topic(c.get("topic"))
    if fact in ("earliest", "latest", "lso"):
        truth = await lc.admin.offsets(name, "earliest" if fact == "earliest" else "latest", committed=fact == "lso")
    elif fact == "for_time":
        truth = await lc.admin.offsets(name, "time", at_ms=int(run.seeded[c["at"]]))
    elif fact in ("lag", "committed"):
        g = run.group(c.get("group"))
        com = await lc.admin.committed(g)
        ends = await lc.admin.offsets(name, "latest")
        truth = {p: (ends[p] - com.get((name, p), 0)) if fact == "lag" else com.get((name, p)) for p in ends}
    else:
        truth = run.seeded.get(c["key"])
    if isinstance(truth, dict):
        if not isinstance(printed, dict):
            return result(c, FAIL, f"`{field}` should map each partition to a number; the program printed {json.dumps(printed)[:80]}." + hint(c))
        got = {int(k): v for k, v in printed.items() if str(k).lstrip("-").isdigit()}
        for p, v in truth.items():
            if got.get(p) is None or int(got[p]) != int(v):
                return result(c, FAIL, (c.get("fail") or f"For partition {p} the program printed {got.get(p)}, and the cluster says {v}.") + hint(c))
        return result(c, PASS, c.get("pass") or f"Every partition's `{field}` matches what the cluster reports.")
    if not _match(printed, truth) and str(printed).strip().lower() != str(truth).strip().lower():
        return result(c, FAIL, (c.get("fail") or f"The program printed `{field}`: {json.dumps(printed)[:80]}, which is not what the lab measured.") + hint(c))
    return result(c, PASS, c.get("pass") or f"`{field}` matches what the lab measured.")


# ------------------------------------------------------------------ registry and Connect

@check("schema")
async def schema(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    subject = c.get("subject") or f"{run.topic(c.get('topic'))}-value"
    if not subject.startswith(run.prefix):
        subject = run.prefix + subject
    try:
        r = await lc.http.get(f"{lc.s.registry_url}/subjects/{subject}/versions", timeout=5)
    except httpx.HTTPError as e:
        return result(c, FAIL, f"The schema registry is unreachable ({type(e).__name__}).")
    versions = r.json() if r.status_code == 200 else []
    if not _count(len(versions), c.get("versions"), 1)[0]:
        return result(c, FAIL, (f"The registry has no subject `{run.short(subject)}`." if not versions else f"`{run.short(subject)}` has {len(versions)} version(s).") + hint(c))
    latest = (await lc.http.get(f"{lc.s.registry_url}/subjects/{subject}/versions/latest", timeout=5)).json()
    sch = json.loads(latest.get("schema", "{}")) if isinstance(latest.get("schema"), str) else latest.get("schema", {})
    names = [f["name"] for f in sch.get("fields", [])] if isinstance(sch, dict) else []
    for f in c.get("fields", []):
        if f not in names:
            return result(c, FAIL, f"The latest schema of `{run.short(subject)}` has no field `{f}` (it has {_fmt(names)})." + hint(c))
    if c.get("compatibility"):
        rc = await lc.http.get(f"{lc.s.registry_url}/config/{subject}", timeout=5)
        level = (rc.json() or {}).get("compatibilityLevel") if rc.status_code == 200 else None
        if str(level).upper() != str(c["compatibility"]).upper():
            return result(c, FAIL, f"`{run.short(subject)}` has compatibility {level or 'not set (the global default)'}." + hint(c))
    return result(c, PASS, c.get("pass") or f"`{run.short(subject)}` has {len(versions)} version(s).")


@check("connector")
async def connector(c: dict, run, ctx: dict) -> dict:
    lc = ctx["lc"]
    name = run.prefix + c.get("connector", (ctx["lesson"].meta.get("kafka") or {}).get("connector", "connector"))
    deadline = time.time() + float(c.get("wait_s", 0))
    while True:
        try:
            r = await lc.http.get(f"{lc.s.connect_url}/connectors/{name}/status", timeout=5)
        except httpx.HTTPError as e:
            return result(c, FAIL, f"The Connect worker is unreachable ({type(e).__name__}).")
        st = r.json() if r.status_code == 200 else None
        want = c.get("state", "RUNNING")
        tasks = [t.get("state") for t in (st or {}).get("tasks", [])]
        good = st is not None and st["connector"]["state"] == want and tasks and all(t == c.get("tasks", want) for t in tasks)
        if good or time.time() > deadline:
            break
        import asyncio

        await asyncio.sleep(1)
    if st is None:
        return result(c, FAIL, f"There is no connector `{run.short(name)}`." + hint(c))
    if not good:
        trace = next((t.get("trace", "") for t in st.get("tasks", []) if t.get("trace")), "")
        first = trace.strip().splitlines()[0][:220] if trace else ""
        return result(c, FAIL, f"`{run.short(name)}` is {st['connector']['state']} with task(s) {_fmt(tasks) or 'none'}" + (f": {first}" if first else ".") + hint(c))
    return result(c, PASS, c.get("pass") or f"`{run.short(name)}` and its {len(tasks)} task(s) are {want}.")


@check("file")
async def file_(c: dict, run, ctx: dict) -> dict:
    """A file a sink connector wrote in the run's directory on the Connect worker."""
    import asyncio

    lc = ctx["lc"]
    path = lc.run_dir(run) / c["file"]
    deadline = time.time() + float(c.get("wait_s", 10))
    lines: list[str] = []
    while True:
        lines = [ln for ln in path.read_text().splitlines()] if path.exists() else []
        if _count(len(lines), c.get("lines"), 1)[0] or time.time() > deadline:
            break
        await asyncio.sleep(1)
    ok, want = _count(len(lines), c.get("lines"), 1)
    if not ok:
        return result(c, FAIL, (c.get("fail") or (f"`{c['file']}` does not exist." if not path.exists() else f"`{c['file']}` has {len(lines)} line(s); expected {want}.")) + hint(c))
    for s in c.get("contains", []):
        if not any(s in ln for ln in lines):
            return result(c, FAIL, f"No line of `{c['file']}` contains {s!r}." + hint(c))
    return result(c, PASS, c.get("pass") or f"`{c['file']}` has {len(lines)} line(s).")


# ------------------------------------------------------------------ client statistics

def _paths(obj: Any, path: list[str]) -> list[Any]:
    if not path:
        return [obj]
    head, rest = path[0], path[1:]
    if not isinstance(obj, dict):
        return []
    if head == "*":
        return [x for v in obj.values() for x in _paths(v, rest)]
    if head == "@topic" and "topics" in obj:  # not used directly; kept for symmetry
        return []
    return _paths(obj.get(head), rest) if head in obj else []


@check("stats")
async def stats(c: dict, run, ctx: dict) -> dict:
    """librdkafka statistics the program's clients emitted through ``kafkalab.report_stats``:
    ``path`` (dotted, ``*`` for any key; ``{topic}`` is the run's topic) of the last report
    of a ``client`` type (producer | consumer), matched against ``value``."""
    kind = c.get("client")
    reps = [s for s in run.stats if not kind or s.get("type") == kind]
    if not reps:
        return result(c, FAIL, (c.get("fail") or "The program's clients emitted no statistics (set `statistics.interval.ms` and `stats_cb=kafkalab.report_stats`).") + hint(c))
    path = c["path"].replace("{topic}", run.topic(c.get("topic"))).split(".")
    vals = [v for v in _paths(reps[-1], path) if isinstance(v, (int, float))]
    if not vals:
        return result(c, FAIL, f"The statistics have no `{c['path']}`." + hint(c))
    agg = {"sum": sum, "max": max, "min": min}.get(c.get("agg", "max"), max)(vals)
    if not _match(agg, c["value"]):
        return result(c, FAIL, (c.get("fail") or f"The client's statistics show `{c['path']}` = {agg:g}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"The client's statistics show `{c['path']}` = {agg:g}.")


# ------------------------------------------------------------------ access as the run's user

@check("access")
async def access(c: dict, run, ctx: dict) -> dict:
    """The checker tries an operation with the run's credentials (``as: run``) or as a principal
    the lesson's setup created (``as: <name>`` from ``run.seeded['users']``): produce to or read
    from ``topic`` (a full name outside the prefix is allowed), and expects ``allowed``."""
    from .admin import sasl

    lc = ctx["lc"]
    who = c.get("as", "run")
    user, pw = (run.user, run.password) if who == "run" else run.seeded["users"][who]
    name = c["topic"] if "." in c["topic"] and not c["topic"].startswith(run.prefix) and c["topic"].startswith("run-") else run.topic(c["topic"])
    conf = sasl(lc.s.bootstrap, user, pw)
    err = await lc.admin.access(conf, name, c.get("op", "write"), f"{run.prefix}lab-access")
    allowed = err is None
    want = bool(c.get("allowed", False))
    label = f"{c.get('op', 'write')} to `{name}` as `{user}`"
    if allowed != want:
        why = "" if allowed else f": {err}"
        return result(c, FAIL, (c.get("fail") or f"{label.capitalize()} was {'allowed' if allowed else 'refused'}{why}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{label.capitalize()} is {'allowed' if allowed else 'refused'}, as it should be.")


# ------------------------------------------------------------------ output and exit

@check("output")
async def output(c: dict, run, ctx: dict) -> dict:
    out = _stdout(ctx) if c.get("stream", "stdout") == "stdout" else "\n".join(o["text"] for o in ctx.get("output", []) if o.get("stream") in ("stdout", "stderr"))
    if "contains" in c and str(c["contains"]) not in out:
        return result(c, FAIL, (c.get("fail") or f"The output has no {c['contains']!r}.") + hint(c))
    if "regex" in c and not re.search(c["regex"], out, re.M):
        return result(c, FAIL, (c.get("fail") or "No line of output has the expected form.") + hint(c))
    if "not_contains" in c and str(c["not_contains"]) in out:
        return result(c, FAIL, (c.get("fail") or f"The output contains {c['not_contains']!r}.") + hint(c))
    if "not_regex" in c and re.search(c["not_regex"], out, re.M):
        return result(c, FAIL, (c.get("fail") or "The output shows something it should not.") + hint(c))
    if "lines" in c:
        pat = re.compile(c.get("line_regex", r".+"))
        n = sum(1 for ln in out.splitlines() if pat.search(ln))
        ok, want = _count(n, c["lines"], 1)
        if not ok:
            return result(c, FAIL, (c.get("fail") or f"The output has {n} matching line(s); expected {want}.") + hint(c))
    if "unique_lines" in c:  # no matching line printed twice (a record processed twice)
        pat = re.compile(c["unique_lines"])
        seen = Counter(m.group(1) if m.groups() else m.group(0) for ln in out.splitlines() if (m := pat.search(ln)))
        dups = [k for k, n in seen.items() if n > 1]
        if dups:
            return result(c, FAIL, (c.get("fail") or f"{len(dups)} item(s) were printed more than once, for example {_fmt(dups, 3)}.") + hint(c))
    if "json" in c:
        found = next((j for j in reversed(_json_lines(ctx)) if isinstance(j, dict)), None)
        if found is None:
            return result(c, FAIL, "No line of output is a JSON object." + hint(c))
        if not _subset(found, c["json"]):
            return result(c, FAIL, (c.get("fail") or f"The program printed {json.dumps(found)[:200]}.") + hint(c))
    if "number" in c:
        m = re.search(c["number"]["regex"], out, re.M)
        if not m:
            return result(c, FAIL, (c.get("fail") or "The output has no line with the expected number.") + hint(c))
        val = float(m.group(1).replace(",", ""))
        want = c["number"].get("value")
        if want is not None and not _match(val, want):
            return result(c, FAIL, (c.get("fail") or f"The program printed {m.group(1)}.") + hint(c))
    return result(c, PASS, c.get("pass") or "The output is as expected.")


@check("exit")
async def exit_ok(c: dict, run, ctx: dict) -> dict:
    codes = ctx.get("exit_codes") or [ctx.get("exit_code")]
    code = codes[-1]
    if c.get("nonzero"):
        if code == 0:
            return result(c, FAIL, (c.get("fail") or "The program exited 0: it carried on as if nothing was wrong.") + hint(c))
        if "within_s" in c and (ctx.get("duration_ms") or 0) / 1000 > float(c["within_s"]):
            return result(c, FAIL, f"The program took {(ctx.get('duration_ms') or 0) / 1000:.1f} s to give up." + hint(c))
        return result(c, PASS, c.get("pass") or f"The program stopped with exit code {code}.")
    want = int(c.get("code", 0))
    if code != want:
        err = [o["text"] for o in ctx.get("output", []) if o.get("stream") == "stderr"]
        last = next((ln for ln in reversed(err) if ln.strip() and not ln.startswith("%")), "")
        return result(c, FAIL, f"The program exited {code}" + (f": {last.strip()[:200]}" if last else ".") + hint(c))
    if "within_s" in c and (ctx.get("duration_ms") or 0) / 1000 > float(c["within_s"]):
        return result(c, FAIL, f"The program took {(ctx.get('duration_ms') or 0) / 1000:.1f} s." + hint(c))
    return result(c, PASS, c.get("pass") or "The program finished without an error.")


# ------------------------------------------------------------------ evaluation

async def evaluate(checks: list[dict], run, ctx: dict, only: set[str] | None = None, previous: list[dict] | None = None) -> list[dict]:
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
        except Exception as e:  # a bad check definition or a cluster hiccup shouldn't crash a run
            out.append(result(c, FAIL, f"The checker could not read the cluster: {type(e).__name__}: {str(e)[:200]}"))
    return out


def register(name: str):
    """Decorator for plugins that add check types."""
    return check(name)
