use serde_json::{json, Value};
use std::env;
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

pub fn path() -> PathBuf {
    if let Some(path) = env::args_os().nth(1) {
        return path.into();
    }
    let base = env::var_os("XDG_CONFIG_HOME")
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env::var_os("HOME").expect("HOME unset")).join(".config"));
    // Keep existing installations and custom launchers on the same settings.
    base.join("gpu-widget/config.json")
}

#[derive(Clone)]
pub struct Config {
    pub interval: u32,
    pub seconds: u32,
    pub index: u32,
    pub charts: Vec<String>,
    pub width: i32,
    /// Set once the user resizes; until then the height follows the content.
    pub height: Option<i32>,
    pub position: Option<(i32, i32)>,
    pub opacity: f64,
    pub storage: bool,
    pub mounts: Vec<String>,
    pub device: String,
}

impl Config {
    fn parse(raw: &Value) -> Self {
        let number = |v: &Value| u32::try_from(v.as_u64()?).ok();
        let coord = |v: &Value| i32::try_from(v.as_i64()?).ok();
        let strings = |v: &Value| {
            v.as_array()?
                .iter()
                .map(|s| s.as_str().filter(|s| !s.contains('\0')).map(String::from))
                .collect::<Option<Vec<_>>>()
        };
        let win = &raw["window"];
        let disk = &raw["storage"];
        Self {
            interval: number(&raw["poll_interval_ms"])
                .filter(|&n| n > 0)
                .unwrap_or(1000),
            seconds: number(&raw["history_seconds"])
                .filter(|&n| n > 0)
                .unwrap_or(120),
            index: number(&raw["gpu_index"]).unwrap_or(0),
            charts: strings(&raw["charts"]).unwrap_or_else(|| {
                ["gpu.util", "gpu.vram", "cpu.util", "mem.used"]
                    .map(String::from)
                    .into()
            }),
            width: coord(&win["width"])
                .filter(|w| (260..=8192).contains(w))
                .unwrap_or(420),
            // Older files hold a computed height, which must not count as a choice.
            height: coord(&win["height"])
                .filter(|h| win["resized"] == true && (1..=8192).contains(h)),
            position: coord(&win["x"]).zip(coord(&win["y"])),
            opacity: raw["opacity"]
                .as_f64()
                .filter(|&a| a > 0.0 && a <= 1.0)
                .unwrap_or(0.97),
            storage: raw["show_storage_block"].as_bool().unwrap_or(true),
            mounts: strings(&disk["mounts"]).unwrap_or_else(|| vec!["/".into()]),
            device: disk["device"]
                .as_str()
                .filter(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_alphanumeric()))
                .unwrap_or("nvme0n1")
                .into(),
        }
    }

    pub fn capacity(&self) -> usize {
        (u64::from(self.seconds) * 1000)
            .div_ceil(self.interval.into())
            .clamp(2, 86400) as usize
    }

    pub fn load(path: &Path) -> (Self, bool) {
        match fs::read(path) {
            Ok(data) => {
                if let Ok(raw @ Value::Object(_)) = serde_json::from_slice(&data) {
                    return (Self::parse(&raw), true);
                }
                eprintln!(
                    "Invalid JSON object at {}, leaving it untouched",
                    path.display()
                );
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => {
                return (Self::parse(&Value::Null), true)
            }
            Err(e) => eprintln!("Cannot read {}: {e}", path.display()),
        }
        (Self::parse(&Value::Null), false)
    }

    pub fn save(&self, path: &Path, height: i32) -> io::Result<()> {
        let data = json!({
            "poll_interval_ms": self.interval, "history_seconds": self.seconds,
            "gpu_index": self.index, "opacity": self.opacity, "charts": self.charts,
            "window": {"width": self.width, "height": height, "resized": self.height.is_some(),
                       "x": self.position.map(|p| p.0), "y": self.position.map(|p| p.1)},
            "show_storage_block": self.storage,
            "storage": {"mounts": self.mounts, "device": self.device}
        });
        let mut bytes = serde_json::to_vec_pretty(&data)?;
        bytes.push(b'\n');
        let target = match path.canonicalize() {
            Ok(p) => p,
            Err(e) if e.kind() == io::ErrorKind::NotFound && !path.is_symlink() => path.to_owned(),
            Err(e) => return Err(e),
        };
        if target.exists() {
            if !target.is_file() {
                return Err(io::Error::other("expected a regular config file"));
            }
            if fs::read(&target)? == bytes {
                return Ok(());
            }
        }
        let dir = target
            .parent()
            .ok_or_else(|| io::Error::other("missing config parent"))?;
        fs::create_dir_all(dir)?;
        let tmp = dir.join(format!(".gaugelet-{}.tmp", std::process::id()));
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&tmp)?;
        let result = file
            .write_all(&bytes)
            .and_then(|_| fs::rename(&tmp, target));
        if result.is_err() {
            let _ = fs::remove_file(tmp);
        }
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_fields_independently() {
        let c = Config::parse(&json!({
            "poll_interval_ms": true, "history_seconds": 61, "opacity": 0.5,
            "window": {"x": -10, "y": 2, "width": -1}, "storage": {"mounts": [7]}
        }));
        assert_eq!((c.interval, c.capacity(), c.width), (1000, 61, 420));
        assert_eq!(c.position, Some((-10, 2)));
        assert_eq!(c.opacity, 0.5);
        let old = json!({"window": {"width": 420, "height": 434}});
        assert_eq!(Config::parse(&old).height, None);
        assert_eq!(c.mounts, ["/"]);
        assert_eq!(
            Config::parse(&json!({"poll_interval_ms": 700})).capacity(),
            172
        );
        assert_eq!(
            Config::parse(&json!({"poll_interval_ms": 999999})).capacity(),
            2
        );
    }

    #[test]
    fn round_trip_and_preserve_broken_json() {
        let dir = env::temp_dir().join(format!("gaugelet-test-{}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let path = dir.join("config.json");
        let (mut c, writable) = Config::load(&path);
        assert!(writable);
        c.position = Some((31, 42));
        c.height = Some(500);
        c.save(&path, 500).unwrap();
        let loaded = Config::load(&path).0;
        assert_eq!((loaded.position, loaded.height), (c.position, Some(500)));
        fs::write(&path, "{").unwrap();
        assert!(!Config::load(&path).1);
        assert_eq!(fs::read(&path).unwrap(), b"{");
        fs::remove_file(path).unwrap();
        fs::remove_dir(dir).unwrap();
    }
}
