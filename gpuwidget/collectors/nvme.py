"""NVMe drive temperature from sysfs.

Two traps are handled here. The config names a block device (nvme0n1) but
the hwmon temperature hangs off the controller (nvme0), so the name is
mapped. And the hwmon directory index is not stable across boots, so the
path is globbed rather than hard-coded.
"""

import glob
import os
import re

from .base import GAP_TEXT, Sample

SYSFS_CLASS_NVME = "/sys/class/nvme"

_NAMESPACE_SUFFIX = re.compile(r"n\d+$")


def controller_name(block_device: str) -> str:
    """Map a block device name to its controller: nvme0n1 -> nvme0."""
    return _NAMESPACE_SUFFIX.sub("", block_device)


def read_nvme_temp(
    device: str, sysfs_class: str = SYSFS_CLASS_NVME
) -> float | None:
    """Drive temperature in Celsius, or None when sysfs does not expose it."""
    pattern = os.path.join(
        sysfs_class, controller_name(device), "hwmon*", "temp1_input"
    )
    for path in sorted(glob.glob(pattern)):
        try:
            with open(path) as handle:
                return int(handle.read().strip()) / 1000.0
        except (OSError, ValueError):
            continue
    return None


class NvmeTempCollector:
    def __init__(
        self,
        device: str = "nvme0n1",
        sysfs_class: str = SYSFS_CLASS_NVME,
    ) -> None:
        self._device = device
        self._sysfs_class = sysfs_class

    def describe(self) -> str:
        return "SSD"

    def read(self) -> list[Sample]:
        temp = read_nvme_temp(self._device, self._sysfs_class)
        if temp is None:
            return [Sample("nvme.temp", None, 100.0, "C", GAP_TEXT)]
        return [Sample("nvme.temp", temp, 100.0, "C", f"{temp:.0f}°C")]
