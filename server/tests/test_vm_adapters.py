"""Every course's VictoriaMetrics adapter turns values into JSON-safe numbers.

A query can evaluate to +Inf, -Inf or NaN (a ratio over a zero rate); those must stay
strings, because JSON has no such numbers and the API would fail with a 500.
"""

import importlib.util
from pathlib import Path

import pytest

ADAPTERS = sorted((Path(__file__).resolve().parents[2] / "courses").glob("*/backends/victoriametrics/adapter.py"))


def load(path: Path):
    spec = importlib.util.spec_from_file_location(f"vm_adapter_{path.parts[-4]}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("path", ADAPTERS, ids=lambda p: p.parts[-4])
def test_num_keeps_non_finite_values_as_strings(path):
    num = load(path)._num
    assert [num(v) for v in ("+Inf", "-Inf", "NaN")] == ["+Inf", "-Inf", "NaN"]
    assert num("3") == 3 and isinstance(num("3"), int)
    assert num("2.5") == 2.5
    assert num("1e20") == 1e20
    assert num("abc") == "abc"


def test_every_vm_adapter_is_covered():
    assert len(ADAPTERS) >= 4
