use std::fs;
use std::path::{Component, Path};

pub type Usage = (u32, f64);
pub type Split = [Usage; 3];

// Only these arguments are ever shown, the most telling first.
const HINTS: [&str; 11] = [
    "config",
    "cfg",
    "config-name",
    "config-file",
    "checkpoint",
    "ckpt",
    "exp",
    "experiment",
    "run-name",
    "name",
    "model",
];

fn basename(s: &str) -> &str {
    s.trim_end_matches('/').rsplit('/').next().unwrap_or("")
}

fn label(cmd: &str, cwd: &Path) -> String {
    let mut args = cmd.trim_end_matches('\0').split('\0');
    let mut program = basename(args.next().unwrap_or(""));
    if program.is_empty() {
        return String::new();
    }
    let mut directory = cwd.to_owned();
    if program.starts_with("python") {
        while let Some(arg) = args.next() {
            match arg {
                "-m" => {
                    program = args.next().unwrap_or("python");
                    break;
                }
                "-c" => return "python -c".into(),
                "-W" | "-X" => {
                    args.next();
                }
                flag if flag.starts_with('-') => continue,
                file => {
                    for part in Path::new(file).components() {
                        match part {
                            Component::ParentDir => {
                                directory.pop();
                            }
                            part => directory.push(part),
                        }
                    }
                    directory.pop();
                    program = basename(file);
                    break;
                }
            }
        }
    }
    while matches!(
        directory
            .file_name()
            .map(|s| s.to_string_lossy().to_lowercase())
            .as_deref(),
        Some("scripts" | "script" | "src" | "bin" | "tools" | "code" | "examples")
    ) {
        directory.pop();
    }
    let mut text = match directory.file_name() {
        Some(folder) => format!("{}/{program}", folder.to_string_lossy()),
        None => program.to_owned(),
    };
    // Never display arbitrary command lines or values of unrelated flags.
    let mut best: Option<(usize, &str)> = None;
    while let Some(arg) = args.next() {
        let (rank, hint) = if arg.starts_with('-') {
            let flag = arg.trim_start_matches('-');
            let (key, value) = match flag.split_once('=') {
                Some(pair) => pair,
                None => match args.clone().next().filter(|a| !a.starts_with('-')) {
                    Some(value) => {
                        args.next();
                        (flag, value)
                    }
                    None => continue,
                },
            };
            let key = key.replace('_', "-");
            let Some(rank) = HINTS.iter().position(|h| *h == key) else {
                continue;
            };
            (rank, basename(value))
        } else if [".yaml", ".yml", ".toml", ".json"]
            .iter()
            .any(|ext| arg.ends_with(ext))
        {
            (0, basename(arg))
        } else {
            continue;
        };
        if !hint.is_empty() && best.is_none_or(|(r, _)| rank < r) {
            best = Some((rank, hint));
        }
    }
    if let Some((_, hint)) = best {
        text.push_str(" · ");
        text.push_str(hint);
    }
    text
}

fn read_label(pid: u32) -> String {
    let dir = format!("/proc/{pid}");
    let cwd = fs::read_link(format!("{dir}/cwd")).unwrap_or_default();
    let raw = fs::read(format!("{dir}/cmdline")).unwrap_or_default();
    let text = label(&String::from_utf8_lossy(&raw), &cwd);
    if text.is_empty() {
        format!("PID {pid}")
    } else {
        text.chars().take(160).collect()
    }
}

#[derive(Default)]
pub struct Job {
    pub pid: u32,
    pub label: String,
    pub live: Option<f64>,
    age: usize,
}

#[derive(Default)]
pub struct Jobs(pub [Job; 3]);

