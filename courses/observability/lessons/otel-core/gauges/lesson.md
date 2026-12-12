---
title: Gauges and up-down counters
summary: Track values that go up and down, by recording changes or by observing the current value.
kind: code
minutes: 6
concepts: [up-down counter, observable gauge, callbacks]
assumes: [Counters]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#create_up_down_counter"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#create_observable_gauge"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/observation.py#Observation"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#get_meter"
runtime: {service: job-runner}
checks:
- {id: active, type: metric, title: '`jobs.active` is an up-down counter that is back at 0 when the queue is empty', name: jobs.active,
  instrument: updowncounter, value: 0, value_hint: 'Every job that starts must be subtracted again when it ends: an up-down
    counter goes back down.'}
- id: queue
  type: metric
  title: '`queue.length` is an observed gauge that follows the queue as it drains'
  name: queue.length
  instrument: gauge
  attributes: [app.queue.name]
  changes: true
  changes_hint: Read the queue length inside the callback, so each collection observes the current value.
hints:
  - "Use `meter.create_up_down_counter(...)` for `jobs.active` (push `+1`/`-1` as jobs start and finish) and `meter.create_observable_gauge(...)` for `queue.length` (read `len(queue)` inside a callback)."
  - "Call `active.add(1)` when a job starts and `active.add(-1)` when it finishes so `jobs.active` returns to `0`."
  - "Write `def observe(options): yield metrics.Observation(len(queue), {\"app.queue.name\": \"emails\"})` and register it with `meter.create_observable_gauge(\"queue.length\", callbacks=[observe])`."
---

A regular counter only goes up, so it can't tell you how many database connections are open *right now*, or whether a backlog is growing or draining. For values that move in both directions, OpenTelemetry provides two instruments — and the choice comes down to **push vs. pull**:

| Instrument | Mode | You report | Best for |
|---|---|---|---|
| **Up-down counter** | Synchronous (push) | Deltas: `+1`, `-1` as events happen | Active requests, open connections, in-flight tasks |
| **Observable gauge** | Asynchronous (pull) | Current snapshot inside a callback | Queue depth, cache size, CPU temperature, memory usage |

```text
UpDownCounter (your code pushes changes):
  acquire() ─► .add(+1) ──── ... ──── release() ─► .add(-1)
  value: 0  ─►    1     ──── ... ────           ─►    0

ObservableGauge (SDK pulls on each collection tick):
  SDK tick:   ── tick 1 ────────────── tick 2 ────────────── tick 3 ──►
                   │                     │                     │
  callback:   yield len(cache)      yield len(cache)      yield len(cache)
```

Here's how both look for a connection pool and an in-memory session cache:

```python
from opentelemetry import metrics

meter = metrics.get_meter("storage")
open_conns = meter.create_up_down_counter(
    "db.connections.open", unit="{connection}", description="Open DB connections"
)

def observe_cache(options):
    yield metrics.Observation(len(session_cache), {"app.cache.name": "sessions"})

meter.create_observable_gauge(
    "cache.entries", callbacks=[observe_cache], unit="{entry}", description="Cached sessions"
)

# Around each checkout of a connection:
open_conns.add(1)
try:
    run_query()
finally:
    open_conns.add(-1)
```

> [!TIP]
> Keep observable callbacks fast and non-blocking. The SDK invokes them on the metric collection thread every export interval — read an in-memory length or counter, never a slow network call or database query.

### Common traps

- **Forgetting to decrement an `UpDownCounter`.** If you call `.add(1)` when work starts and miss `.add(-1)` on an early return or exception, the metric drifts upward forever and looks like a resource leak. Always pair increments and decrements with `try` / `finally` in production code.
- **Capturing the value outside the callback.** Writing `size = len(queue)` once at startup and yielding `size` inside the callback freezes the gauge at its initial value. Always read live state *inside* the callback function.
- **Yielding a bare number.** Callbacks must yield `metrics.Observation(value, attributes)` objects, not raw ints or floats.

## Try it

The starter drains a 12-item `queue` one job at a time.

1. Create an up-down counter `jobs.active` and update it with `+1` when a job starts and `-1` when it finishes.
2. Create an observable gauge `queue.length` with a callback that yields `len(queue)` tagged with `{"app.queue.name": "emails"}`.

### What to look for

Open the **Metrics** tab after running. `jobs.active` should end at `0` once the loop completes, and `queue.length` (with `app.queue.name="emails"`) should show changing values stepping downward as the queue drains across export ticks.
