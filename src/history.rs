use crate::processes::{Jobs, Split, Usage};
use std::collections::VecDeque;

#[derive(Default)]
pub struct Frame {
    pub gpu: Option<f64>,
    pub vram: Option<(f64, f64)>,
    pub temp: Option<f64>,
    pub power: Option<f64>,
    pub limit: Option<f64>,
    pub clock: Option<f64>,
    pub cpu: Option<f64>,
    pub ram: Option<(f64, f64)>,
    pub split: Option<Split>,
}

impl Frame {
    pub fn fraction(&self, key: &str) -> Option<f64> {
        let (value, max) = match key {
            "gpu.util" => (self.gpu?, 100.0),
            "gpu.vram" => self.vram?,
            "gpu.temp" => (self.temp?, 100.0),
            "gpu.power" => (self.power?, self.limit?),
            "gpu.clock_sm" => (self.clock?, 3000.0),
            "cpu.util" => (self.cpu?, 100.0),
            "mem.used" => self.ram?,
            _ => return None,
        };
        (max > 0.0).then(|| (value / max).clamp(0.0, 1.0))
    }

    pub fn value(&self, key: &str) -> String {
        let percent = |v: f64| format!("{v:.0}%");
        let memory = |(v, total): (f64, f64)| format!("{v:.1} / {total:.0} GiB");
        match key {
            "gpu.util" => self.gpu.map(percent),
            "gpu.vram" => self.vram.map(memory),
            "cpu.util" => self.cpu.map(percent),
            "mem.used" => self.ram.map(memory),
            "gpu.temp" => self.temp.map(|v| format!("{v:.0}°C")),
            "gpu.power" => self.power.map(|v| format!("{v:.0} W")),
            "gpu.clock_sm" => self.clock.map(|v| {
                if v >= 1000.0 {
                    format!("{:.1} GHz", v / 1000.0)
                } else {
                    format!("{v:.0} MHz")
                }
            }),
            _ => None,
        }
        .unwrap_or_else(|| "—".into())
    }

    pub fn stack(&self, jobs: &Jobs, count: usize) -> Option<f64> {
        let (used, total) = self.vram?;
        let samples = self.split?;
        let sum: f64 = samples
            .iter()
            .zip(&jobs.0)
            .take(count)
            .filter(|((pid, _), job)| *pid == job.pid)
            .map(|((_, size), _)| *size)
            .sum();
        Some(sum.min(used) / total)
    }
}

pub struct History {
    pub frames: VecDeque<Frame>,
    pub jobs: Jobs,
    pub capacity: usize,
}

impl History {
    pub fn new(capacity: usize) -> Self {
        Self {
            frames: VecDeque::new(),
            jobs: Jobs::default(),
            capacity,
        }
    }

    pub fn push(&mut self, mut frame: Frame, usage: Option<&mut [Usage]>) {
        if self.frames.len() == self.capacity {
            self.frames.pop_front();
        }
        frame.split = self.jobs.update(usage, self.capacity);
        self.frames.push_back(frame);
    }

    pub fn points(&self, width: f64) -> impl DoubleEndedIterator<Item = (f64, &Frame)> {
        let step = width / (self.capacity - 1) as f64;
        self.frames
            .iter()
            .rev()
            .enumerate()
            .map(move |(i, f)| (width - i as f64 * step, f))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gaps_preserve_scale_and_partial_history_is_right_aligned() {
        let mut h = History::new(3);
        h.push(
            Frame {
                ram: Some((4.0, 8.0)),
                ..Frame::default()
            },
            None,
        );
        h.push(Frame::default(), None);
        assert_eq!(
            h.points(100.0)
                .map(|(x, f)| (x, f.fraction("mem.used")))
                .collect::<Vec<_>>(),
            [(100.0, None), (50.0, Some(0.5))]
        );
        for _ in 0..2 {
            h.push(Frame::default(), None);
        }
        assert_eq!(h.frames.len(), 3);
        assert_eq!(h.frames[0].ram, None);
    }

    #[test]
    fn reassigned_colors_never_relabel_an_old_job() {
        let mut h = History::new(3);
        let frame = || Frame {
            vram: Some((8.0, 10.0)),
            ..Frame::default()
        };
        h.push(frame(), Some(&mut [(1, 4.0), (2, 2.0), (3, 1.0)]));
        assert_eq!(h.frames[0].stack(&h.jobs, 3), Some(0.7));
        h.push(frame(), Some(&mut [(1, 4.0), (2, 2.0), (4, 2.0)]));
        assert_eq!(h.frames[0].stack(&h.jobs, 3), Some(0.6));
        assert_eq!(h.frames[1].stack(&h.jobs, 3), Some(0.8));
        h.push(frame(), None);
        assert_eq!(h.frames[2].stack(&h.jobs, 3), None);
    }
}