impl Jobs {
    pub fn update(&mut self, usage: Option<&mut [Usage]>, capacity: usize) -> Option<Split> {
        for job in &mut self.0 {
            if job.pid == 0 {
                continue;
            }
            if let Some(ref list) = usage {
                job.live = list.iter().find(|p| p.0 == job.pid).map(|p| p.1);
            }
            if job.live.is_some() && usage.is_some() {
                job.age = 0;
            } else {
                job.age += 1;
                if job.age >= capacity {
                    *job = Job::default();
                }
            }
        }
        let list = usage?;
        list.sort_unstable_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
        for &(pid, size) in list.iter() {
            if size < 0.1 {
                break;
            }
            if pid == 0 || self.0.iter().any(|j| j.pid == pid) {
                continue;
            }
            let slot = self
                .0
                .iter_mut()
                .min_by(|a, b| {
                    a.live
                        .unwrap_or(0.0)
                        .total_cmp(&b.live.unwrap_or(0.0))
                        .then((a.pid != 0).cmp(&(b.pid != 0)))
                })
                .unwrap();
            if size <= 1.25 * slot.live.unwrap_or(0.0) {
                break;
            }
            *slot = Job {
                pid,
                label: read_label(pid),
                live: Some(size),
                age: 0,
            };
        }
        // Keep just three readings per tick. Evicted PIDs fold into "other".
        Some(self.0.each_ref().map(|j| (j.pid, j.live.unwrap_or(0.0))))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn labels_reveal_only_allowed_hints() {
        let cwd = Path::new("/home/user/proj");
        assert_eq!(
            label(
                "python3\0-W\0ignore\0scripts/train.py\0--config\0c/big.yaml",
                cwd
            ),
            "proj/train.py · big.yaml"
        );
        assert_eq!(
            label("python\0-m\0pkg.train\0--api-key\0secret.json", cwd),
            "proj/pkg.train"
        );
        assert_eq!(label("python\0-c\0private", cwd), "python -c");
        assert_eq!(
            label("python\0train.py\0--ckpt=r/e99.pt", cwd),
            "proj/train.py · e99.pt"
        );
        assert_eq!(
            label("python\0train.py\0run.yml", cwd),
            "proj/train.py · run.yml"
        );
    }

    #[test]
    fn labels_match_the_python_widget() {
        let cwd = Path::new("/home/user/proj/scripts");
        assert_eq!(label("python\0../train.py", cwd), "proj/train.py");
        assert_eq!(label("python\0./Tools/../train.py", cwd), "proj/train.py");
        assert_eq!(label("python\0/srv/run/SRC/a.py", cwd), "run/a.py");
        assert_eq!(
            label("python\0a.py\0--model\0x\0--config\0c/y.yaml", cwd),
            "proj/a.py · y.yaml"
        );
        assert_eq!(
            label("python\0a.py\0--name\0n\0run.yml", cwd),
            "proj/a.py · run.yml"
        );
        // A flag without a value must not swallow the next flag and expose its value.
        assert_eq!(
            label("python\0a.py\0--name\0--api-key\0secret.json", cwd),
            "proj/a.py"
        );
    }

    #[test]
    fn jobs_keep_color_and_expire() {
        let mut jobs = Jobs::default();
        jobs.update(Some(&mut [(11, 2.0)]), 2);
        let split = jobs.update(Some(&mut [(12, 6.0), (11, 2.0)]), 2).unwrap();
        assert_eq!(split[0], (11, 2.0));
        assert_eq!(split[1], (12, 6.0));
        assert!(jobs.update(None, 2).is_none());
        assert_eq!(jobs.0[0].live, Some(2.0));
        jobs.update(Some(&mut []), 2);
        assert_eq!(jobs.0[0].pid, 0);
    }

    #[test]
    fn replace_only_when_clearly_larger() {
        let mut jobs = Jobs::default();
        jobs.update(Some(&mut [(1, 2.0), (2, 2.0), (3, 2.0), (4, 1.9)]), 5);
        jobs.update(Some(&mut [(1, 2.0), (2, 2.0), (3, 2.0), (4, 2.2)]), 5);
        assert_eq!(jobs.0[2].pid, 3);
        jobs.update(Some(&mut [(1, 2.0), (2, 2.0), (3, 1.0), (4, 1.9)]), 5);
        assert_eq!(jobs.0[2].pid, 4);
        jobs.update(Some(&mut []), 5);
        assert_eq!(jobs.0[2].live, None);
        assert_eq!(jobs.0[2].pid, 4);
    }
}
