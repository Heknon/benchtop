from benchtop.engines.s3.checks import _count, _match


def test_match_accepts_min_and_max_bounds():
    # `retries: {min: 5}` in a lesson must fail when nothing was retried.
    assert not _match(0, {"min": 5})
    assert _match(5, {"min": 5})
    assert not _match(11, {"min": 5, "max": 10})
    assert _match(7, {"gte": 5, "lte": 10})


def test_count_reads_ints_as_exact():
    assert _count(80, 80) == (True, "")
    assert _count(55, 80) == (False, "exactly 80")
    assert _count(3, {"max": 2}) == (False, "at most 2")


def test_module_offers_what_the_shared_runtime_calls():
    # course_runtime grades quiz queries through the engine's checks module.
    import re
    from pathlib import Path

    from benchtop.engines.s3 import checks

    runtime = (Path(__file__).parents[1] / "benchtop" / "course_runtime.py").read_text()
    for name in set(re.findall(r"checks\.([A-Za-z_]+)", runtime)):
        assert hasattr(checks, name), name
