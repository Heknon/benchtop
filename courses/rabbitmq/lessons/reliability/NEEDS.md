# Platform issues the reliability lessons work around

No lesson is blocked. These workarounds can be simplified once the platform is fixed.

1. `server/rabbit_lab/broker.py:83` `close_connections` also closes the lab's own
   firehose tracer connection (user guest), so trace-based `stats` (published,
   delivered, redelivered) stop at the first drop. idempotent-consumers and
   client-recovery therefore prove the drop with `connection.created` /
   `consumer.created` events instead of `stats.redelivered`. Fix: skip
   connections whose `user` is the lab user.
2. `server/rabbit_lab/store.py:84` `observe` keeps only the last live snapshot, so a
   queue that exists mid-run and is deleted before the end (x-expires,
   auto-delete) is lost; the merge in `runs.py` collect never sees it. ttl uses
   `queue.created` / `queue.deleted` events instead. Fix: accumulate queues seen
   during the run.
3. `server/rabbit_lab/events.py` keeps event `arguments` (and `client_properties`)
   as raw Erlang-term strings (`['{<<"x-expires">>,signedint,3000}']`), so
   `where: {arguments: {...}}` can't match on events. ttl uses a `~regex`.
   Fix: parse the term list into a dict.
4. `broker.during` actions are timed from the start of the watch, not the
   learner process, so a runner queued behind other runs can start after an
   action fired. idempotent-consumers repeats its connection drop every 3 s.
5. Queue `policy` / `effective` fields lag up to one stats interval after
   `set_policy`; policies-vs-arguments' solution.sh sleeps 3 s before Check.
