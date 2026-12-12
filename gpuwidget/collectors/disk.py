"""Filesystem capacity via statvfs.

The arithmetic here is fixed by the spec because the intuitive version is
wrong. `used` must come from f_bfree, not f_bavail: the difference is the
root-reserved blocks ext4 holds back (11.55 GiB on the target machine),
and using f_bavail would overstate usage by 5% and disagree with `df`.
Percent is taken over used + avail and rounded up, which is what `df`
does. Consequently used + avail != total, by design.
"""

import logging
import math
import os

from .base import GAP_TEXT, Sample

log = logging.getLogger(__name__)

GIB = float(1024 ** 3)
PROC_MOUNTS = "/proc/mounts"

# Deny-list: filesystem types whose statvfs result is meaningless (pseudo
# filesystems with no real capacity) or dangerous to call at all (network
# filesystems, where statvfs on a hung mount blocks indefinitely in the
# kernel -- and this call runs on the GTK main-loop thread, so a hang here
# freezes the entire widget: no repaint, no drag, no way to quit).
PSEUDO_FSTYPES = frozenset(
    {
        "tmpfs", "devtmpfs", "squashfs", "overlay", "efivarfs", "autofs",
        "proc", "sysfs",
        # Network filesystems.
        "nfs", "nfs4", "cifs", "smb3", "fuse.sshfs", "ceph", "glusterfs", "afs",
    }
)


def gb_ceil(value: float) -> int:
    """Whole gigabytes, rounded up — the convention `df -h` prints.

    `df -h /` shows 199G for 198.28 GiB and 17G for 16.23 GiB. Truncating
    or rounding to nearest would disagree with it, which acceptance
    criterion 4 forbids.
    """
    return math.ceil(value)


def percent(used_gib: float, avail_gib: float) -> int:
    """Percent full, matching `df`: ceil over used + avail, not over total."""
    denominator = used_gib + avail_gib
    if denominator <= 0:
        return 100
    return math.ceil(100.0 * used_gib / denominator)


def usage(stat) -> tuple[float, float, float, int]:
    """Return (used_gib, avail_gib, total_gib, percent) from a statvfs result."""
    total = stat.f_blocks * stat.f_frsize / GIB
    used = (stat.f_blocks - stat.f_bfree) * stat.f_frsize / GIB
    avail = stat.f_bavail * stat.f_frsize / GIB
    return used, avail, total, percent(used, avail)


def mount_fstype(mount: str, mounts_path: str = PROC_MOUNTS) -> str | None:
    """Filesystem type of `mount`, or None if it is not mounted.

    Later entries win: a mount point can be shadowed by a second mount.
    """
    found = None
    with open(mounts_path) as handle:
        for line in handle:
            fields = line.split()
            if len(fields) >= 3 and fields[1] == mount:
                found = fields[2]
    return found


class DiskCollector:
    def __init__(
        self,
        mounts: list[str],
        mounts_path: str = PROC_MOUNTS,
        statvfs=os.statvfs,
    ) -> None:
        self._statvfs = statvfs
        self.mounts = [m for m in mounts if self._accept(m, mounts_path)]

    def describe(self) -> str:
        return "STORAGE"

    def read(self) -> list[Sample]:
        samples: list[Sample] = []
        for mount in self.mounts:
            try:
                used, avail, total, _ = usage(self._statvfs(mount))
            except OSError as exc:
                log.warning("statvfs(%s) failed: %s", mount, exc)
                samples += [
                    Sample(f"disk.used:{mount}", None, 0.0, "GiB", GAP_TEXT),
                    Sample(f"disk.avail:{mount}", None, 0.0, "GiB", GAP_TEXT),
                ]
                continue
            samples += [
                Sample(
                    f"disk.used:{mount}", used, total, "GiB", f"{gb_ceil(used)}"
                ),
                Sample(
                    f"disk.avail:{mount}", avail, total, "GiB", f"{gb_ceil(avail)}"
                ),
            ]
        return samples

    @staticmethod
    def _accept(mount: str, mounts_path: str) -> bool:
        fstype = mount_fstype(mount, mounts_path)
        if fstype is None:
            log.warning("skipping %s: not mounted", mount)
            return False
        if fstype in PSEUDO_FSTYPES:
            log.warning("skipping %s: fstype %s carries no capacity", mount, fstype)
            return False
        return True
