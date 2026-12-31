import pytest

from gpuwidget.collectors.nvidia import (
    NvidiaCollector,
    NvidiaSmiCollector,
    build_samples,
    make_gpu_collector,
)

GIB = 1024 ** 3


class _Util:
    gpu = 36
    memory = 19


class _Mem:
    used = 8 * GIB
    free = 4 * GIB
    total = 12 * GIB


class FakeNvml:
    """Mimics the pynvml module surface the collector touches."""

    NVML_TEMPERATURE_GPU = 0
    NVML_CLOCK_SM = 1

    def __init__(self, name="NVIDIA GeForce RTX 3060"):
        self._name = name
        self.init_calls = 0

    def nvmlInit(self):
        self.init_calls += 1

    def nvmlDeviceGetHandleByIndex(self, index):
        return f"handle{index}"

    def nvmlDeviceGetName(self, handle):
        return self._name

    def nvmlDeviceGetUtilizationRates(self, handle):
        return _Util()

    def nvmlDeviceGetMemoryInfo(self, handle):
        return _Mem()

    def nvmlDeviceGetTemperature(self, handle, sensor):
        return 48

    def nvmlDeviceGetPowerUsage(self, handle):
        return 15600  # milliwatts

    def nvmlDeviceGetPowerManagementLimit(self, handle):
        return 170000  # milliwatts

    def nvmlDeviceGetClockInfo(self, handle, clock):
        return 1905  # MHz


def keyed(samples):
    return {s.key: s for s in samples}


def test_emits_the_five_expected_keys_in_order():
    samples = NvidiaCollector(nvml=FakeNvml()).read()
    assert [s.key for s in samples] == [
        "gpu.util",
        "gpu.vram",
        "gpu.temp",
        "gpu.power",
        "gpu.clock_sm",
    ]


def test_converts_bytes_to_gib():
    s = keyed(NvidiaCollector(nvml=FakeNvml()).read())["gpu.vram"]
    assert s.value == pytest.approx(8.0)
    assert s.maximum == pytest.approx(12.0)
    assert s.text == "8.0 / 12 GB"


def test_converts_milliwatts_to_watts():
    s = keyed(NvidiaCollector(nvml=FakeNvml()).read())["gpu.power"]
    assert s.value == pytest.approx(15.6)
    assert s.maximum == pytest.approx(170.0)
    assert s.text == "16W"


def test_formats_clock_above_a_gigahertz_in_ghz():
    s = keyed(NvidiaCollector(nvml=FakeNvml()).read())["gpu.clock_sm"]
    assert s.value == pytest.approx(1905.0)
    assert s.text == "1.9GHz"


def test_decodes_a_bytes_device_name_from_older_pynvml():
    c = NvidiaCollector(nvml=FakeNvml(name=b"NVIDIA GeForce RTX 3060"))
    assert c.describe() == "NVIDIA GeForce RTX 3060"


def test_a_raising_nvml_call_propagates_so_app_can_make_it_a_gap():
    class Broken(FakeNvml):
        def nvmlDeviceGetUtilizationRates(self, handle):
            raise RuntimeError("NVML_ERROR_UNKNOWN")

    with pytest.raises(RuntimeError):
        NvidiaCollector(nvml=Broken()).read()


def test_smi_fallback_parses_csv_into_identical_keys():
    def runner(cmd):
        return b"36, 8192, 12288, 48, 15.60, 170.00, 1905\n"

    samples = NvidiaSmiCollector(runner=runner).read()
    assert [s.key for s in samples] == [
        "gpu.util",
        "gpu.vram",
        "gpu.temp",
        "gpu.power",
        "gpu.clock_sm",
    ]
    assert keyed(samples)["gpu.vram"].value == pytest.approx(8.0)
    assert keyed(samples)["gpu.power"].value == pytest.approx(15.6)


def test_factory_falls_back_to_smi_when_nvml_init_fails():
    class DeadNvml(FakeNvml):
        def nvmlInit(self):
            raise RuntimeError("driver/library version mismatch")

    def runner(cmd):
        return b"36, 8192, 12288, 48, 15.60, 170.00, 1905\n"

    c = make_gpu_collector(nvml=DeadNvml(), runner=runner)
    assert isinstance(c, NvidiaSmiCollector)


def test_factory_returns_none_when_both_backends_fail():
    class DeadNvml(FakeNvml):
        def nvmlInit(self):
            raise RuntimeError("no driver")

    def runner(cmd):
        raise FileNotFoundError("nvidia-smi")

    assert make_gpu_collector(nvml=DeadNvml(), runner=runner) is None


def test_smi_fallback_reports_the_real_gpu_name():
    c = NvidiaSmiCollector(runner=lambda cmd: b"NVIDIA GeForce RTX 3060\n")
    assert c.describe() == "NVIDIA GeForce RTX 3060"


def test_smi_fallback_name_survives_a_failing_query():
    def boom(cmd):
        raise OSError("no nvidia-smi")

    assert NvidiaSmiCollector(runner=boom).describe() == "NVIDIA GPU"


def test_nvml_processes_skip_unreported_memory():
    class Proc:
        def __init__(self, pid, used):
            self.pid, self.usedGpuMemory = pid, used

    class Nvml(FakeNvml):
        def nvmlDeviceGetComputeRunningProcesses(self, handle):
            return [Proc(1, 2 * GIB), Proc(2, None)]

    assert NvidiaCollector(nvml=Nvml()).processes() == {1: 2.0}


def test_smi_processes_skip_unreported_memory():
    c = NvidiaSmiCollector(runner=lambda cmd: b"1, 2048\n2, [N/A]\n")
    assert c.processes() == {1: 2.0}
