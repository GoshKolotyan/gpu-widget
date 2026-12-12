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


def test_fraction_lower_clamp_guards_negative_percent():
    # Boundary guard: negative used feeds percent(-5, 20)=-33, unclamped fraction=-0.33.
    # This is not a realistic disk state (used cannot be negative), but storage_rows is
    # handed Sample objects by a caller and must guard against malformed input so the
    # painting task does not render a negative-width rectangle.
    (row,) = storage_rows(samples(-5.0, 20.0, 100.0, "/"), ["/"])
    assert row.percent == -33
    assert row.fraction == 0.0  # Clamped; without max(..., 0.0) this fails


def test_fraction_upper_clamp_guards_negative_avail():
    # Boundary guard: negative avail feeds percent(100, -50)=200, unclamped fraction=2.0.
    # Again not realistic, but guards the painting task against invalid rectangle widths.
    (row,) = storage_rows(samples(100.0, -50.0, 100.0, "/"), ["/"])
    assert row.percent == 200
    assert row.fraction == 1.0  # Clamped; without min(..., 1.0) this fails


def test_mixed_gap_used_missing_avail_valid():
    # Mixed-gap case: avail key present and valid, used key missing.
    data = [Sample("disk.avail:/", 50.0, 100.0, "GiB", "")]
    (row,) = storage_rows(data, ["/"])
    assert row.percent is None
    assert row.used_text == "—"
    assert row.avail_text == "—"
    assert row.total_text == "—"


def test_mixed_gap_avail_missing_used_valid():
    # Mixed-gap case: used key present and valid, avail key missing.
    data = [Sample("disk.used:/", 50.0, 100.0, "GiB", "")]
    (row,) = storage_rows(data, ["/"])
    assert row.percent is None
    assert row.avail_text == "—"


def test_mixed_gap_used_none_avail_valid():
    # Mixed-gap case: avail present and valid, used value is None.
    data = [
        Sample("disk.used:/", None, 0.0, "GiB", "—"),
        Sample("disk.avail:/", 50.0, 100.0, "GiB", ""),
    ]
    (row,) = storage_rows(data, ["/"])
    assert row.percent is None
    assert row.used_text == "—"


def test_mixed_gap_avail_none_used_valid():
    # Mixed-gap case: used present and valid, avail value is None.
    data = [
        Sample("disk.used:/", 50.0, 100.0, "GiB", ""),
        Sample("disk.avail:/", None, 0.0, "GiB", "—"),
    ]
    (row,) = storage_rows(data, ["/"])
    assert row.percent is None
    assert row.avail_text == "—"
