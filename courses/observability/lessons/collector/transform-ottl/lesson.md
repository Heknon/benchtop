---
title: Reshaping data with OTTL
summary: Fix old attribute names, strip query strings, and stamp a resource attribute, all in the Collector.
kind: collector
filename: collector.yaml
minutes: 9
concepts: [transform processor, OTTL, semantic conventions]
assumes: [Collector pipelines, Semantic conventions]
sources:
  - "deploy/collector/base.yaml"
  - "target/opentelemetry-collector-contrib/processor/transformprocessor/config.go#Config"
runtime:
  service: legacy-api
collector:
  settle_s: 2
checks:
  - id: path
    type: span
    title: "Spans have `url.path` without the query string"
    where: {name: GET, attributes: {url.path: "~^/api/[a-z]+$"}}
    count: {min: 10}
  - id: old-gone
    type: span
    title: "The old `http.target` attribute is gone"
    where: {attributes: {http.target: "*"}}
    count: {max: 0}
  - id: namespace
    type: span
    title: "Every span's resource has `service.namespace = shop`"
    where: {name: GET, resource: {service.namespace: shop}}
    count: {min: 10}
hints:
  - "Define a `transform` processor with `error_mode: ignore` and `trace_statements:` containing two blocks—one with `context: span` and one with `context: resource`—and add it to `service.pipelines.traces.processors` before `batch`."
  - "In `context: span`, run three statements in order: copy `attributes[\"http.target\"]` to `attributes[\"url.path\"]` (guarded by `where attributes[\"http.target\"] != nil`), strip from `?` onward with `replace_pattern(attributes[\"url.path\"], \"\\\\?.*\", \"\")`, then remove the old attribute with `delete_key(attributes, \"http.target\")`."
  - "In `context: resource`, stamp the namespace with `set(attributes[\"service.namespace\"], \"shop\")`."
---

A legacy service still emits `http.target` (the pre-1.0 HTTP semantic convention) and stuffs the entire query string into it—`/api/items?id=42&session=a81f3c...`. Every request produces a unique string, exploding cardinality and breaking dashboards written against modern `url.path`. You can't redeploy the legacy service this week, so you normalize its telemetry in flight at the Collector.

## How the `transform` processor works

Where `filter` only evaluates boolean conditions, the **`transform` processor** executes ordered **OTTL statements** that mutate telemetry in place. Statements are grouped by **context**, which decides *which layer* of the OTLP envelope `attributes[...]` points to:

```text
OTLP Trace Batch
├── Resource  (context: resource) ──▶ service.name, deployment.environment.name, ...
└── Spans     (context: span)     ──▶ name, status, attributes["..."], ...
```

Here is a parallel example that migrates a legacy `net.peer.name` attribute (such as `"db01.internal:5432"`) to `server.address`, strips the `:port` suffix, and stamps `deployment.environment.name` on the resource:

```yaml
processors:
  transform/normalize:
    error_mode: ignore
    trace_statements:
      - context: span
        statements:
          - set(attributes["server.address"], attributes["net.peer.name"]) where attributes["net.peer.name"] != nil
          - replace_pattern(attributes["server.address"], ":[0-9]+$", "")
          - delete_key(attributes, "net.peer.name")
      - context: resource
        statements:
          - set(attributes["deployment.environment.name"], "prod")
```

Within each block, statements execute **top to bottom**:

| Function | What it does |
|---|---|
| `set(target, value) where <cond>` | Assigns `value` to `target` only when `<cond>` is true |
| `replace_pattern(target, regex, repl)` | Regex-replaces matches inside `target` in place |
| `delete_key(attributes, "old.key")` | Removes a key from the current context's `attributes` map |

Always copy before deleting, and guard copies with `where ... != nil` so spans that don't carry the old attribute aren't overwritten with `nil`.

## Common traps

> [!WARNING]
> **Wrong context (`span` vs. `resource`):** Both contexts use `attributes[...]`! Putting `set(attributes["service.namespace"], "shop")` inside `context: span` writes a *span* attribute instead of a *resource* attribute—so resource-level grouping and checks won't see it.

> [!TIP]
> **Regex escaping in YAML:** In a double-quoted OTTL regex like `"\\?.*"`, the backslash must be doubled so OTTL receives `\?` (a literal question mark, not the regex `?` quantifier). Using an unquoted YAML scalar or single-quoted YAML string `'replace_pattern(attributes["url.path"], "\\?.*", "")'` keeps YAML from eating your backslashes.

## Try it

`traffic.py` sends 12 `GET` spans from `legacy-api`, each carrying `http.target` with random `?id=...&session=...` query parameters.

Add a `transform` processor that:
1. Copies `http.target` to `url.path` on each span.
2. Strips `?` and everything after it from `url.path`.
3. Deletes `http.target`.
4. Sets `service.namespace = "shop"` on the **resource**.

Wire the processor into `service.pipelines.traces.processors` before `batch`.

**What to look for:** inspect any `GET` span in the **Traces** tab. Under span attributes, `url.path` should be a clean path (`/api/items`, `/api/cart`, or `/api/search`) with no `http.target` left behind. Under resource attributes, `service.namespace` should be `shop`.

