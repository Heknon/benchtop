from benchtop.engines.rabbitmq import checks


def run(check, broker=None, **ctx):
    check = {"id": "c"} | check
    return checks.evaluate([check], broker or {}, ctx)[0]


def snap(**kw):
    return {"snapshot": {"queues": [], "exchanges": [], "bindings": [], "policies": [], "stats": {}} | kw}


def pub(user="u", queues=("q",), mode=1):
    return {"kind": "publish", "user": user, "routed_queues": list(queues), "delivery_mode": mode, "redelivered": False}


def dlv(user="u", redelivered=False):
    return {"kind": "deliver", "user": user, "routed_queues": [], "redelivered": redelivered}


def test_queue_suggests_close_name():
    b = snap(queues=[{"name": "orders", "durable": True}])
    r = run({"type": "queue", "where": {"name": "order"}}, b)
    assert r["status"] == "fail" and "orders" in r["detail"]
    assert run({"type": "queue", "where": {"name": "orders", "durable": True}}, b)["status"] == "pass"


def test_pending_while_collecting():
    assert run({"type": "queue", "where": {"name": "x"}}, snap(), collecting=True)["status"] == "pending"


def test_binding_route_hint_explains_topic_words():
    b = snap(queues=[{"name": "eu"}], bindings=[{"source": "orders", "destination": "eu", "routing_key": "order.*", "destination_type": "queue"}])
    r = run({"type": "binding", "where": {"source": "orders", "destination": "eu", "routing_key": "order.#"}, "routes": {"key": "order.eu.created", "to": "eu"}}, b)
    assert r["status"] == "fail" and "matches none" in r["detail"]


def test_topic_match():
    assert checks._topic_match("order.#", "order")
    assert checks._topic_match("order.#", "order.eu.created")
    assert checks._topic_match("*.created", "order.created")
    assert not checks._topic_match("order.*", "order.eu.created")
    assert checks._topic_match("#.created", "a.b.created")


def test_policy_applies_to_highest_priority():
    b = snap(policies=[{"name": "ha", "pattern": "^orders"}], queues=[{"name": "orders", "policy": "other"}, {"name": "audit", "policy": "ha"}])
    r = run({"type": "policy", "where": {"name": "ha"}, "applies_to": ["orders"]}, b)
    assert r["status"] == "fail" and "highest priority" in r["detail"]
    r = run({"type": "policy", "where": {"name": "ha"}, "not_applies_to": ["audit"]}, b)
    assert r["status"] == "fail" and "broader" in r["detail"]


def test_messages_count_and_missing_queue_hint():
    b = snap(queues=[{"name": "hello"}]) | {"messages": {"hello": [{"body": "hi", "properties": {"delivery_mode": 2}}]}}
    assert run({"type": "messages", "queue": "hello", "where": {"properties.delivery_mode": 2}}, b)["status"] == "pass"
    assert run({"type": "messages", "queue": "hello", "count": {"max": 0}}, b)["status"] == "fail"
    r = run({"type": "messages", "queue": "helo", "hint": "Declare it first."}, b)
    assert r["status"] == "fail" and "hello" in r["detail"] and "Declare it first." in r["detail"]


def test_sequence_lost_duplicates_order():
    msgs = [{"json": {"seq": i}} for i in (0, 1, 1, 3, 2)]
    b = {"messages": {"q": msgs}}
    r = run({"type": "sequence", "queue": "q", "expect": {"from": 0, "to": 4}, "duplicates": 0, "ordered": True}, b)
    assert r["status"] == "fail" and "lost 1" in r["detail"] and "1 duplicate" in r["detail"] and "out-of-order" in r["detail"]
    assert run({"type": "sequence", "queue": "q", "expect": {"from": 0, "to": 3}}, b)["status"] == "pass"


def test_stats_prefer_trace_counts_and_filter_user():
    trace = [pub(), pub(mode=2), pub(queues=()), pub(user="other"), dlv(), dlv(redelivered=True)]
    b = snap(queues=[{"name": "q"}], stats={"publish": 999}) | {"trace": trace, "user": "u"}
    v = checks.stat_values(b)
    assert v["published"] == 3 and v["unroutable_dropped"] == 1 and v["persistent_published"] == 1
    assert v["delivered"] == 2 and v["redelivered"] == 1
    assert run({"type": "stats", "published": {"min": 3}, "unroutable_dropped": {"max": 0}}, b)["status"] == "fail"


def test_spread_by_node():
    qs = [{"name": f"o.{i}", "node": "rabbit@rmq1" if i < 3 else "rabbit@rmq2"} for i in range(4)]
    r = run({"type": "spread", "where": {"name": "~^o\\."}, "max_share": 0.5}, snap(queues=qs))
    assert r["status"] == "fail" and "rmq1" in r["detail"]
    qs[2]["node"] = "rabbit@rmq3"
    assert run({"type": "spread", "where": {"name": "~^o\\."}, "max_share": 0.5}, snap(queues=qs))["status"] == "pass"


def test_disjoint_key_affinity():
    b = {"messages": {"a": [{"routing_key": "k1"}, {"routing_key": "k2"}], "b": [{"routing_key": "k3"}]}}
    assert run({"type": "disjoint", "queues": ["a", "b"]}, b)["status"] == "pass"
    b["messages"]["b"].append({"routing_key": "k1"})
    r = run({"type": "disjoint", "queues": ["a", "b"]}, b)
    assert r["status"] == "fail" and "`k1`" in r["detail"]


def test_ledger_each_once_and_retry_gap():
    entries = [{"id": 1, "outcome": "applied", "t": 0}, {"id": 2, "outcome": "failed", "t": 0}, {"id": 2, "outcome": "applied", "t": 50}]
    assert run({"type": "ledger", "applied": {"count": 2, "each_once": True}}, {"ledger": entries})["status"] == "pass"
    r = run({"type": "ledger", "attempts": {"min_gap_ms": 500}}, {"ledger": entries})
    assert r["status"] == "fail" and "50 ms" in r["detail"]
    entries.append({"id": 1, "outcome": "applied", "t": 900})
    r = run({"type": "ledger", "applied": {"each_once": True}}, {"ledger": entries})
    assert r["status"] == "fail" and "applied 2 times" in r["detail"]


def test_output_and_exit():
    out = [{"stream": "stdout", "text": "confirmed 20000"}]
    assert run({"type": "output", "regex": r"confirmed \d+"}, output=out)["status"] == "pass"
    r = run({"type": "output", "contains": "nacked", "hint": "Print it."}, output=out)
    assert r["status"] == "fail" and "Print it." in r["detail"]
    assert run({"type": "exit"}, exit_code=None)["status"] == "pending"
    assert run({"type": "exit"}, exit_code=1)["status"] == "fail"


def test_unknown_and_deferred_types():
    res = checks.evaluate([{"id": "a", "type": "nope"}, {"id": "b", "type": "query"}], {}, {})
    assert len(res) == 1 and "Unknown check type" in res[0]["detail"]


def test_bad_check_definition_does_not_crash():
    r = run({"type": "messages"}, {})  # no queue
    assert r["status"] == "fail" and r["detail"].startswith("Check error")
