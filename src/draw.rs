use crate::config::Config;
use crate::history::{Frame, History};
use crate::system::Disk;
use gtk::cairo::{Context, Error, FontSlant, FontWeight, LineJoin, Operator};
use std::f64::consts::FRAC_PI_2;

const TEXT: u32 = 0xeff4fa;
const MUTED: u32 = 0xa0afc3;
const DANGER: u32 = 0xff756b;
const AMBER: u32 = 0xffbc65;
const MINT: u32 = 0x61dfb3;
const VIOLET: u32 = 0xbd9bff;
const JOBS: [u32; 3] = [0x519bff, 0xefaf44, 0xef70a1];
const OTHER: u32 = 0x657085;
const PANEL: i32 = 68;
const LEGEND: i32 = 68;
/// The width the card is designed for; larger windows scale up from it.
const BASE_WIDTH: f64 = 420.0;
const MIN_SCALE: f64 = 0.7;

/// The scale, and the height left over for the charts in unscaled units.
fn fit(width: f64, height: f64, natural: f64) -> (f64, f64) {
    let scale = (width / BASE_WIDTH).min(height / natural).max(MIN_SCALE);
    (scale, (height / scale - natural).max(0.0))
}

pub struct View {
    pub config: Config,
    pub name: Option<String>,
    pub history: History,
    pub mounts: Vec<String>,
    pub disks: Vec<Option<Disk>>,
    pub ssd_temp: Option<f64>,
}

fn color(c: &Context, rgb: u32, alpha: f64) {
    let channel = |shift: u32| ((rgb >> shift) & 255) as f64 / 255.0;
    c.set_source_rgba(channel(16), channel(8), channel(0), alpha);
}

fn text(
    c: &Context,
    x: f64,
    y: f64,
    label: &str,
    rgb: u32,
    size: f64,
    right: bool,
) -> Result<f64, Error> {
    let weight = if size >= 13.0 {
        FontWeight::Bold
    } else {
        FontWeight::Normal
    };
    c.select_font_face("Cantarell", FontSlant::Normal, weight);
    c.set_font_size(size);
    color(c, rgb, 1.0);
    let width = c.text_extents(label)?.x_advance();
    c.move_to(if right { x - width } else { x }, y);
    c.show_text(label)?;
    c.new_path();
    Ok(width)
}

fn clipped(c: &Context, x: f64, y: f64, width: f64, label: &str, size: f64) -> Result<(), Error> {
    c.save()?;
    c.rectangle(x, y - size, width.max(0.0), size + 5.0);
    c.clip();
    text(c, x, y, label, TEXT, size, false)?;
    c.restore()
}

fn heat(temp: f64) -> u32 {
    if temp >= 90.0 {
        DANGER
    } else if temp >= 80.0 {
        AMBER
    } else {
        TEXT
    }
}

fn plot(
    c: &Context,
    history: &History,
    w: f64,
    h: f64,
    rgb: u32,
    stacked: bool,
    read: impl Fn(&Frame) -> Option<f64>,
) -> Result<(), Error> {
    let mut start = None;
    let mut last = 0.0;
    let bottom = 24.0 + h;
    // Each run starts by doubling back half a pixel; a miter join would spike there.
    c.set_line_join(LineJoin::Round);
    // Close each run at the baseline so a missing sample never becomes a zero.
    for point in history
        .points(w)
        .map(|(x, f)| read(f).map(|v| (x, bottom - v * h)))
        .chain(std::iter::once(None))
    {
        if let Some((x, y)) = point {
            if start.is_none() {
                start = Some(x);
                c.move_to(x, y);
                c.line_to(x - 0.5, y);
            }
            c.line_to(x, y);
            last = x;
        } else if let Some(first) = start.take() {
            color(c, rgb, 1.0);
            c.set_line_width(1.6);
            c.stroke_preserve()?;
            c.line_to(last, bottom);
            c.line_to(first, bottom);
            c.close_path();
            color(c, rgb, if stacked { 1.0 } else { 0.18 });
            c.fill()?;
        }
    }
    Ok(())
}

impl View {
    fn panel_height(&self, key: &str) -> i32 {
        if key == "gpu.vram" && self.name.is_some() {
            PANEL + LEGEND
        } else {
            PANEL
        }
    }

