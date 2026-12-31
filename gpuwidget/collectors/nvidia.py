"""NVIDIA GPU metrics.

NVML (via pynvml) is the primary backend: an in-process call costs
microseconds, where spawning `nvidia-smi` costs 40-60 ms per tick on the
target machine. The subprocess backend exists only as a fallback for when
the bindings cannot reach the driver.

Both backends funnel through `build_samples`, so they cannot drift apart
in key names, units or formatting.
"""

import subprocess

from .base import Sample

GIB = float(1024 ** 3)

SMI_FIELDS = (
    "utilization.gpu",
    "memory.used",
    "memory.total",
    "temperature.gpu",
    "power.draw",
    "power.limit",
    "clocks.sm",
)


def _format_clock(mhz: float) -> str:
    return f"{mhz / 1000:.1f}GHz" if mhz >= 1000 else f"{mhz:.0f}MHz"


def build_samples(
    util_pct: float,
    used_gib: float,
    total_gib: float,
    temp_c: float,
    power_w: float,
    limit_w: float,
    clock_mhz: float,
) -> list[Sample]:
    """Format one GPU reading. The single source of truth for GPU keys."""
    return [
        Sample("gpu.util", util_pct, 100.0, "%", f"{util_pct:.0f}%"),
        Sample(
            "gpu.vram",
            used_gib,
            total_gib,
            "GiB",
            f"{used_gib:.1f} / {total_gib:.0f} GB",
        ),
        Sample("gpu.temp", temp_c, 100.0, "C", f"{temp_c:.0f}°C"),
        Sample("gpu.power", power_w, limit_w, "W", f"{power_w:.0f}W"),
        Sample(
            "gpu.clock_sm",
            clock_mhz,
            clock_mhz if clock_mhz > 0 else 1.0,
            "MHz",
            _format_clock(clock_mhz),
        ),
    ]


class NvidiaCollector:
    """Primary backend. `nvml` is injected so tests need no GPU."""

    def __init__(self, index: int = 0, nvml=None) -> None:
        if nvml is None:
            import pynvml

            nvml = pynvml
        self._nvml = nvml
        nvml.nvmlInit()
        self._handle = nvml.nvmlDeviceGetHandleByIndex(index)
        name = nvml.nvmlDeviceGetName(self._handle)
        self._name = name.decode() if isinstance(name, bytes) else name
        self._limit_w = nvml.nvmlDeviceGetPowerManagementLimit(self._handle) / 1000.0

    def describe(self) -> str:
        return self._name

    def read(self) -> list[Sample]:
        nvml, handle = self._nvml, self._handle
        util = nvml.nvmlDeviceGetUtilizationRates(handle)
        mem = nvml.nvmlDeviceGetMemoryInfo(handle)
        return build_samples(
            util_pct=float(util.gpu),
            used_gib=mem.used / GIB,
            total_gib=mem.total / GIB,
            temp_c=float(
                nvml.nvmlDeviceGetTemperature(handle, nvml.NVML_TEMPERATURE_GPU)
            ),
            power_w=nvml.nvmlDeviceGetPowerUsage(handle) / 1000.0,
            limit_w=self._limit_w,
            clock_mhz=float(nvml.nvmlDeviceGetClockInfo(handle, nvml.NVML_CLOCK_SM)),
        )

    def processes(self) -> dict[int, float]:
        """VRAM in GiB per compute process (CUDA jobs, not desktop apps)."""
        found = self._nvml.nvmlDeviceGetComputeRunningProcesses(self._handle)
        # usedGpuMemory is None where the driver does not report it.
        return {p.pid: p.usedGpuMemory / GIB for p in found if p.usedGpuMemory}


class NvidiaSmiCollector:
    """Fallback backend. Parses one CSV row per call."""

    def __init__(self, index: int = 0, runner=subprocess.check_output) -> None:
        self._runner = runner
        self._cmd = [
            "nvidia-smi",
            f"--id={index}",
            f"--query-gpu={','.join(SMI_FIELDS)}",
            "--format=csv,noheader,nounits",
        ]
        self._processes_cmd = [
            "nvidia-smi",
            f"--id={index}",
            "--query-compute-apps=pid,used_memory",
            "--format=csv,noheader,nounits",
        ]
        self._name_cmd = [
            "nvidia-smi",
            f"--id={index}",
            "--query-gpu=name",
            "--format=csv,noheader",
        ]

    def describe(self) -> str:
        try:
            raw = self._runner(self._name_cmd)
        except (OSError, subprocess.SubprocessError):
            return "NVIDIA GPU"
        if isinstance(raw, bytes):
            raw = raw.decode()
        return raw.strip() or "NVIDIA GPU"

    def read(self) -> list[Sample]:
        raw = self._runner(self._cmd)
        if isinstance(raw, bytes):
            raw = raw.decode()
        util, used_mib, total_mib, temp, power, limit, clock = (
            float(v) for v in raw.strip().splitlines()[0].split(",")
        )
        return build_samples(
            util_pct=util,
            used_gib=used_mib / 1024.0,
            total_gib=total_mib / 1024.0,
            temp_c=temp,
            power_w=power,
            limit_w=limit,
            clock_mhz=clock,
        )

    def processes(self) -> dict[int, float]:
        raw = self._runner(self._processes_cmd)
        if isinstance(raw, bytes):
            raw = raw.decode()
        out: dict[int, float] = {}
        for line in raw.splitlines():
            pid, _, used_mib = line.partition(",")
            try:
                out[int(pid)] = float(used_mib) / 1024.0
            except ValueError:
                continue  # "[N/A]" where the driver hides per-process memory
        return out


def make_gpu_collector(index: int = 0, nvml=None, runner=subprocess.check_output):
    """Return the best available GPU collector, or None if there is none.

    Returning None rather than raising is deliberate: per the spec the
    widget still starts with CPU and RAM charts when no GPU is reachable.
    """
    try:
        return NvidiaCollector(index=index, nvml=nvml)
    except Exception:
        pass
    try:
        collector = NvidiaSmiCollector(index=index, runner=runner)
        collector.read()  # prove it works before committing to it
        return collector
    except Exception:
        return None
