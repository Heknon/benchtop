"""Experiment trials: scripted workloads the ``lab`` service runs on the lab cluster.

An experiment lesson injects ``{lab: {trial: <name>, ...params}}``; the trial runs in
a thread on topics of its own (``trial-<name>-<suffix>``, deleted by the lab's reset)
and publishes what it measures as ``orders_trial{trial="<name>",metric="<metric>"}``,
which the experiment's steady-state query and its questions read from VictoriaMetrics.
Values stay after the trial so questions can still query them.

A trial is ``def fn(t: Trial, **params)``, registered with ``@trial("<name>")`` in a
module of its own in this package (``trials/<name>.py``); every module here is imported
at start. Use
``t.topic()``, ``t.producer()``, ``t.consumer()``, ``t.set()``, ``t.sleep()`` (returns
False once the lab is reset) and ``t.broker(op, n)`` (kill or start a broker through
the controller).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
import uuid
from typing import Callable

from confluent_kafka import Consumer, KafkaException, Producer
from confluent_kafka.admin import AdminClient, NewPartitions, NewTopic

log = logging.getLogger("orders.trials")

TRIALS: dict[str, Callable] = {}
VALUES: dict[tuple[str, str], float] = {}
CONTROLLER = os.environ.get("ORDERS_CONTROLLER_URL", "http://kafka-controller:8003")


def trial(name: str):
    def deco(fn):
        TRIALS[name] = fn
        return fn
    return deco


class Trial:
    def __init__(self, name: str, conf: dict):
        self.name = name
        self.conf = conf
        self.admin = AdminClient(conf)
        self.stop = threading.Event()
        self.topics: list[str] = []
        self.status = "running"
        self.error = ""
        for k in [k for k in VALUES if k[0] == name]:
            VALUES.pop(k)

    def set(self, metric: str, value: float) -> None:
        VALUES[(self.name, metric)] = float(value)

    def sleep(self, s: float) -> bool:
        return not self.stop.wait(s)

    def topic(self, base: str, partitions: int = 1, rf: int = 3, config: dict | None = None) -> str:
        name = f"trial-{self.name}-{base}-{uuid.uuid4().hex[:6]}"
        self.admin.create_topics([NewTopic(name, partitions, rf, config={k: str(v) for k, v in (config or {}).items()})])[name].result(30)
        self.topics.append(name)
        time.sleep(1)
        return name

    def grow(self, topic: str, total: int) -> None:
        self.admin.create_partitions([NewPartitions(topic, total)])[topic].result(30)
        time.sleep(2)

    def producer(self, **conf) -> Producer:
        return Producer(self.conf | {k.replace("_", "."): v for k, v in conf.items()})

    def consumer(self, group: str | None = None, **conf) -> Consumer:
        return Consumer(self.conf | {"group.id": group or f"trial-{self.name}-{uuid.uuid4().hex[:6]}", "auto.offset.reset": "earliest"} | {k.replace("_", "."): v for k, v in conf.items()})

    def broker(self, op: str, n: int) -> dict:
        req = urllib.request.Request(f"{CONTROLLER}/broker/kafka{n}/{op}", method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def cleanup(self) -> None:
        if self.topics:
            try:
                for f in self.admin.delete_topics(self.topics).values():
                    f.result(30)
            except KafkaException as e:
                log.warning("trial cleanup: %s", e)
            self.topics = []


CURRENT: dict[str, Trial] = {}


def start(name: str, conf: dict, params: dict) -> Trial:
    _load(reload=True)  # trials added or edited since the platform started
    stop(name)
    if name not in TRIALS:
        raise KeyError(f"no trial {name}; known: {', '.join(sorted(TRIALS))}")
    t = Trial(name, conf)
    CURRENT[name] = t

    def go():
        try:
            TRIALS[name](t, **params)
            t.status = "done"
        except Exception as e:  # report, never kill the platform
            t.status, t.error = "failed", str(e)[:300]
            log.exception("trial %s failed", name)

    threading.Thread(target=go, daemon=True, name=f"trial-{name}").start()
    return t


def stop(name: str) -> None:
    t = CURRENT.pop(name, None)
    if t:
        t.stop.set()
        time.sleep(0.5)
        t.cleanup()


def stop_all() -> list[dict]:
    steps = []
    for name, t in list(CURRENT.items()):
        t.stop.set()
        time.sleep(0.5)
        t.cleanup()
        steps.append({"step": f"trial {name} stopped and its topics deleted", "ok": True})
        CURRENT.pop(name, None)
    return steps


def metrics() -> list[str]:
    out = ["# HELP orders_trial What the current or last experiment trial measured.", "# TYPE orders_trial gauge"]
    out += [f'orders_trial{{trial="{t}",metric="{m}"}} {v}' for (t, m), v in sorted(VALUES.items())]
    return out


def stats() -> dict:
    return {"trials": {n: {"status": t.status, "error": t.error} for n, t in CURRENT.items()},
            "values": {f"{t}.{m}": v for (t, m), v in VALUES.items()}, "known": sorted(TRIALS)}




def _load(reload: bool = False) -> None:
    import importlib
    import sys

    import pkgutil

    for m in pkgutil.iter_modules(__path__):
        full = f"{__name__}.{m.name}"
        try:
            if reload and full in sys.modules:
                importlib.reload(sys.modules[full])
            else:
                importlib.import_module(full)
        except Exception:  # one broken trial must not stop the others
            log.exception("trial module %s failed to load", full)


_load()
