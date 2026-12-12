"""The fault/timeline engine: phases, abort, stop, and cleanup (reset) on every exit path."""
import asyncio

from benchtop.engines.terraform.drills import Drills


class Fake:
    def __init__(self, values=None):
        self.applied, self.resets, self.values = [], 0, list(values or [])

    async def apply(self, s):
        self.applied.append(s)

    async def load(self, n):
        pass

    async def reset(self):
        self.resets += 1

    async def query(self, backend, language, q):
        return self.values.pop(0) if self.values else 1.0

    def drills(self):
        return Drills(self.apply, self.load, self.reset, self.query)


def run(coro):
    return asyncio.run(coro)


def spec(**kw):
    s = {"baseline_s": 0.2, "duration_s": 0.4, "recovery_s": 0.2, "inject": {"fault": "x"},
         "steady_state": {"query": "availability:shop", "threshold": 0.9, "direction": "below", "interval_s": 0.05}}
    s.update(kw)
    return s


def test_experiment_holds_and_cleans_up():
    async def go():
        f = Fake()
        d = f.drills()
        act = d.start("experiment", "l", "t", "me", spec())
        await d._task
        return f, act
    f, act = run(go())
    assert act.status == "done" and act.hypothesis_held is True
    assert f.applied == [{"fault": "x"}]
    assert f.resets >= 2  # before the run, at recovery and at the end
    assert act.fault_started and act.fault_ended


def test_experiment_aborts_and_removes_fault():
    async def go():
        f = Fake([1.0] * 4 + [0.1] * 50)
        d = f.drills()
        s = spec()
        s["steady_state"]["abort_at"] = 0.5
        act = d.start("experiment", "l", "t", "me", s)
        await d._task
        return f, act
    f, act = run(go())
    assert act.status == "aborted" and act.hypothesis_held is False
    assert "Abort condition" in act.reason
    assert f.resets >= 2


def test_threshold_breach_fails_hypothesis_without_abort():
    async def go():
        f = Fake([1.0] * 4 + [0.8] * 50)
        d = f.drills()
        act = d.start("experiment", "l", "t", "me", spec())
        await d._task
        return act
    act = run(go())
    assert act.status == "done" and act.hypothesis_held is False


def test_stop_resets_and_only_one_activity_at_a_time():
    async def go():
        f = Fake()
        d = f.drills()
        d.start("incident", "l", "t", "me", {"duration_s": 30, "timeline": [{"at": 0, "set": {"a": 1}, "fault": True}]})
        try:
            d.start("incident", "l2", "t", "you", {"duration_s": 30})
            raise AssertionError("second start should be refused")
        except RuntimeError as e:
            assert "still running" in str(e)
        await asyncio.sleep(0.1)
        before = f.resets
        await d.stop("Stopped by test")
        return f, d, before
    f, d, before = run(go())
    assert d.current.status == "stopped" and f.resets == before + 1
    assert f.applied == [{"a": 1}] and d.current.fault_started


def test_incident_timeline_after_and_resolved():
    async def go():
        f = Fake()
        d = f.drills()
        act = d.start("incident", "l", "t", "me", {"duration_s": 3.5, "timeline": [
            {"at": 0, "set": {"a": 1}, "fault": True}, {"after": 0.1, "set": {"b": 2}, "resolved": True}]})
        await d._task
        return f, act
    f, act = run(go())
    assert f.applied == [{"a": 1}, {"b": 2}]
    assert act.status == "done" and act.fault_ended >= act.fault_started


def test_internal_error_still_resets():
    async def go():
        f = Fake()

        async def boom(s):
            raise ValueError("bad fault")
        d = Drills(boom, f.load, f.reset, f.query)
        act = d.start("incident", "l", "t", "me", {"duration_s": 5, "timeline": [{"at": 0, "set": {"a": 1}}]})
        await d._task
        return f, act
    f, act = run(go())
    assert act.status == "stopped" and "bad fault" in act.reason and f.resets >= 2
