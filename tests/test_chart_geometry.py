import pytest

from gpuwidget.chart import series_to_points


def test_full_series_spans_the_whole_width():
    pts = series_to_points([0.0, 50.0, 100.0], 100.0, 200.0, 50.0, capacity=3)
    assert len(pts) == 1
    xs = [x for x, _ in pts[0]]
    assert xs == [0.0, 100.0, 200.0]


def test_zero_maps_to_the_bottom_and_maximum_to_the_top():
    pts = series_to_points([0.0, 100.0], 100.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert run[0][1] == 40.0  # cairo y grows downward: 0 is the bottom
    assert run[1][1] == 0.0


def test_partial_series_is_right_anchored_leaving_the_left_blank():
    # Two samples in a 5-slot window: they occupy the rightmost 2 slots.
    pts = series_to_points([10.0, 20.0], 100.0, 400.0, 50.0, capacity=5)
    (run,) = pts
    xs = [x for x, _ in run]
    assert xs[-1] == 400.0, "newest sample must sit on the right edge"
    assert xs == [300.0, 400.0]
    assert min(xs) > 0.0, "left portion stays empty until the buffer fills"


def test_an_interior_gap_splits_the_line_into_two_runs():
    pts = series_to_points(
        [10.0, 20.0, None, 40.0, 50.0], 100.0, 400.0, 50.0, capacity=5
    )
    assert len(pts) == 2
    assert [x for x, _ in pts[0]] == [0.0, 100.0]
    assert [x for x, _ in pts[1]] == [300.0, 400.0]


def test_leading_and_trailing_gaps_produce_no_empty_runs():
    pts = series_to_points([None, 10.0, None], 100.0, 200.0, 50.0, capacity=3)
    assert len(pts) == 1
    assert len(pts[0]) == 1


def test_an_all_gap_series_draws_nothing():
    assert series_to_points([None, None], 100.0, 100.0, 50.0, capacity=2) == []


def test_an_empty_series_draws_nothing():
    assert series_to_points([], 100.0, 100.0, 50.0, capacity=5) == []


def test_zero_maximum_does_not_divide_by_zero():
    pts = series_to_points([5.0, 7.0], 0.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert [y for _, y in run] == [40.0, 40.0]  # all flat on the baseline


def test_values_above_maximum_are_clamped_inside_the_plot():
    pts = series_to_points([150.0], 100.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert run[0][1] == 0.0  # clamped to the top, never negative


def test_negative_values_are_clamped_to_the_baseline():
    pts = series_to_points([-5.0], 100.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert run[0][1] == 40.0


def test_degenerate_geometry_draws_nothing():
    assert series_to_points([1.0], 100.0, 0.0, 40.0, capacity=2) == []
    assert series_to_points([1.0], 100.0, 100.0, 0.0, capacity=2) == []


def test_more_values_than_capacity_still_ends_on_the_right_edge():
    # Defensive: History caps length, but geometry must not produce
    # negative x if it is ever handed an over-long series.
    pts = series_to_points([1.0] * 7, 100.0, 300.0, 50.0, capacity=5)
    (run,) = pts
    assert run[-1][0] == 300.0
    assert all(x >= 0.0 for x, _ in run)


def test_capacity_less_than_two_draws_nothing():
    # Defensive: Capacity < 2 would cause division by zero at step calculation.
    assert series_to_points([1.0], 100.0, 100.0, 50.0, capacity=1) == []
