"""Unit tests for the Redis engine's grading, tap and console helpers.

The end-to-end behaviour (real redis-server, Sentinel, Cluster, sites) is covered
by courses/redis/scripts/test_lessons.py and test_mistakes.py; these pin the
pure logic those scripts rely on. The last test needs a redis-server binary and
is skipped without one.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import time
from types import SimpleNamespace

import pytest

from benchtop.engines.redis import checks as C
from benchtop.engines.redis.console import Refused, parse, run_line
from benchtop.engines.redis.tap import summarize_args


def rec(cmd, node="primary", args=(), err=None, conn=1, batch=None, **kw):
    return {"cmd": cmd, "node": node, "args": list(args), "err": err, "conn": conn, "batch": batch, **kw}


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ matching helpers

def test_match_forms():
    assert C._match("x", "*") and not C._match(None, "*")
    assert C._match("12", {"min": 10, "lt": 13}) and not C._match("9", {"min": 10})
    assert C._match("seat:4", "~^seat:") and not C._match("gig:4", "~^seat:")
    assert C._match("1", 1) and C._match(1.0, "1") is False  # strings compare as strings
    assert C._match("True", True)


def test_count_specs():
    assert C._count(0, None) == (False, "at least 1")
    assert C._count(3, 3) == (True, "")
    assert C._count(4, 3) == (False, "exactly 3")
    assert C._count(9, {"max": 5}) == (False, "at most 5")
    assert C._count(0, {"max": 0}) == (True, "")


def test_subset():
    assert C._subset({"slot": 15880, "x": 1}, {"slot": 15880})
    assert not C._subset({"slot": 1}, {"slot": 15880})
    assert C._subset({"a": {"b": 5}}, {"a": {"b": {"gte": 5}}})
    assert C._subset({}, {}) and not C._subset([], {})


# ------------------------------------------------------------------ command filters

CTX = {"records": [
    rec("SET", "node-1", ["user:1", "a"]),
    rec("SET", "node-2", ["user:2", "b"]),
    rec("SET", "node-1", ["user:3", "c"], err="MOVED 5649 127.0.0.1:7002"),
    rec("SET", "replica-1", ["order:1", "x"], err="READONLY You can't write against a read only replica."),
    rec("HELLO", "node-1", ["3"], handshake=True),
    rec("XREADGROUP", "primary", ["GROUP", "mailer", "c1"]),
]}


def test_filter_node_regex_and_err():
    f = lambda **c: len(C._filter(CTX, c))  # noqa: E731
    assert f(cmd="SET") == 4
    assert f(cmd="SET", node="node-1") == 2
    assert f(cmd="SET", node="~^node-") == 3
    assert f(cmd="SET", err="none") == 2
    assert f(cmd="SET", err="any") == 2
    assert f(cmd="SET", err="^MOVED") == 1
    assert f(cmd="SET", err="~^READONLY") == 1  # a leading ~ is accepted on err too
    assert f(cmd="SET", args=["~^user:"]) == 3
    assert f(cmd="SET", args="order:1 x") == 1
    assert f(cmd="~^X") == 1
    assert f() == 5  # handshake commands are hidden unless asked for by name
    assert f(cmd="HELLO") == 1


def test_commands_says_where_the_commands_went():
    c = {"type": "commands", "cmd": "SET", "node": "node-3", "err": "none"}
    r = run(C.commands(c, None, CTX))
    assert r["status"] == "fail"
    assert "no SET to `node-3` that succeeded" in r["detail"]
    assert "It sent 4 to node-1, node-2, replica-1 (2 failed" in r["detail"]


def test_commands_custom_fail_and_hint():
    c = {"type": "commands", "cmd": "LMOVE", "fail": "Move it atomically.", "hint": "See LMOVE."}
    r = run(C.commands(c, None, CTX))
    assert r["detail"] == "Move it atomically. See LMOVE."


def test_round_trips_count_batches():
    ctx = {"records": [rec("SET", conn=1, batch=1), rec("SET", conn=1, batch=1), rec("SET", conn=1, batch=2)]}
    assert run(C.round_trips({"type": "round_trips", "max": 2}, None, ctx))["status"] == "pass"
    assert run(C.round_trips({"type": "round_trips", "max": 1}, None, ctx))["status"] == "fail"


def test_events_only_count_this_run():
    ctx = {"events": [{"op": "kill", "t": 100.0}, {"op": "promoted", "t": 105.0}, {"op": "kill", "t": 10.0}]}
    runinfo = SimpleNamespace(started_at=99.5)
    assert run(C.events({"type": "events", "kind": "kill", "count": 1}, runinfo, ctx))["status"] == "pass"
    assert run(C.events({"type": "events", "kind": "promoted", "count": {"min": 1}}, runinfo, ctx))["status"] == "pass"


# ------------------------------------------------------------------ output checks

def out(*lines, code=0):
    return {"output": [{"stream": "stdout", "text": ln} for ln in lines], "exit_code": code}


def test_report_reads_last_json_line():
    ctx = out("starting", '{"slot": 1}', '{"slot": 15880, "double": 0}')
    assert run(C.report({"type": "report", "json": {"slot": 15880, "double": 0}}, None, ctx))["status"] == "pass"
    r = run(C.report({"type": "report", "json": {"missing": 1}}, None, ctx))
    assert r["status"] == "fail" and "no `missing`" in r["detail"]
    r = run(C.report({"type": "report", "json": {}}, None, out("no json here")))
    assert "JSON" in r["detail"]


def test_output_and_exit():
    ctx = out("hello, redis", '{"n": 3}')
    assert run(C.output({"type": "output", "contains": "hello"}, None, ctx))["status"] == "pass"
    assert run(C.output({"type": "output", "json": {"n": {"gte": 3}}}, None, ctx))["status"] == "pass"
    assert run(C.output({"type": "output", "not_contains": "b'"}, None, ctx))["status"] == "pass"
    bad = {"output": [{"stream": "stderr", "text": "redis.exceptions.ConnectionError: boom"}], "exit_code": 1}
    r = run(C.exit_ok({"type": "exit"}, None, bad))
    assert r["status"] == "fail" and "ConnectionError: boom" in r["detail"]


def test_evaluate_survives_bad_checks():
    res = run(C.evaluate([{"type": "nope"}, {"type": "exit"}, {"type": "query"}], None, out("x")))
    assert [r["status"] for r in res] == ["fail", "pass"]  # deferred types are skipped
    assert "Unknown check type" in res[0]["detail"]


# ------------------------------------------------------------------ tap

def test_summarize_args_masks_secrets_and_keeps_eight():
    assert summarize_args([b"AUTH", b"user", b"pw"]) == ["user", "***"]
    assert summarize_args([b"AUTH", b"pw"]) == ["***"]
    assert summarize_args([b"HELLO", b"3", b"AUTH", b"u", b"pw"]) == ["3", "AUTH", "u", "***"]
    assert summarize_args([b"ACL", b"SETUSER", b"app", b"on", b">secret"])[-1] == "***"
    assert summarize_args([b"CONFIG", b"SET", b"requirepass", b"x"]) == ["SET", "requirepass", "***"]
    assert len(summarize_args([b"MSET"] + [b"k"] * 20)) == 8
    assert summarize_args([b"SET", b"k", b"v" * 100])[1].endswith("...")


# ------------------------------------------------------------------ console

def test_console_refuses_writes_and_keys():
    with pytest.raises(Refused, match="SCAN"):
        parse("KEYS *")
    for line in ("SET a b", "FLUSHALL", "CONFIG SET maxmemory 1", "@sentinel GET x", "@nowhere PING"):
        with pytest.raises(Refused):
            parse(line)


def test_console_caps_ranges():
    assert parse("LRANGE q 0 -1")[1] == ["LRANGE", "q", "0", "99"]
    assert parse("XRANGE s - +")[1][-2:] == ["COUNT", "50"]
    assert parse("@replica redis-cli INFO") == ("replica", ["INFO"])


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


REDIS_SERVER = shutil.which("redis-server") or next(
    (p for p in ("/opt/redis-8.2.13/bin/redis-server", os.path.join(os.getenv("BENCHTOP_REDIS_BIN_DIR", ""), "redis-server")) if os.path.exists(p)), None)


@pytest.mark.skipif(REDIS_SERVER is None, reason="needs a redis-server binary")
def test_console_xpending_both_forms():
    import redis.asyncio as aioredis

    port = _free_port()
    proc = subprocess.Popen([REDIS_SERVER, "--port", str(port), "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 0.1).close()
                break
            except OSError:
                time.sleep(0.1)

        async def go():
            c = aioredis.Redis(port=port, decode_responses=True)
            await c.xadd("orders", {"a": 1})
            await c.xgroup_create("orders", "mailer", "0")
            await c.xreadgroup("mailer", "c1", {"orders": ">"})
            summary = await run_line("XPENDING orders mailer", {"primary": c})
            detail = await run_line("XPENDING orders mailer - + 10", {"primary": c})
            await c.aclose()
            return summary, detail

        summary, detail = asyncio.run(go())
        assert summary["ok"] and '"pending"' in summary["output"]
        assert detail["ok"] and '"times_delivered"' in detail["output"]
    finally:
        proc.terminate()
        proc.wait(5)
