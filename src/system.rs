use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};

#[derive(Default)]
pub struct Cpu(Option<(u64, u64)>);

impl Cpu {
    pub fn read(&mut self) -> Option<f64> {
        let mut line = String::new();
        BufReader::new(fs::File::open("/proc/stat").ok()?)
            .read_line(&mut line)
            .ok()?;
        self.update(&line)
    }

    fn update(&mut self, line: &str) -> Option<f64> {
        let mut fields = line.split_whitespace();
        if fields.next()? != "cpu" {
            return None;
        }
        // Linux already includes guest time in user and nice.
        let mut ticks = [0u64; 8];
        for tick in &mut ticks {
            *tick = fields.next()?.parse().ok()?;
        }
        let total = ticks.iter().try_fold(0u64, |sum, &v| sum.checked_add(v))?;
        let busy = total - ticks[3] - ticks[4];
        let (old_busy, old_total) = self.0.replace((busy, total))?;
        let elapsed = total.checked_sub(old_total)?;
        let active = busy.checked_sub(old_busy)?;
        (elapsed > 0).then(|| 100.0 * active.min(elapsed) as f64 / elapsed as f64)
    }
}

pub fn memory(info: &str) -> Option<(f64, f64)> {
    let kb = |label: &str| -> Option<u64> {
        info.lines()
            .find_map(|l| l.strip_prefix(label))?
            .split_whitespace()
            .next()?
            .parse()
            .ok()
    };
    let total = kb("MemTotal:")?;
    let used = total.checked_sub(kb("MemAvailable:")?)?;
    (total > 0).then_some((used as f64 / 1048576.0, total as f64 / 1048576.0))
}

pub fn local(mount: &str, table: &str) -> bool {
    let escaped = mount
        .replace('\\', "\\134")
        .replace(' ', "\\040")
        .replace('\t', "\\011");
    let kind = table.lines().rev().find_map(|line| {
        let mut fields = line.split_whitespace();
        if fields.nth(1)? == escaped {
            fields.next()
        } else {
            None
        }
    });
    !matches!(
        kind,
        None | Some(
            "tmpfs"
                | "devtmpfs"
                | "squashfs"
                | "overlay"
                | "efivarfs"
                | "autofs"
                | "proc"
                | "sysfs"
                | "nfs"
                | "nfs4"
                | "cifs"
                | "smb3"
                | "fuse.sshfs"
                | "ceph"
                | "glusterfs"
                | "afs"
                | "9p"
                | "fuse.glusterfs"
                | "fuse.rclone"
        )
    )
}

#[derive(Debug, PartialEq)]
pub struct Disk {
    pub percent: u64,
    pub free: u64,
}

fn usage(total: u64, free: u64, available: u64, size: u64) -> Option<Disk> {
    // df excludes reserved blocks from both used and available.
    let used = u128::from(total.checked_sub(free)?);
    let available = u128::from(available);
    let percent = if used + available == 0 {
        100
    } else {
        (100 * used).div_ceil(used + available) as u64
    };
    Some(Disk {
        percent,
        free: (available * u128::from(size)).div_ceil(1 << 30) as u64,
    })
}

#[cfg(target_os = "linux")]
pub fn disk(path: &str) -> Option<Disk> {
    let s = rustix::fs::statvfs(path).ok()?;
    usage(s.f_blocks, s.f_bfree, s.f_bavail, s.f_frsize)
}

pub fn sensor(device: &str) -> Option<PathBuf> {
    let id = device.strip_prefix("nvme")?.split('n').next()?;
    let controller = id.parse::<u32>().ok()?;
    let root = format!("/sys/class/nvme/nvme{controller}");
    fs::read_dir(root)
        .ok()?
        .flatten()
        .filter(|d| d.file_name().to_string_lossy().starts_with("hwmon"))
        .map(|d| d.path().join("temp1_input"))
        .find(|p| temperature(p).is_some())
}

pub fn temperature(path: &Path) -> Option<f64> {
    Some(fs::read_to_string(path).ok()?.trim().parse::<i32>().ok()? as f64 / 1000.0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cpu_counts_deltas_and_skips_gaps() {
        let mut cpu = Cpu::default();
        let first = include_str!("../tests/fixtures/proc_stat_t0");
        assert_eq!(cpu.update(first), None);
        assert_eq!(cpu.update(first), None);
        assert_eq!(cpu.update("cpu bad"), None);
        assert_eq!(
            cpu.update(include_str!("../tests/fixtures/proc_stat_t1")),
            Some(30.0)
        );
        assert_eq!(cpu.update(first), None);
    }

    #[test]
    fn memory_uses_available() {
        assert_eq!(
            memory(include_str!("../tests/fixtures/proc_meminfo")),
            Some((16.0, 32.0))
        );
        assert_eq!(memory("MemTotal: 123 kB"), None);
    }

    #[test]
    fn filters_mounts_including_shadowed_filesystems() {
        let table = include_str!("../tests/fixtures/proc_mounts");
        assert!(local("/", table));
        for path in ["/missing", "/run", "/mnt/nfs_share", "/snap/core22/2045"] {
            assert!(!local(path, table));
        }
        assert!(!local("/", "dev / ext4 rw\nhost:/ / nfs4 rw"));
        assert!(local("/my data", "dev /my\\040data ext4 rw"));
    }

    #[test]
    fn rounds_like_df() {
        assert_eq!(
            usage(100, 20, 15, 1 << 29),
            Some(Disk {
                percent: 85,
                free: 8
            })
        );
        assert_eq!(usage(0, 0, 0, 1).unwrap().percent, 100);
        assert!(usage(10, 11, 0, 1).is_none());
    }
}
