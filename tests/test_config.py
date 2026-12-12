import json

from gpuwidget.config import DEFAULTS, load, save


def test_missing_file_yields_defaults_and_writes_them(tmp_path):
    path = tmp_path / "config.json"
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 1000
    assert cfg["history_seconds"] == 120
    assert cfg["window"]["width"] == 420
    assert cfg["window"]["height"] == 400
    assert path.exists(), "a default config must be written for the user to edit"


def test_defaults_match_the_spec():
    assert DEFAULTS["opacity"] == 0.88
    assert DEFAULTS["gpu_index"] == 0
    assert DEFAULTS["show_storage_block"] is True
    assert DEFAULTS["storage"] == {"mounts": ["/"], "device": "nvme0n1"}
    assert DEFAULTS["charts"] == [
        "gpu.util",
        "gpu.vram",
        "cpu.util",
        "mem.used",
    ]
    assert DEFAULTS["window"]["x"] is None
    assert DEFAULTS["window"]["y"] is None


def test_user_values_override_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval_ms": 500, "opacity": 0.5}))
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 500
    assert cfg["opacity"] == 0.5
    assert cfg["history_seconds"] == 120, "unspecified keys keep their default"


def test_corrupt_json_falls_back_to_defaults_without_raising(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json at all")
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 1000


def test_one_bad_field_does_not_discard_the_others(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval_ms": "fast", "opacity": 0.4}))
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 1000, "bad field falls back alone"
    assert cfg["opacity"] == 0.4, "good field survives"


def test_nonpositive_poll_interval_is_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval_ms": 0}))
    assert load(str(path))["poll_interval_ms"] == 1000


def test_opacity_outside_the_unit_range_is_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"opacity": 4.0}))
    assert load(str(path))["opacity"] == 0.88


def test_window_position_round_trips(tmp_path):
    path = tmp_path / "config.json"
    cfg = load(str(path))
    cfg["window"]["x"] = 1400
    cfg["window"]["y"] = 24
    save(str(path), cfg)
    assert load(str(path))["window"]["x"] == 1400
    assert load(str(path))["window"]["y"] == 24


def test_save_creates_missing_parent_directories(tmp_path):
    path = tmp_path / "nested" / "deeper" / "config.json"
    save(str(path), dict(DEFAULTS))
    assert path.exists()


def test_loading_does_not_mutate_the_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"window": {"x": 10}}))
    cfg = load(str(path))
    assert cfg["window"]["x"] == 10
    assert DEFAULTS["window"]["x"] is None, "DEFAULTS must stay pristine"
