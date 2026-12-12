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


def test_boolean_true_is_rejected_for_poll_interval_ms(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval_ms": True}))
    assert load(str(path))["poll_interval_ms"] == 1000


def test_valid_history_seconds_is_kept(tmp_path):
    """Test that a valid custom history_seconds value is preserved."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"history_seconds": 60}))
    cfg = load(str(path))
    assert cfg["history_seconds"] == 60, "Valid custom value should be kept"


def test_negative_opacity_is_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"opacity": -0.5}))
    assert load(str(path))["opacity"] == 0.88


def test_zero_opacity_is_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"opacity": 0.0}))
    assert load(str(path))["opacity"] == 0.88


def test_boolean_true_is_rejected_for_opacity(tmp_path):
    """Test that boolean true is rejected for opacity (not coerced to float)."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"opacity": True}))
    assert load(str(path))["opacity"] == 0.88


def test_gpu_index_zero_is_accepted(tmp_path):
    """Verify that gpu_index >= 0 accepts 0 (not just > 0)."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"gpu_index": 0}))
    cfg = load(str(path))
    assert cfg["gpu_index"] == 0


def test_negative_gpu_index_is_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"gpu_index": -1}))
    assert load(str(path))["gpu_index"] == 0


def test_window_x_and_y_can_be_none(tmp_path):
    """Test that window x and y explicitly set to None are preserved."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"window": {"x": None, "y": None}}))
    cfg = load(str(path))
    assert cfg["window"]["x"] is None
    assert cfg["window"]["y"] is None


def test_invalid_window_width_is_rejected(tmp_path):
    """Test that negative/zero width values are rejected."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"window": {"width": 0}}))
    cfg = load(str(path))
    assert cfg["window"]["width"] == 420, "Invalid width falls back to default"


def test_invalid_window_height_is_rejected(tmp_path):
    """Test that negative height values are rejected."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"window": {"height": -100}}))
    cfg = load(str(path))
    assert cfg["window"]["height"] == 400, "Invalid height falls back to default"


def test_non_list_storage_mounts_is_rejected(tmp_path):
    """Test that non-list mounts value is rejected."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"storage": {"mounts": "/"}}))
    cfg = load(str(path))
    assert cfg["storage"]["mounts"] == ["/"], "Invalid mounts falls back to default"


def test_non_string_storage_mount_items_are_rejected(tmp_path):
    """Test that non-string mount items are rejected."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"storage": {"mounts": ["/", 123]}}))
    cfg = load(str(path))
    assert cfg["storage"]["mounts"] == ["/"], "Invalid mount items fall back to default"


def test_non_string_storage_device_is_rejected(tmp_path):
    """Test that non-string device value is rejected."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"storage": {"device": 123}}))
    cfg = load(str(path))
    assert cfg["storage"]["device"] == "nvme0n1", "Invalid device falls back to default"


def test_empty_storage_device_is_rejected(tmp_path):
    """Test that empty string device is rejected."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"storage": {"device": ""}}))
    cfg = load(str(path))
    assert cfg["storage"]["device"] == "nvme0n1", "Empty device falls back to default"


def test_json_array_at_root_falls_back_to_defaults(tmp_path):
    """Test that JSON array at root (not dict) triggers fallback."""
    path = tmp_path / "config.json"
    path.write_text('[1, 2, 3]')
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 1000, "Non-dict JSON falls back to defaults"


def test_unknown_config_keys_are_ignored(tmp_path):
    """Test that unknown config keys are ignored without breaking other keys."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"unknown_key": "value", "poll_interval_ms": 500}))
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 500
    assert "unknown_key" not in cfg


def test_gpu_index_valid_value_is_kept(tmp_path):
    """Test that a valid custom gpu_index value is preserved."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"gpu_index": 2}))
    cfg = load(str(path))
    assert cfg["gpu_index"] == 2, "Valid gpu_index should be kept"


def test_charts_valid_value_is_kept(tmp_path):
    """Test that a valid custom charts value is preserved."""
    path = tmp_path / "config.json"
    custom_charts = ["gpu.util", "cpu.util"]
    path.write_text(json.dumps({"charts": custom_charts}))
    cfg = load(str(path))
    assert cfg["charts"] == custom_charts, "Valid charts should be kept"


def test_show_storage_block_false_is_kept(tmp_path):
    """Test that show_storage_block can be set to false."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"show_storage_block": False}))
    cfg = load(str(path))
    assert cfg["show_storage_block"] is False, "Valid show_storage_block=false should be kept"


def test_storage_valid_value_is_kept(tmp_path):
    """Test that a valid custom storage value is preserved."""
    path = tmp_path / "config.json"
    custom_storage = {"mounts": ["/mnt/data"], "device": "sda1"}
    path.write_text(json.dumps({"storage": custom_storage}))
    cfg = load(str(path))
    assert cfg["storage"]["mounts"] == ["/mnt/data"]
    assert cfg["storage"]["device"] == "sda1"
