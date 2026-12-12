---
title: Designing events and keys
summary: Choose keys, topics and event contents for records other teams will build on.
kind: quiz
stage: judgment
minutes: 7
concepts: [event-design, partition-ordering]
assumes: [Keys choose partitions]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
quiz:
  questions:
    - id: cartkey
      prompt: |
        A `cart-events` topic carries `item_added`, `item_removed` and `checked_out`
        for every cart, from about 2,000 tenants. One tenant produces 40% of all carts.
        A consumer must apply each cart's events in order. What should the key be?
      options:
        - {id: cart, label: The cart id}
        - {id: tenant, label: The tenant id}
        - {id: event, label: A unique id per event}
        - {id: none, label: No key, so the sticky partitioner spreads the load}
      answer: cart
      hint: Which thing's events have to stay in sequence, and what does each candidate key do to the biggest tenant?
      explanation: >-
        The key should name the entity whose history must stay ordered. The cart id
        keeps every cart on one partition and still spreads the big tenant's carts over
        all partitions. The tenant id also keeps order, but puts 40% of the traffic on
        one partition and one consumer. An event id or no key spreads load and loses
        per-cart order.
    - id: fact
      prompt: Which of these records is an event, in the sense of a fact other teams can build on?
      options:
        - {id: paid, label: "`order_paid`: order o-1001 was paid, 49.90 EUR, at 10:02"}
        - {id: charge, label: "`charge_card`: payments, charge order o-1001 49.90 EUR"}
        - {id: status, label: "`order_status`: order o-1001, status, now"}
        - {id: refresh, label: "`refresh_orders`: dashboards, reload your order view"}
      answer: paid
      hint: Which record states something that already happened, and stays true however many services read it?
      explanation: >-
        An event records something that happened, in the past tense, with what was true
        at the time; any number of consumers can react to it. `charge_card` is a
        command: it has one intended receiver and asks for work that may fail.
        `order_status` is state, the current row, which fits a compacted topic rather
        than an event stream. `refresh_orders` is a command too, and a vague one.
    - id: contents
      prompt: |
        The warehouse prints a label when an order ships. The address can change after
        the order is placed. What should the `order_shipped` event carry?
      options:
        - {id: snapshot, label: The address the parcel was sent to, inside the event}
        - {id: idonly, label: The order id only; consumers look up the address}
        - {id: idcache, label: The order id; consumers cache addresses from another topic}
        - {id: link, label: A URL to the order in the orders service API}
      answer: snapshot
      hint: A consumer reads this event an hour, or a year, later. What does it find if it looks the address up then?
      explanation: >-
        The event is a fact about one moment: the parcel went to that address. A
        consumer that looks the address up later gets today's address, not the one on
        the label, and depends on the orders service being up. Carrying the data the
        fact needs makes events larger but replayable; ids alone suit notifications
        where the reader really wants the current state.
    - id: grow
      prompt: |
        `order-events` is keyed by order id and grows from 6 to 12 partitions while
        orders are in flight. What happens to an order whose `created` was written
        before the change and whose `paid` was written after it?
      options:
        - {id: maymove, label: "`paid` may land on another partition and be read before `created`"}
        - {id: moved, label: "Kafka moves `created` to the new partition with the rest of the key"}
        - {id: same, label: "Nothing; a key keeps its partition for the life of the topic"}
        - {id: refused, label: "The producer refuses keyed records until it restarts"}
      answer: maymove
      hint: The partitioner computes a hash of the key modulo what?
      explanation: >-
        The default partitioner takes a hash of the key modulo the partition count. With
        12 partitions about half of the keys map to a different partition than with 6.
        Records already written never move, so for a while an order's events are split
        over two partitions, read by different consumers. Size keyed topics for growth
        up front, or move to a new topic deliberately.
    - id: topics
      prompt: |
        Customer service needs every order's events in order. Payments only cares about
        `order_placed`. How should the order events be laid out?
      options:
        - {id: one, label: "One topic keyed by order id; payments skips the types it ignores"}
        - {id: pertype, label: "A topic per event type, each keyed by order id"}
        - {id: merge, label: "A topic per type; consumers merge them by timestamp"}
        - {id: nullkey, label: "One topic without keys; consumers sort by `placed_at`"}
      answer: one
      hint: Is there any ordering between records on two different topics?
      explanation: >-
        Order exists only within one partition of one topic. A topic per type, even with
        the same key, gives a consumer of several topics their records interleaved in
        fetch order, and timestamps from different producers are not a reliable order.
        One topic per entity, keyed by its id, keeps each history in sequence; consumers
        that need fewer types filter, which costs some bandwidth and nothing else.
---

Once other teams consume a topic, its keys, its layout and the shape of its records
are an interface. They are much harder to change than code: records already written
keep their key and their partition, and every consumer has built on the old shape.

Three decisions come up every time. **The key** decides which records share a
partition, and so which records keep their relative order and which land on the same
consumer. **The topic layout** decides which records can be ordered relative to each
other at all, since order exists only within one partition of one topic. **The
contents** decide what a consumer can do without calling anyone: a record that names
an id needs a lookup, and the lookup returns the state at the time of the lookup, not
at the time of the record.

It also helps to name what a record is. A record can state a fact that happened, ask
a specific service to do something, or carry the latest state of an entity. These
behave differently: facts are kept as history, state fits a compacted topic, and
requests have one intended receiver.

## Try it

Answer the questions. For each one, name the entity whose history must stay in
order, and the consumer that reads the record late.

### What to look for

Each answer follows from where order is kept and what a late reader can know.
