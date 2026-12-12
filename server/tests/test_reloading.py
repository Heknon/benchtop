import threading
import time

from benchtop import plugins
from benchtop.reloading import Reloader, load_yaml


def test_load_yaml_matches_safe_load():
    assert load_yaml("a: 1\nb: [x, y]\nc: {d: true}\n") == {"a": 1, "b": ["x", "y"], "c": {"d": True}}


def test_slow_reload_does_not_hold_up_the_caller():
    release = threading.Event()
    calls = []
    r = Reloader(lambda: (calls.append(1), release.wait(5)), "slow", every=0, wait=0.05)
    t = time.monotonic()
    r.poke()
    assert time.monotonic() - t < 1
    r.poke()  # still running: not started twice
    release.set()
    r._thread.join(5)
    assert calls == [1]


def test_quick_reload_finishes_before_the_caller_continues():
    calls = []
    r = Reloader(lambda: calls.append(1), "quick", every=0, wait=1)
    r.poke()
    assert calls == [1]


def test_reloads_are_rate_limited():
    calls = []
    r = Reloader(lambda: calls.append(1), "limited", every=60, wait=1)
    r.poke()
    r.poke()
    assert calls == [1]


def test_failed_reload_is_logged_not_raised():
    r = Reloader(lambda: 1 / 0, "broken", every=0, wait=1)
    r.poke()


def test_lesson_is_reparsed_only_when_its_files_change(tmp_path):
    d = tmp_path / "hello"
    d.mkdir()
    (d / "lesson.md").write_text("---\ntitle: One\n---\nBody\n")
    first = plugins._read_lesson("p", "m", d)
    assert first.meta["title"] == "One"
    assert plugins._read_lesson("p", "m", d) is first  # unchanged: cached
    (d / "lesson.md").write_text("---\ntitle: Two, longer\n---\nBody\n")
    assert plugins._read_lesson("p", "m", d).meta["title"] == "Two, longer"
    (d / "starter.py").write_text("print(1)\n")
    assert "starter" in plugins._read_lesson("p", "m", d).files
