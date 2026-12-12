from pathlib import Path

import pytest

from gpuwidget.collectors.disk import (
    DiskCollector,
    PSEUDO_FSTYPES,
    gb_ceil,
    mount_fstype,
    percent,
    usage,
)

FIXTURES = Path(__file__).parent / "fixtures"
MOUNTS = str(FIXTURES / "proc_mounts")


class FakeStat:
    """os.statvfs_result stand-in.

    These block counts were captured from the target machine's root
    filesystem, so the expected GiB figures are real-world values. They
    are pinned as literals rather than read from a live statvfs so the
    test stays deterministic as the real disk fills and empties."""

    f_frsize = 4096
    f_blocks = 59_259_602
    f_bfree = 7_281_975
    f_bavail = 4_253_559


def test_used_derives_from_bfree_not_bavail():
    used, avail, total, _ = usage(FakeStat())
    assert used == pytest.approx(198.28, abs=0.01)
    assert avail == pytest.approx(16.23, abs=0.01)
    assert total == pytest.approx(226.06, abs=0.01)
    # The wrong formula, total - avail, would give 209.83 GiB. That is the
    # 11.55 GiB of root-reserved blocks, and it is the bug this guards.
    assert used != pytest.approx(total - avail, abs=0.01)


def test_percent_matches_df_which_rounds_up_over_used_plus_avail():
    assert percent(198.28, 16.23) == 93
    # Over total it would be 87.7 -> 88, which is not what df prints.


def test_percent_rounds_up_rather_than_to_nearest():
    assert percent(90.1, 9.9) == 91


def test_gb_ceil_rounds_up_like_df_h():
    # `df -h /` prints 199G for 198.28 GiB and 17G for 16.23 GiB.
    assert gb_ceil(198.28) == 199
    assert gb_ceil(16.23) == 17
    assert gb_ceil(226.06) == 227
    assert gb_ceil(5.0) == 5


def test_full_disk_is_a_hundred_percent_not_a_zero_division():
    assert percent(100.0, 0.0) == 100


def test_empty_filesystem_does_not_divide_by_zero():
    assert percent(0.0, 0.0) == 100


def test_collector_emits_used_and_avail_per_mount():
    c = DiskCollector(
        mounts=["/"], mounts_path=MOUNTS, statvfs=lambda m: FakeStat()
    )
    samples = c.read()
    assert [s.key for s in samples] == ["disk.used:/", "disk.avail:/"]
    assert samples[0].value == pytest.approx(198.28, abs=0.01)
    assert samples[0].maximum == pytest.approx(226.06, abs=0.01)
    assert samples[0].text == "199", "display GB round up, matching df -h"


def test_pseudo_filesystems_are_rejected_at_startup():
    c = DiskCollector(
        mounts=["/", "/snap/core22/2045"],
        mounts_path=MOUNTS,
        statvfs=lambda m: FakeStat(),
    )
    assert c.mounts == ["/"]


def test_unknown_mount_is_rejected_at_startup():
    c = DiskCollector(
        mounts=["/nonexistent"], mounts_path=MOUNTS, statvfs=lambda m: FakeStat()
    )
    assert c.mounts == []
    assert c.read() == []


def test_mount_fstype_reads_proc_mounts():
    assert mount_fstype("/", MOUNTS) == "ext4"
    assert mount_fstype("/run", MOUNTS) == "tmpfs"
    assert mount_fstype("/nope", MOUNTS) is None


def test_mount_fstype_shadowing_last_entry_wins():
    """When a mount point appears twice, the later entry wins.

    This guards against future "optimizations" that early-return on first
    match, which would silently reverse the semantics.
    """
    assert mount_fstype("/mnt/stacked", MOUNTS) == "ext4"


def test_network_filesystems_are_excluded_from_polling():
    # statvfs on a hung network mount blocks indefinitely in the kernel, and
    # that call runs on the GTK main-loop thread, so these must never be
    # pollable: a frozen statvfs call here freezes the entire widget.
    for fstype in ("nfs", "nfs4", "cifs", "smb3", "fuse.sshfs", "ceph", "glusterfs", "afs"):
        assert fstype in PSEUDO_FSTYPES, f"{fstype} must be excluded"


def test_an_nfs_mount_is_rejected_at_startup():
    # End-to-end: a configured mount that is actually nfs4 (per the fixture
    # proc_mounts) must not survive DiskCollector's startup filtering, or
    # its statvfs would run on every tick and could hang the UI thread.
    c = DiskCollector(
        mounts=["/", "/mnt/nfs_share"],
        mounts_path=MOUNTS,
        statvfs=lambda m: FakeStat(),
    )
    assert c.mounts == ["/"]


def test_statvfs_raising_mid_run_yields_gaps_for_that_mount():
    def boom(mount):
        raise OSError("filesystem unmounted")

    c = DiskCollector(mounts=["/"], mounts_path=MOUNTS, statvfs=boom)
    samples = c.read()
    assert [s.value for s in samples] == [None, None]
    assert samples[0].text == "—"