    /// Window size: what the user chose, or a height that fits the content.
    pub fn size(&self) -> (i32, i32) {
        let width = self.config.width;
        let height = self.config.height.unwrap_or_else(|| {
            let scale = (f64::from(width) / BASE_WIDTH).clamp(MIN_SCALE, 1.0);
            (f64::from(self.natural_height()) * scale).ceil() as i32
        });
        let (min_width, min_height) = self.min_size();
        (width.max(min_width), height.max(min_height))
    }

    pub fn min_size(&self) -> (i32, i32) {
        let height = f64::from(self.natural_height()) * MIN_SCALE;
        (260, height.ceil() as i32)
    }

    fn natural_height(&self) -> i32 {
        let charts: i32 = self
            .config
            .charts
            .iter()
            .map(|key| self.panel_height(key))
            .sum();
        let storage = if self.config.storage {
            10 + 23 * self.mounts.len().max(1) as i32
        } else {
            0
        };
        40 + charts + 26 + storage
    }

    pub fn paint(
        &self,
        c: &Context,
        (width, height): (i32, i32),
        alpha: f64,
        paused: bool,
    ) -> Result<(), Error> {
        let (width, height) = (f64::from(width), f64::from(height));
        let (scale, spare) = fit(width, height, self.natural_height().into());
        let (w, h) = (width / scale, height / scale);
        let stretch = spare / self.config.charts.len().max(1) as f64;
        c.scale(scale, scale);
        c.set_operator(Operator::Source);
        c.set_source_rgba(0.0, 0.0, 0.0, 0.0);
        c.paint()?;
        for (i, (x, y)) in [
            (w - 14.0, 14.0),
            (w - 14.0, h - 14.0),
            (14.0, h - 14.0),
            (14.0, 14.0),
        ]
        .into_iter()
        .enumerate()
        {
            c.arc(
                x,
                y,
                13.5,
                (i as f64 - 1.0) * FRAC_PI_2,
                i as f64 * FRAC_PI_2,
            );
        }
        c.close_path();
        color(c, 0x101722, alpha);
        c.fill()?;
        c.set_operator(Operator::Over);
        c.translate(14.0, 0.0);
        let w = w - 28.0;
        let empty = Frame::default();
        let f = self.history.frames.back().unwrap_or(&empty);
        let mut right = w;
        for (key, value) in [
            ("gpu.clock_sm", f.clock),
            ("gpu.power", f.power),
            ("gpu.temp", f.temp),
        ] {
            if let Some(v) = value {
                let hue = if key == "gpu.temp" { heat(v) } else { MUTED };
                right -= text(c, right, 24.0, &f.value(key), hue, 11.0, true)? + 9.0;
            }
        }
        color(c, if paused { AMBER } else { MINT }, 1.0);
        c.arc(4.0, 19.5, 3.5, 0.0, std::f64::consts::TAU);
        c.fill()?;
        let name = if paused {
            "Paused"
        } else {
            self.name.as_deref().unwrap_or("Gaugelet · No GPU")
        };
        clipped(c, 15.0, 24.0, right - 15.0, name, 14.0)?;
        c.translate(0.0, 40.0);
        for key in &self.config.charts {
            let height = f64::from(self.panel_height(key)) + stretch;
            self.panel(c, w, height, f, key)?;
            c.translate(0.0, height);
        }
        let seconds = self.config.seconds;
        text(c, 0.0, 11.0, &format!("−{seconds}s"), MUTED, 10.0, false)?;
        text(
            c,
            w / 2.0 - 10.0,
            11.0,
            &format!("−{}s", seconds / 2),
            MUTED,
            10.0,
            false,
        )?;
        text(c, w, 11.0, "now", MUTED, 10.0, true)?;
        if self.config.storage {
            c.translate(0.0, 24.0);
            self.storage(c, w)?;
        }
        Ok(())
    }

