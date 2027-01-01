use crate::processes::Usage;
use nvml_wrapper::enum_wrappers::device::{Clock, TemperatureSensor};
use nvml_wrapper::enums::device::UsedGpuMemory;
use nvml_wrapper::Nvml;
use std::process::Command;

const GIB: f64 = 1073741824.0;

#[derive(Default)]
pub struct Gpu {
    pub util: Option<f64>,
    pub memory: Option<(f64, f64)>,
    pub temperature: Option<f64>,
    pub power: Option<f64>,
    pub limit: Option<f64>,
    pub clock: Option<f64>,
    pub jobs: Option<Vec<Usage>>,
}

pub struct Nvidia {
    nvml: Option<Nvml>,
    index: u32,
    pub name: String,
}

fn smi(index: u32, query: &str) -> Option<String> {
    let result = Command::new("nvidia-smi")
        .arg(format!("--id={index}"))
        .args([query, "--format=csv,noheader,nounits"])
        .output()
        .ok()?;
    if !result.status.success() {
        return None;
    }
    String::from_utf8(result.stdout).ok()
}

fn parse_smi(row: &str) -> Gpu {
    let mut fields = row
        .split(',')
        .map(|s| s.trim().parse::<f64>().ok().filter(|v| v.is_finite()));
    let mut field = || fields.next().flatten();
    Gpu {
        util: field(),
        memory: field()
            .zip(field())
            .filter(|&(_, total)| total > 0.0)
            .map(|(used, total)| (used / 1024.0, total / 1024.0)),
        temperature: field(),
        power: field(),
        limit: field(),
        clock: field(),
        jobs: None,
    }
}

fn parse_jobs(rows: &str) -> Vec<Usage> {
    rows.lines()
        .filter_map(|row| {
            let (pid, mib) = row.split_once(',')?;
            Some((
                pid.trim().parse().ok()?,
                mib.trim().parse::<u64>().ok()? as f64 / 1024.0,
            ))
        })
        .collect()
}

impl Nvidia {
    pub fn open(index: u32) -> Option<Self> {
        let nvml = Nvml::init()
            .ok()
            .filter(|n| n.device_by_index(index).is_ok());
        let name = if let Some(n) = &nvml {
            n.device_by_index(index)
                .ok()?
                .name()
                .unwrap_or_else(|_| "NVIDIA GPU".into())
        } else {
            smi(index, "--query-gpu=name")?
        };
        let name = name
            .trim()
            .trim_start_matches("NVIDIA ")
            .trim_start_matches("GeForce ")
            .replace('\0', "");
        Some(Self { nvml, index, name })
    }

    pub fn read(&self, split: bool) -> Gpu {
        if let Some(nvml) = &self.nvml {
            let Ok(device) = nvml.device_by_index(self.index) else {
                return Gpu::default();
            };
            let mut gpu = Gpu {
                util: device.utilization_rates().ok().map(|v| v.gpu as f64),
                memory: device
                    .memory_info()
                    .ok()
                    .filter(|m| m.total > 0)
                    .map(|m| (m.used as f64 / GIB, m.total as f64 / GIB)),
                temperature: device
                    .temperature(TemperatureSensor::Gpu)
                    .ok()
                    .map(f64::from),
                power: device.power_usage().ok().map(|v| v as f64 / 1000.0),
                limit: device
                    .power_management_limit()
                    .ok()
                    .map(|v| v as f64 / 1000.0),
                clock: device.clock_info(Clock::SM).ok().map(f64::from),
                jobs: None,
            };
            if split && gpu.memory.is_some() {
                gpu.jobs = device.running_compute_processes().ok().map(|jobs| {
                    jobs.into_iter()
                        .filter_map(|job| match job.used_gpu_memory {
                            UsedGpuMemory::Used(bytes) => Some((job.pid, bytes as f64 / GIB)),
                            _ => None,
                        })
                        .collect()
                });
            }
            gpu
        } else {
            let Some(row) = smi(self.index, "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,clocks.sm") else {
                return Gpu::default();
            };
            let mut gpu = parse_smi(row.trim());
            if split && gpu.memory.is_some() {
                gpu.jobs =
                    smi(self.index, "--query-compute-apps=pid,used_memory").map(|s| parse_jobs(&s));
            }
            gpu
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn smi_converts_mib_and_isolates_bad_fields() {
        let g = parse_smi("36, 8192, 12288, 48, [N/A], 170, 1905");
        assert_eq!(g.util, Some(36.0));
        assert_eq!(g.memory, Some((8.0, 12.0)));
        assert_eq!(g.power, None);
        assert_eq!(g.clock, Some(1905.0));
        assert_eq!(parse_jobs("7, 2048\n8, [N/A]\n"), [(7, 2.0)]);
    }
}
