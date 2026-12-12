"""The ledger: the side effect a consumer exists to cause (charge a card, send an email).

Consumers call ``POST $LEDGER_URL/apply`` with ``{"id": ..., "key": ..., "seq": ...}``.
A lesson decides how the ledger behaves, to make failure handling observable:

    ledger:
      fail_first: 2        # the first 2 attempts for every id fail with 503
      fail_ids: [ord-7]    # these ids fail with 503 until fail_until_s has passed
      fail_until_s: 5
      poison_ids: [ord-13] # these ids always fail with 422 (permanent: retrying won't help)
      fail_rate: 0.1       # random transient failures
      latency_ms: 200      # every call takes this long
      slow_ids: {ord-3: 4000}

Every call is recorded with its outcome and time, and checks read the record.
"""

from __future__ import annotations

import random

from .store import Run


def decide(run: Run, body: dict) -> tuple[str, int, float]:
    """Returns (outcome, http status, delay in seconds)."""
    r = run.ledger_rules or {}
    ident = str(body.get("id"))
    delay = float(r.get("latency_ms", 0)) / 1000
    delay = float((r.get("slow_ids") or {}).get(ident, delay * 1000)) / 1000 if ident in (r.get("slow_ids") or {}) else delay
    if ident in map(str, r.get("poison_ids", [])):
        return "rejected", 422, delay
    previous = sum(1 for e in run.ledger if e["id"] == ident)
    if previous < int(r.get("fail_first", 0)):
        return "failed", 503, delay
    if ident in map(str, r.get("fail_ids", [])) and run.ms() / 1000 < float(r.get("fail_until_s", 1e9)):
        return "failed", 503, delay
    if r.get("fail_rate") and random.random() < float(r["fail_rate"]):
        return "failed", 503, delay
    return "applied", 200, delay