    fn panel(
        &self,
        c: &Context,
        w: f64,
        height: f64,
        frame: &Frame,
        key: &str,
    ) -> Result<(), Error> {
        let (title, hue) = match key {
            "gpu.util" => ("GPU", MINT),
            "gpu.vram" => ("VRAM", JOBS[0]),
            "cpu.util" => ("CPU", AMBER),
            "mem.used" => ("RAM", VIOLET),
            _ => (key, TEXT),
        };
        let value = text(c, w, 15.0, &frame.value(key), TEXT, 15.0, true)?;
        c.save()?;
        c.rectangle(0.0, 0.0, (w - value - 8.0).max(0.0), 20.0);
        c.clip();
        text(c, 0.0, 15.0, title, hue, 13.0, false)?;
        c.restore()?;
        let jobs = &self.history.jobs;
        let split = key == "gpu.vram" && jobs.0.iter().any(|j| j.pid != 0);
        let h = height - 32.0 - if split { f64::from(LEGEND) } else { 0.0 };
        color(c, TEXT, 0.10);
        c.set_line_width(1.0);
        for y in [24.5, 24.5 + h / 2.0, 24.5 + h] {
            c.move_to(0.0, y);
            c.line_to(w, y);
        }
        c.stroke()?;
        if !split {
            return plot(c, &self.history, w, h, hue, false, |f| f.fraction(key));
        }
        plot(c, &self.history, w, h, OTHER, true, |f| {
            f.split?;
            f.fraction(key)
        })?;
        for (i, job) in jobs.0.iter().enumerate().rev() {
            if job.pid != 0 {
                plot(c, &self.history, w, h, JOBS[i], true, |f| {
                    f.stack(jobs, i + 1)
                })?;
            }
        }
        let mut y = 41.0 + h;
        let mut other = frame.vram.map(|m| m.0);
        for (i, job) in jobs.0.iter().enumerate() {
            if job.pid == 0 {
                continue;
            }
            color(c, JOBS[i], 1.0);
            c.rectangle(0.0, y - 8.0, 7.0, 7.0);
            c.fill()?;
            let duplicate = jobs
                .0
                .iter()
                .any(|j| j.pid != job.pid && j.label == job.label);
            let name = if duplicate {
                format!("{} · {}", job.label, job.pid)
            } else {
                job.label.clone()
            };
            clipped(c, 13.0, y, w - 86.0, &name, 11.0)?;
            let size = match (frame.split.is_some(), job.live) {
                (false, _) => "—".into(),
                (_, None) => "ended".into(),
                (_, Some(v)) => {
                    other = other.map(|n| n - v);
                    format!("{v:.1} GiB")
                }
            };
            text(c, w, y, &size, MUTED, 11.0, true)?;
            y += 16.0;
        }
        color(c, OTHER, 1.0);
        c.rectangle(0.0, y - 8.0, 7.0, 7.0);
        c.fill()?;
        text(c, 13.0, y, "other", MUTED, 11.0, false)?;
        let size = frame
            .split
            .and(other)
            .map(|v| format!("{:.1} GiB", v.max(0.0)))
            .unwrap_or_else(|| "—".into());
        text(c, w, y, &size, MUTED, 11.0, true)?;
        Ok(())
    }

    fn storage(&self, c: &Context, w: f64) -> Result<(), Error> {
        if let Some(t) = self.ssd_temp {
            text(c, w, 15.0, &format!("{t:.0}°C"), MUTED, 11.0, true)?;
        }
        let single = self.mounts.len() < 2;
        let x = if single { 35.0 } else { (w * 0.23).min(95.0) };
        let bar = (w - x - 135.0).max(0.0);
        for i in 0..self.mounts.len().max(1) {
            let y = 15.0 + i as f64 * 23.0;
            let name = if single { "SSD" } else { &self.mounts[i] };
            clipped(c, 0.0, y, x - 5.0, name, 11.0)?;
            color(c, TEXT, 0.11);
            c.rectangle(x, y - 8.0, bar, 6.0);
            c.fill()?;
            let Some(Some(d)) = self.disks.get(i) else {
                text(c, w - 44.0, y, "—", MUTED, 11.0, true)?;
                continue;
            };
            let warn = d.percent >= 90;
            color(c, if warn { DANGER } else { VIOLET }, 1.0);
            c.rectangle(x, y - 8.0, bar * d.percent as f64 / 100.0, 6.0);
            c.fill()?;
            text(
                c,
                w - 44.0,
                y,
                &format!("{} GiB free", d.free),
                if warn { DANGER } else { TEXT },
                11.0,
                true,
            )?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn corner_scales_and_edge_stretches() {
        assert_eq!(fit(420.0, 440.0, 440.0), (1.0, 0.0));
        assert_eq!(fit(840.0, 880.0, 440.0), (2.0, 0.0));
        // One edge alone keeps the text size: wider, or taller charts.
        assert_eq!(fit(840.0, 440.0, 440.0), (1.0, 0.0));
        assert_eq!(fit(420.0, 540.0, 440.0), (1.0, 100.0));
        // Text never shrinks past the readable minimum.
        assert_eq!(fit(260.0, 308.0, 440.0).0, MIN_SCALE);
    }
}
