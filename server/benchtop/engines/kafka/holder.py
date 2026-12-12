"""Clients a run needs alive for a while, each in a process of its own.

``txn-open`` writes records in a transaction and leaves it open (a hanging
transaction that holds back the last stable offset). ``member`` joins a group as one
more consumer for ``hold_s`` seconds, which makes the group rebalance. Killing the
process ends either: the broker aborts the open transaction when it times out, and
the member drops out of the group after its session timeout.

Run as ``python -m benchtop.engines.kafka.holder`` with a JSON spec on stdin. It
prints ``ready`` once the transaction is open or the member has its assignment.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import signal
import sys
import time


async def start(conf: dict, spec: dict, wait_s: float = 30) -> asyncio.subprocess.Process:
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "benchtop.engines.kafka.holder",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    proc.stdin.write(json.dumps({"conf": conf} | spec, default=_b64).encode())
    await proc.stdin.drain()
    proc.stdin.close()
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), wait_s)
    except asyncio.TimeoutError:
        line = b""
    if line.strip() != b"ready":
        stop(proc)
        raise RuntimeError(f"the lab's {spec.get('mode')} client did not start: {line.decode(errors='replace').strip() or 'timed out'}")
    return proc


def _b64(v):
    if isinstance(v, bytes):
        return {"b64": base64.b64encode(v).decode()}
    raise TypeError(type(v).__name__)


def _bytes(v):
    return base64.b64decode(v["b64"]) if isinstance(v, dict) and "b64" in v else v.encode() if isinstance(v, str) else v


def stop(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        pass


def main() -> None:
    from confluent_kafka import Consumer, Producer

    spec = json.load(sys.stdin)
    conf = spec["conf"]
    if spec["mode"] == "txn-open":
        p = Producer(conf | {"transactional.id": spec["txn_id"], "transaction.timeout.ms": int(spec.get("timeout_ms", 600000))})
        p.init_transactions(20)
        p.begin_transaction()
        for r in spec["records"]:
            p.produce(spec["topic"], key=_bytes(r.get("key")), value=_bytes(r.get("value")),
                      headers=[(h[0], _bytes(h[1])) for h in r.get("headers") or []] or None)
        p.flush(20)
        print("ready", flush=True)
        while True:
            p.poll(1)
    if spec["mode"] == "member":
        c = Consumer(conf)
        got = []
        c.subscribe(spec["topics"], on_assign=lambda cons, parts: got.append(1))
        end = time.time() + float(spec.get("hold_s", 5))
        ready = False
        while time.time() < end:
            c.poll(0.2)  # takes part in the group, commits nothing
            if got and not ready:
                print("ready", flush=True)
                ready = True
        if not ready:
            print("no assignment", flush=True)
        c.close()
        return
    print(f"unknown mode {spec['mode']}", flush=True)


if __name__ == "__main__":
    main()
