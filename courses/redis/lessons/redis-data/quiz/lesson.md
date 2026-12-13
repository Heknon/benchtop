---
title: Choosing the structure
summary: Pick between pub/sub, streams, lists, sorted sets and JSON for five designs, including what a stream's cap does to a consumer group that fell behind.
kind: quiz
minutes: 5
stage: judgment
concepts: [data-types-choice, streams, pubsub, json]
assumes: [Orders as a stream]
sources:
- "target/redis/src/t_stream.c#xaddCommand"
- "target/redis/src/t_stream.c#xtrimCommand"
- "target/redis/src/pubsub.c#publishCommand"
- "target/redis/src/notify.c#notifyKeyspaceEvent"
quiz:
  questions:
  - id: typing
    prompt: |
      A support chat shows "Ana is typing..." to the other people in a
      conversation. Indicators older than two seconds are meaningless. How
      should the app send them?
    options:
    - {id: stream, label: "XADD to a stream per conversation, read with XREAD from the last id"}
    - {id: pubsub, label: "PUBLISH to a channel per conversation, which open clients subscribe to"}
    - {id: list, label: "LPUSH to a list per conversation, which each client pops with BRPOP"}
    - {id: notify, label: "SET a key with a 2 s TTL and let clients watch its keyspace events"}
    answer: pubsub
    explanation: "Typing indicators are worthless a moment later and harmless to miss, which is exactly what pub/sub offers: delivery to whoever is subscribed now, nothing stored. A stream would keep and replay stale indicators and needs trimming. A list delivers each indicator to only one client. Keyspace notifications are pub/sub underneath, off by default, and add a key write per keystroke."
  - id: two-services
    prompt: |
      Every order must reach the mailer, which runs as three instances
      sharing the work, and the analytics loader, which needs every order
      too. How should orders be published?
    options:
    - {id: list, label: "One list: the mailer instances and the loader all pop from it"}
    - {id: one-group, label: "A stream with one consumer group that all four processes join"}
    - {id: groups, label: "A stream with one consumer group for each of the two services"}
    - {id: channel, label: "A pub/sub channel that the three mailers and the loader subscribe to"}
    answer: groups
    explanation: "A consumer group splits entries among its consumers; separate groups each see every entry. So one group `mailer` with three consumers shares the mailing work, and a group `analytics` gets its own copy of everything. One shared group or one list would give each order to only one process, so analytics would miss three quarters of them; a channel would deliver every order to all three mailers, and lose orders whenever a subscriber is down."
  - id: catalogue
    prompt: |
      A product catalogue has nested variants (size, colour, stock per
      variant). Shoppers filter by category and price range, and stock
      changes on every sale. What fits best?
    options:
    - {id: json, label: "JSON documents, an FT index on category and price, NUMINCRBY for stock"}
    - {id: hash, label: "A hash per product, with each variant's details flattened into fields"}
    - {id: string, label: "A string per product holding JSON, with a sorted set per filter"}
    - {id: zset, label: "A sorted set per category scored by price, members holding JSON"}
    answer: json
    explanation: "JSON keeps the nested variants as they are, NUMINCRBY changes one variant's stock atomically, and a Query Engine index answers `@category:{shoes} @price:[20 60]` without the app maintaining secondary structures. Flattened hashes work but every query needs indexes you build by hand. A JSON string or a JSON member of a sorted set must be rewritten whole on each sale, and the hand-made sorted sets drift out of sync with the products."
  - id: reminders
    prompt: |
      "Your gig starts in 2 hours" reminders must go out at the right
      minute, about 50,000 a day, and none may be skipped. Where do pending
      reminders live?
    options:
    - {id: zset, label: "A sorted set scored by send time; a worker takes those due with BYSCORE"}
    - {id: ttl, label: "A key per reminder that expires at send time, and a worker on expired events"}
    - {id: list, label: "A list in send-time order; a worker pops from the head when the time comes"}
    - {id: stream, label: "A stream whose entry ids are the send times, read in order by a worker"}
    answer: zset
    explanation: "A sorted set keeps reminders ordered by time whatever order they are added in; `ZRANGE reminders -inf <now> BYSCORE` finds those due and ZREM (or ZPOPMIN) takes them, so a worker that was down catches up. Expired-key events are pub/sub: lost while the worker is down, and sent when Redis notices the expiry, which can be late. A list stays ordered only if reminders are added in order. Stream ids must increase, so a reminder for earlier than the last one added can't be inserted."
  - id: trimmed
    prompt: |
      The producer appends with `XADD orders MAXLEN ~ 1000 * ...` and no other
      options. The mailer's group was down for two hours while 5,000 orders
      arrived. When the mailer comes back and reads with `>`, what does it get?
    options:
    - {id: all, label: "All 5,000: trimming skips entries a group has not been given yet"}
    - {id: last, label: "About the last 1,000: older entries were trimmed before delivery"}
    - {id: error, label: "An error: the group's last delivered id was trimmed out of the stream"}
    - {id: none, label: "Nothing: the group restarts at `$` and waits for the next new order"}
    answer: last
    explanation: "By default, `XADD ... MAXLEN ~ 1000` removes old entries regardless of whether any consumer group has read them (the `KEEPREF` strategy), so a group that falls further behind than the cap silently loses the trimmed entries: `>` resumes after its last delivered ID with whatever remains in the stream. It does not skip unread entries, does not raise an error, and does not reset to `$`. Size your cap for the longest outage you must survive, trim by age with `MINID`, or in Redis 8.2+ pass `ACKED` to `XADD`/`XTRIM` so entries are only trimmed once every group has acknowledged them."
---

Every scenario below has three or four structures that would look fine in a happy-path demo. The difference shows up on a bad day: a consumer restarts during a traffic spike, a worker falls behind a trim cap, two requests update the same record at once, or scheduled events arrive out of order.

Before picking an answer, run each option through four questions:

1. **Durability while offline:** what happens to an event emitted while no consumer is connected?
2. **Delivery fan-out:** does every consumer need its own copy, or should replicas split the work?
3. **Update and query shape:** can you mutate one nested field atomically and filter by attributes without hand-maintaining side indexes?
4. **Ordering and retention:** does the structure support out-of-order inserts, and what happens when retention limits kick in?

