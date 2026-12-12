import pytest

from gpuwidget import theme


def test_hex_to_unit_floats():
    assert theme.rgb("#FFFFFF") == (1.0, 1.0, 1.0)
    assert theme.rgb("#000000") == (0.0, 0.0, 0.0)


def test_nvidia_green_parses_to_expected_channels():
    r, g, b = theme.rgb("#76B900")
    assert r == pytest.approx(118 / 255)
    assert g == pytest.approx(185 / 255)
    assert b == pytest.approx(0.0)


def test_hex_without_leading_hash_is_accepted():
    assert theme.rgb("76B900") == theme.rgb("#76B900")


def test_palette_matches_the_spec():
    assert theme.CARD == "#14161A"
    assert theme.TEXT == "#E6E8EC"
    assert theme.TEXT_DIM == "#9AA0AA"
    assert theme.SERIES["gpu.util"] == "#76B900"
    assert theme.SERIES["gpu.vram"] == "#4C9EF0"
    assert theme.SERIES["cpu.util"] == "#F0A24C"
    assert theme.SERIES["mem.used"] == "#B07CF0"


def test_every_charted_key_has_a_color():
    from gpuwidget.config import DEFAULTS

    for key in DEFAULTS["charts"]:
        assert key in theme.SERIES, f"{key} has no series color"
