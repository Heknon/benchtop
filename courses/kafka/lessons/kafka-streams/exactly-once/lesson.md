---
title: Exactly-once in Streams
summary: Make a click-counting app that is killed in the middle of its work come back with every count exact.
kind: code
stage: failure
minutes: 9
concepts: [streams-eos]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#PROCESSING_GUARANTEE_CONFIG
kafka:
  topics:
    - name: clicks
      partitions: 3
      seed:
        count: 600
        key: "{['camp-a', 'camp-b', 'camp-c'][i % 3]}"
        value: {click_id: "k-{i}", campaign: "{['camp-a', 'camp-b', 'camp-c'][i % 3]}"}
    - {name: click-counts, partitions: 3}
runtime:
  language: java
  timeout: 100
  crash: {after_s: 14}
hints:
  - The lab kills the app about 14 seconds in and starts it again. Which clicks does the second start read, and what count does it start from?
  - The count in the store and the offsets of the clicks are saved at different moments. What would have to happen for them to be saved together?
  - Look at the processing guarantees `StreamsConfig` offers.
checks:
  - id: no-overcount
    type: records
    title: "No committed count on `click-counts` goes past 200"
    topic: click-counts
    isolation: read_committed
    where: {value: {gt: 200}}
    count: 0
    pass: "No committed count goes past 200."
  - id: one-update-per-click
    type: records
    title: "`click-counts` has exactly one committed update per click"
    topic: click-counts
    isolation: read_committed
    count: 600
    pass: "600 committed updates for 600 clicks."
  - id: all-counted
    type: records
    title: "Each campaign's count reaches 200"
    topic: click-counts
    isolation: read_committed
    where: {value: 200}
    count: 3
    fail: "Not every campaign reached 200 committed clicks. Did the second start finish the work in time?"
    pass: "All three campaigns reach 200."
  - id: restarted
    type: output
    title: The app was killed and came back to RUNNING
    regex: "start 2: \\w+ -> RUNNING"
    fail: "The second start never reached RUNNING."
    pass: "The second start reached RUNNING."
---

Body.
