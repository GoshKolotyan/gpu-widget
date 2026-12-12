import pytest

from gpuwidget.history import History, capacity_for


def test_capacity_is_history_seconds_over_poll_interval():
    assert capacity_for(history_seconds=120, poll_interval_ms=1000) == 120
    assert capacity_for(history_seconds=120, poll_interval_ms=500) == 240
    # Rounds up, so a non-dividing interval still covers the whole window.
    assert capacity_for(history_seconds=10, poll_interval_ms=3000) == 4


def test_capacity_is_never_below_two_so_geometry_has_a_span():
    assert capacity_for(history_seconds=1, poll_interval_ms=60000) == 2


def test_series_is_empty_before_any_push():
    assert History(capacity=3).series("gpu.util") == []


def test_push_appends_in_order():
    h = History(capacity=5)
    for v in (1.0, 2.0, 3.0):
        h.push("gpu.util", v)
    assert h.series("gpu.util") == [1.0, 2.0, 3.0]


def test_oldest_samples_are_evicted_at_capacity():
    h = History(capacity=3)
    for v in (1.0, 2.0, 3.0, 4.0, 5.0):
        h.push("gpu.util", v)
    assert h.series("gpu.util") == [3.0, 4.0, 5.0]


def test_keys_are_independent():
    h = History(capacity=3)
    h.push("gpu.util", 1.0)
    h.push("cpu.util", 9.0)
    h.push("gpu.util", 2.0)
    assert h.series("gpu.util") == [1.0, 2.0]
    assert h.series("cpu.util") == [9.0]


def test_gaps_are_preserved_in_position():
    h = History(capacity=5)
    for v in (1.0, None, 3.0):
        h.push("gpu.util", v)
    assert h.series("gpu.util") == [1.0, None, 3.0]


def test_capacity_is_exposed_for_geometry():
    assert History(capacity=120).capacity == 120


def test_returned_series_is_a_copy_callers_cannot_corrupt():
    h = History(capacity=3)
    h.push("gpu.util", 1.0)
    h.series("gpu.util").append(99.0)
    assert h.series("gpu.util") == [1.0]


def test_history_init_rejects_capacity_below_two():
    """History.__init__ rejects capacity < 2 outright (distinct from capacity_for floor)."""
    with pytest.raises(ValueError, match="capacity must be at least 2"):
        History(capacity=1)


def test_history_init_rejects_capacity_zero():
    """History.__init__ rejects capacity < 2 outright (distinct from capacity_for floor)."""
    with pytest.raises(ValueError, match="capacity must be at least 2"):
        History(capacity=0)
