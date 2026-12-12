from pathlib import Path

import pytest

from gpuwidget.collectors.memory import MemoryCollector

FIXTURES = Path(__file__).parent / "fixtures"


def collector() -> MemoryCollector:
    return MemoryCollector(path=str(FIXTURES / "proc_meminfo"))


def test_used_is_total_minus_available():
    (sample,) = collector().read()
    assert sample.key == "mem.used"
    assert sample.value == pytest.approx(16.0)
    assert sample.maximum == pytest.approx(32.0)
    assert sample.unit == "GiB"


def test_text_shows_used_over_total():
    (sample,) = collector().read()
    assert sample.text == "16.0/32.0 GB"


def test_used_does_not_derive_from_memfree():
    # MemFree in the fixture is 8 GiB, which would give used = 24.0 GiB.
    # MemAvailable is the correct basis and gives 16.0 GiB.
    (sample,) = collector().read()
    assert sample.value != pytest.approx(24.0)


def test_describe():
    assert collector().describe() == "RAM"
