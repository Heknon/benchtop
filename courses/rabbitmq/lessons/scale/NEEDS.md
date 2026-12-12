# Platform needs found while writing the scale pack

1. **Confirm counts for short runs.** `stats.confirmed` comes from management
   `message_stats.confirm`, which is lost when the publishing channel closes
   before the next stats emission (a 1-2 s run). The firehose has no confirm
   records. `scale/confirm-windows` therefore checks the publisher's own
   printed count (`output`), backed by broker-side checks (exit within the
   time limit, 20,000 persistent publishes, none unroutable). A broker-side
   source would be better: e.g. poll the run's channels'
   `message_stats.confirm` during `watch` and keep the maximum per channel,
   or count `basic.ack` frames from the client side of the runner.
2. **Queue depth right after a burst.** `GET /api/queues/{vhost}/{q}` returned
   `messages: null` for ~5 s after 2,000 publishes to a new queue, so `queue`
   checks on `messages` with the default `settle_s: 1.5` (and even 4) read 0.
   The scale lessons use trace counts (`published`, `unroutable_dropped`,
   `persistent_published`) instead. Consider waiting in `collect` until every
   queue reports a non-null `messages`, up to a few seconds.
3. **Numeric quiz answers with a tolerance.** `free_text_matches` compares
   numbers exactly, and "30 million" parses as 30. `scale/capacity-plan`
   uses multiple choice with computed values instead of typed numbers.
