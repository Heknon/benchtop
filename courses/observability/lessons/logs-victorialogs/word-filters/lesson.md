---
title: Words, phrases and time ranges
summary: Find log lines by the words in their message, and limit the search to a time range.
kind: query
minutes: 6
concepts: [LogsQL, word filter, phrase filter, _time, _msg]
assumes: [What a log record is]
sources:
  - "backends/victorialogs/plugin.yaml"
  - "backends/victorialogs/collector.yaml"
query:
  backend: victorialogs
  language: logsql
  range_s: 900
  examples:
  - {label: Everything from the last minute, query: '_time:1m'}
  - {label: One word, query: '_time:5m declined'}
  - {label: Not the HTTP client chatter, query: '_time:5m -"HTTP Request"'}
checks:
- id: shape
  type: query
  title: Filter on `_time` and the words `payment declined`
  must_include: ['_time:', declined]
  expect:
    rows: {min: 1}
    columns: [_time, _msg]
  success: Each row is a whole log entry, newest first.
  must_match:
  - {pattern: '_time:\s*(10m|600s)\b', message: 'The question asks about the last 10 minutes: use `_time:10m`.'}
- {id: answer, type: query, title: Every `payment declined` line from the last 10 minutes, reference: '_time:10m "payment
    declined"', hint: 'Put the phrase in double quotes and add `_time:10m`. Return whole log entries: no pipes.', success: 'About
    2% of payments are declined, so there are a handful. Each line has the order id in its message.'}
hints:
- 'Space-separated filters are AND-ed together: combine a `_time` filter with a phrase filter.'
- 'Use `_time:10m` for the last 10 minutes, and wrap multi-word phrases in double quotes so the words must appear adjacent and in order.'
- 'Return whole log entries (no `|` pipes): put `_time:10m` and the quoted phrase `"payment declined"` side by side.'
---

When an incident starts, you want matching log lines in milliseconds—not after a full-disk regex scan. VictoriaLogs achieves that speed with a **word index**, not raw substring grep. Every LogsQL query starts as a space-separated list of **filters**, and a log entry is returned only when it matches **all** of them:

```logsql
_time:5m "stock reserved"
```

- `_time:5m` restricts the scan to the last 5 minutes.
- `"stock reserved"` matches entries whose message (`_msg`) contains those two words next to each other, in that order.

## Words, not substrings

When VictoriaLogs ingests a log line, it splits `_msg` into **word tokens** on whitespace and punctuation:

```text
_msg:   "order 6fc4a4d980: stock reserved"
tokens: ["order", "6fc4a4d980", "stock", "reserved"]
```

A bare word or quoted phrase matches **whole tokens**: `reserved` matches, but `reserv` matches nothing unless you add a prefix wildcard (`reserv*`).

| Filter | Matches |
| --- | --- |
| `reserved` | the whole word `reserved` anywhere in `_msg` |
| `"stock reserved"` | both words, adjacent, in that exact order |
| `stock reserved` | both words anywhere in `_msg` (two separate AND-ed filters) |
| `reserv*` | any word starting with `reserv` |
| `i("Stock")` | case-insensitive word or phrase match |
| `-"HTTP Request"` | entries that do **not** contain the phrase |
| `(placed or failed)` | either word (parentheses required—see below) |

## Time ranges

| Filter | Range |
| --- | --- |
| `_time:5m` | the last 5 minutes (also `30s`, `1h`, `2d`) |
| `_time:[2026-01-02T10:00:00Z, 2026-01-02T11:00:00Z)` | an absolute range, end excluded |
| `_time:>1h` | older than an hour |

Always include a `_time` filter—without one, VictoriaLogs scans every log it has stored.

## Common traps

> [!WARNING]
> **`or` binds looser than space (`AND`).** Writing `_time:5m placed or failed` parses as `(_time:5m AND placed) OR failed`, which scans *all time* for `failed`! Always wrap `or` clauses in parentheses: `_time:5m (placed or failed)`.

> [!NOTE]
> The lab runs your query over a fixed 15-minute window and counts relative ranges like `_time:5m` back from the end of that window, so repeated runs see consistent logs. Most chatter from `storefront`, `checkout`, and `loadgen` is `HTTP Request: ...` from `httpx`—add `-"HTTP Request"` whenever you want to hide it.

## Try it

Write a LogsQL query that returns every log entry from the **last 10 minutes** containing the exact phrase **payment declined** (whole log entries, no pipes).

**What to look for:** a small list of rows (newest first) with `_time` and `_msg` columns—roughly 2% of payments are declined, and each line includes the declined order ID in `_msg`.

