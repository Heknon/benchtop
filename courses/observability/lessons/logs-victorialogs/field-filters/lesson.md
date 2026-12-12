---
title: Filtering on fields
summary: Every OpenTelemetry attribute is a field. Filter on service.name and severity instead of searching the message.
kind: query
minutes: 6
concepts: [field filter, exact match, service.name, severity_text, resource attributes]
assumes: [LogsQL word filters and _time]
sources:
  - "backends/victorialogs/plugin.yaml"
  - "backends/victorialogs/collector.yaml"
query:
  backend: victorialogs
  language: logsql
  range_s: 900
  examples:
  - {label: One service, query: '_time:5m service.name:=payments'}
  - {label: WARN and above, query: '_time:15m severity_number:>=13'}
  - {label: Field names in use, query: '_time:5m | field_names'}
checks:
- id: shape
  type: query
  title: Filter on the `service.name` and severity fields
  must_include: [service.name, severity]
  expect:
    rows: {min: 1}
    columns: [service.name, severity_text]
  success: Field filters, not text search.
  must_match:
  - {pattern: 'severity_text\s*:=?\s*ERROR|severity_number\s*:\s*>=?\s*1[7-9]', message: 'Errors only: `severity_text:=ERROR`
      (WARN is severity 13, ERROR 17).'}
  - {pattern: '_time:\s*(15m|900s)\b', message: 'The question asks about the last 15 minutes: start with `_time:15m`.'}
- {id: answer, type: query, title: checkout's `ERROR` lines from the last 15 minutes, reference: '_time:15m service.name:=checkout
    severity_text:=ERROR', hint: 'Combine `_time:15m`, `service.name:=checkout` and `severity_text:=ERROR`, with spaces between
    them.', success: 'Each one is an order that failed after its payment was declined. The order id is in the message, not
    in a field, so searching for one means a word filter: `"dc8d4704db"`.'}
hints:
- 'Prefix a filter with `field:=value` to match a field''s exact value; separate multiple filters with spaces to AND them.'
- 'Keep `_time:15m` and `service.name:=checkout`, then add a severity filter using `severity_text` (or `severity_number`).'
- 'Severity names are uppercase (`INFO`, `WARN`, `ERROR`), so match error logs with `severity_text:=ERROR` (or `severity_number:>=17`).'
---

Searching `_msg` for the word `error` is a classic trap: it matches `"no error found"`, `"error_rate=0"`, and debug lines that merely mention an error handler, while missing genuine `ERROR` logs whose message says `"payment declined"`.

OpenTelemetry logs are **structured records**, not flat text files. VictoriaLogs stores every OTLP resource attribute, log attribute, and metadata field under its OpenTelemetry name so you can filter on exact fields instead of guessing text patterns:

```text
OTLP Log Record ──▶ VictoriaLogs Fields
                    ├── _time              (timestamp)
                    ├── _msg               (log body)
                    ├── service.name       (resource attribute)
                    ├── severity_text      (INFO, WARN, ERROR)
                    ├── severity_number    (9=INFO, 13=WARN, 17=ERROR)
                    ├── trace_id, span_id  (active span context)
                    └── scope.name, app.*  (logger name & custom attributes)
```

## Field filter syntax

Put `<field>:` in front of any filter from the previous lesson to target that field instead of `_msg`. Dotted OpenTelemetry names like `service.name` need no quoting:

```logsql
_time:15m service.name:=payments severity_text:=WARN
```

Notice the difference between `:` and `:=`:
- `field:value` checks whether the **word** `value` appears inside the field.
- `field:=value` checks whether the **entire field** equals `value` exactly.

| Filter | Matches |
| --- | --- |
| `service.name:=payments` | `service.name` is exactly `payments` |
| `service.name:in(payments, storefront)` | `service.name` is any listed value |
| `service.name:~"^(pay\|store)"` | `service.name` matches a regex |
| `severity_number:>=13` | numeric comparison: `WARN` (13) and above |
| `-service.name:=loadgen` | every service except `loadgen` |
| `scope.name:=httpx` | lines written by the `httpx` logger |

Not sure what fields exist in a dataset? Run `_time:5m | field_names` to inspect every field name in use.

## Common traps

> [!TIP]
> **Field filter vs. word filter:** Always filter log levels with `severity_text:=ERROR` (or `severity_number:>=17`), never a bare `ERROR` word filter. Field filters use dedicated indexes and never false-match message text.

> [!WARNING]
> **Case sensitivity:** `severity_text` values are uppercase (`INFO`, `WARN`, `ERROR`). `severity_text:=error` matches zero rows unless you wrap it with `i(error)`.

## Try it

The starter query already returns all logs from `checkout` over the last 15 minutes. Narrow it down to return only **ERROR** log lines from **checkout** in the **last 15 minutes**.

**What to look for:** rows where `service.name` is `checkout` and `severity_text` is `ERROR`. Each line is a failed order (`order <id>: payment failed`), and you'll also see `trace_id` and `span_id` attached to every row.

