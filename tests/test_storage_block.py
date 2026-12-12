import pytest

from gpuwidget.collectors.base import Sample
from gpuwidget.storage_block import WARN_PERCENT, storage_rows


def samples(used, avail, total, mount="/"):
    return [
        Sample(f"disk.used:{mount}", used, total, "GiB", ""),
        Sample(f"disk.avail:{mount}", avail, total, "GiB", ""),
    ]


def test_builds_one_row_per_mount():
    rows = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert len(rows) == 1
    assert rows[0].mount == "/"


def test_percent_uses_the_shared_df_matching_formula():
    (row,) = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert row.percent == 93


def test_fields_round_up_to_whole_gigabytes_like_df():
    # `df -h /` prints 199G used, 17G avail, 227G size for this filesystem,
    # and acceptance criterion 4 requires the widget to agree with it.
    (row,) = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert row.used_text == "199"
    assert row.avail_text == "17"
    assert row.total_text == "227 GB"


def test_fraction_drives_the_bar_and_is_clamped():
    (row,) = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert row.fraction == pytest.approx(0.93, abs=0.01)
    (over,) = storage_rows(samples(300.0, 0.0, 226.06), ["/"])
    assert over.fraction == 1.0


def test_warning_triggers_at_exactly_ninety_percent():
    (at,) = storage_rows(samples(90.0, 10.0, 100.0), ["/"])
    assert at.percent == 90
    assert at.warn is True


def test_warning_is_off_just_below_the_threshold():
    (below,) = storage_rows(samples(89.0, 11.0, 100.0), ["/"])
    assert below.percent == 89
    assert below.warn is False


def test_threshold_constant_is_ninety():
    assert WARN_PERCENT == 90


def test_a_missing_sample_renders_a_dash_rather_than_raising():
    (row,) = storage_rows([], ["/"])
    assert row.percent is None
    assert row.used_text == "—"
    assert row.avail_text == "—"
    assert row.total_text == "—"
    assert row.fraction == 0.0
    assert row.warn is False


def test_a_gap_sample_renders_a_dash():
    gapped = [
        Sample("disk.used:/", None, 0.0, "GiB", "—"),
        Sample("disk.avail:/", None, 0.0, "GiB", "—"),
    ]
    (row,) = storage_rows(gapped, ["/"])
    assert row.percent is None
    assert row.used_text == "—"


def test_mount_order_follows_the_config_not_the_sample_order():
    data = samples(10.0, 90.0, 100.0, "/") + samples(5.0, 5.0, 10.0, "/data")
    rows = storage_rows(data, ["/data", "/"])
    assert [r.mount for r in rows] == ["/data", "/"]


def test_fraction_lower_clamp_at_zero_percent():
    # Verify that the max(pct / 100.0, 0.0) lower clamp is defensive
    (empty,) = storage_rows(samples(0.0, 100.0, 100.0, "/"), ["/"])
    assert empty.percent == 0
    assert empty.fraction == pytest.approx(0.0)
