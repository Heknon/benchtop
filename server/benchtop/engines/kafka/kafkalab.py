"""The lab's connection details, shipped next to your program.

    import kafkalab
    from confluent_kafka import Producer
    producer = Producer(kafkalab.client_config(acks="all"))

``client_config`` returns the bootstrap servers and your run's credentials
(SASL/SCRAM) as a confluent-kafka config dict; keyword arguments are librdkafka
settings with ``_`` for ``.`` (``linger_ms=20``), or pass a dict. Everything here
is plain configuration you would otherwise read from your service's environment:
the lab only fills in where the cluster is and who you are.

``sink(row)`` is the "database" of lessons whose consumers have side effects: it
stores one row for your run, which the checks read. ``work()`` simulates the
processing time of one record.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request

BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092")
PREFIX = os.environ.get("KAFKA_PREFIX", "")
_ATTEMPT = os.environ.get("KAFKALAB_ATTEMPT", "1")
_INSTANCE = os.environ.get("KAFKALAB_INSTANCE", "1")


def client_config(settings: dict | None = None, **overrides) -> dict:
    conf = {
        "bootstrap.servers": BOOTSTRAP,
        "security.protocol": os.environ.get("KAFKA_SECURITY_PROTOCOL", "SASL_PLAINTEXT"),
        "sasl.mechanism": os.environ.get("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512"),
        "sasl.username": os.environ.get("KAFKA_USERNAME", ""),
        "sasl.password": os.environ.get("KAFKA_PASSWORD", ""),
    }
    conf.update(settings or {})
    # Callbacks keep their names (stats_cb, error_cb, on_commit, logger); settings use dots.
    conf.update({(k if k.endswith("_cb") or k in ("on_commit", "on_delivery", "logger") else k.replace("_", ".")): v for k, v in overrides.items()})
    return conf


def topic(name: str) -> str:
    """The full name of one of your run's topics: ``topic("orders")`` -> ``run-<id>.orders``."""
    return os.environ.get("TOPIC_" + name.upper().replace(".", "_").replace("-", "_"), PREFIX + name)


def group(name: str) -> str:
    return os.environ.get("GROUP_" + name.upper().replace(".", "_").replace("-", "_"), PREFIX + name)


def sink(row: dict) -> None:
    """Store one row in the lab's sink (the lesson's database). Raises on failure."""
    url = os.environ.get("KAFKALAB_SINK_URL")
    if not url:
        raise RuntimeError("KAFKALAB_SINK_URL is not set")
    body = json.dumps({"row": row, "attempt": int(_ATTEMPT), "instance": int(_INSTANCE)}, default=str).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()


def sink_rows() -> list[dict]:
    """Rows your run has stored so far (for idempotency lessons: what is already there)."""
    url = os.environ.get("KAFKALAB_SINK_URL")
    with urllib.request.urlopen(url, timeout=10) as r:
        return [x["row"] for x in json.loads(r.read())["rows"]]


def work(ms: float | None = None) -> None:
    """Process one record: sleeps ``KAFKALAB_WORK_MS`` (the lesson's processing time)."""
    time.sleep((ms if ms is not None else float(os.environ.get("KAFKALAB_WORK_MS", "0"))) / 1000)


def report_stats(stats_json: str) -> None:
    """A librdkafka ``stats_cb``: hands the client's statistics to the lab (shown with the run)."""
    url = os.environ.get("KAFKALAB_SINK_URL")
    if not url:
        return
    req = urllib.request.Request(url.replace("/sink/", "/stats/"), data=stats_json.encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except OSError:
        pass
