import pytest

from gpuwidget.collectors.nvme import (
    NvmeTempCollector,
    controller_name,
    read_device_info,
    read_nvme_temp,
)


@pytest.fixture
def sysfs(tmp_path):
    """Build a miniature sysfs mirroring the target machine's layout."""
    klass = tmp_path / "class" / "nvme" / "nvme0" / "hwmon1"
    klass.mkdir(parents=True)
    (klass / "temp1_input").write_text("40000\n")

    block = tmp_path / "block" / "nvme0n1" / "device"
    block.mkdir(parents=True)
    (block / "model").write_text("KINGSTON SNV2S1000G                     \n")
    (block.parent / "size").write_text("1953525168\n")

    return tmp_path


def test_controller_name_strips_the_namespace_suffix():
    # The config names the block device; hwmon lives under the controller.
    assert controller_name("nvme0n1") == "nvme0"
    assert controller_name("nvme1n2") == "nvme1"
    assert controller_name("nvme0") == "nvme0"


def test_reads_millidegrees_as_celsius(sysfs):
    temp = read_nvme_temp("nvme0n1", sysfs_class=str(sysfs / "class" / "nvme"))
    assert temp == pytest.approx(40.0)


def test_missing_hwmon_path_yields_none_rather_than_raising(sysfs):
    assert read_nvme_temp("nvme9n1", sysfs_class=str(sysfs / "class" / "nvme")) is None


def test_device_info_trims_the_padded_model_and_converts_sectors(sysfs):
    model, capacity = read_device_info(
        "nvme0n1", sysfs_block=str(sysfs / "block")
    )
    assert model == "KINGSTON SNV2S1000G"
    # 1953525168 sectors * 512 bytes = 931.5 GiB
    assert capacity == pytest.approx(931.5, abs=0.1)


def test_missing_device_info_degrades_to_placeholders(sysfs):
    model, capacity = read_device_info("nvme9n9", sysfs_block=str(sysfs / "block"))
    assert model == "unknown"
    assert capacity == 0.0


def test_collector_emits_the_temperature_sample(sysfs):
    c = NvmeTempCollector(
        device="nvme0n1",
        sysfs_class=str(sysfs / "class" / "nvme"),
        sysfs_block=str(sysfs / "block"),
    )
    (sample,) = c.read()
    assert sample.key == "nvme.temp"
    assert sample.value == pytest.approx(40.0)
    assert sample.text == "40°C"


def test_collector_describes_model_and_capacity(sysfs):
    c = NvmeTempCollector(
        device="nvme0n1",
        sysfs_class=str(sysfs / "class" / "nvme"),
        sysfs_block=str(sysfs / "block"),
    )
    assert c.describe() == "KINGSTON SNV2S1000G 931 GB"


def test_absent_temperature_is_a_gap_not_a_crash(sysfs):
    c = NvmeTempCollector(
        device="nvme9n1",
        sysfs_class=str(sysfs / "class" / "nvme"),
        sysfs_block=str(sysfs / "block"),
    )
    (sample,) = c.read()
    assert sample.value is None
    assert sample.text == "—"


def test_garbled_temp_input_returns_none(sysfs):
    """temp1_input existing but non-integer must return None, not raise."""
    klass = sysfs / "class" / "nvme" / "nvme2" / "hwmon1"
    klass.mkdir(parents=True)
    (klass / "temp1_input").write_text("not a number\n")

    temp = read_nvme_temp("nvme2n1", sysfs_class=str(sysfs / "class" / "nvme"))
    assert temp is None


def test_device_info_handles_missing_size(sysfs):
    """Model readable but size missing must return (model, 0.0)."""
    block = sysfs / "block" / "nvme3n1" / "device"
    block.mkdir(parents=True)
    (block / "model").write_text("TEST MODEL\n")
    # Note: no size file created

    model, capacity = read_device_info("nvme3n1", sysfs_block=str(sysfs / "block"))
    assert model == "TEST MODEL"
    assert capacity == 0.0
