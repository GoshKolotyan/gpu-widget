import dataclasses

import pytest

from gpuwidget.collectors.base import Sample


def test_sample_holds_a_reading():
    s = Sample(key="gpu.util", value=99.0, maximum=100.0, unit="%", text="99%")
    assert s.key == "gpu.util"
    assert s.value == 99.0
    assert s.maximum == 100.0
    assert s.unit == "%"
    assert s.text == "99%"


def test_sample_value_may_be_none_to_mark_a_gap():
    s = Sample(key="cpu.util", value=None, maximum=100.0, unit="%", text="—")
    assert s.value is None


def test_sample_is_frozen():
    s = Sample(key="gpu.util", value=1.0, maximum=100.0, unit="%", text="1%")
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.value = 2.0
