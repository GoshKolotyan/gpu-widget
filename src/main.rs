mod config;
mod draw;
mod gpu;
mod history;
mod processes;
mod system;

use config::Config;
use draw::View;
use gpu::Nvidia;
use gtk::gdk;
use gtk::glib::{self, ControlFlow, Propagation};
use gtk::prelude::*;
use history::{Frame, History};
use std::cell::{Cell, RefCell};
use std::fs;
use std::rc::Rc;
use std::sync::mpsc;
use std::time::Duration;

/// The window edge under the pointer, if it is close enough to grab.
fn edge((x, y): (f64, f64), (w, h): (i32, i32)) -> Option<gdk::WindowEdge> {
    use gdk::WindowEdge::*;
    const EDGE: f64 = 7.0;
    const CORNER: f64 = 18.0;
    let side = |v: f64, size: i32, reach: f64| {
        if v < reach {
            -1
        } else if v >= f64::from(size) - reach {
            1
        } else {
            0
        }
    };
    let corner = (side(x, w, CORNER), side(y, h, CORNER));
    match corner {
        (-1, -1) => return Some(NorthWest),
        (1, -1) => return Some(NorthEast),
        (-1, 1) => return Some(SouthWest),
        (1, 1) => return Some(SouthEast),
        _ => {}
    }
    match (side(x, w, EDGE), side(y, h, EDGE)) {
        (-1, _) => Some(West),
        (1, _) => Some(East),
        (_, -1) => Some(North),
        (_, 1) => Some(South),
        _ => None,
    }
}

fn cursor_name(edge: gdk::WindowEdge) -> &'static str {
    use gdk::WindowEdge::*;
    match edge {
        NorthWest => "nw-resize",
        North => "n-resize",
        NorthEast => "ne-resize",
        West => "w-resize",
        East => "e-resize",
        SouthWest => "sw-resize",
        South => "s-resize",
        _ => "se-resize",
    }
}

fn place(window: &gtk::Window, cfg: &Config, (width, height): (i32, i32)) {
    let Some(display) = gdk::Display::default() else {
        return;
    };
    let saved = cfg.position.and_then(|(x, y)| {
        (0..display.n_monitors())
            .filter_map(|i| display.monitor(i))
            .find(|m| {
                let r = m.geometry();
                (r.x()..r.x() + r.width()).contains(&x) && (r.y()..r.y() + r.height()).contains(&y)
            })
    });
    let Some(monitor) = saved
        .or_else(|| display.primary_monitor())
        .or_else(|| display.monitor(0))
    else {
        return;
    };
    let r = monitor.workarea();
    // The size may have been saved on a larger monitor.
    let (width, height) = (width.min(r.width()), height.min(r.height()));
    window.set_default_size(width, height);
    let right = r.x() + (r.width() - width).max(0);
    let bottom = r.y() + (r.height() - height).max(0);
    let (x, y) = cfg.position.unwrap_or((right - 24, r.y() + 24));
    window.move_(x.clamp(r.x(), right), y.clamp(r.y(), bottom));
}

fn track_geometry(
    window: &gtk::Window,
    view: Rc<RefCell<View>>,
    path: std::path::PathBuf,
) -> impl Fn() {
    let pending = Rc::new(Cell::new(false));
    let dirty = pending.clone();
    let moved = view.clone();
    let save = Rc::new(move || {
        let v = view.borrow();
        if let Err(e) = v.config.save(&path, v.size().1) {
            eprintln!("Cannot save {}: {e}", path.display());
        }
        dirty.set(false);
    });
    save();
    let flush = save.clone();
    let timer = Rc::new(Cell::new(None::<glib::SourceId>));
    let changed = pending.clone();
    window.connect_configure_event(move |w, _| {
        let mut v = moved.borrow_mut();
        v.config.position = Some(w.position());
        let size = w.size();
        if size != v.size() {
            v.config.width = size.0;
            v.config.height = Some(size.1);
        }
        drop(v);
        changed.set(true);
        if let Some(old) = timer.take() {
            old.remove();
        }
        let timer_ref = timer.clone();
        let save = save.clone();
        timer.set(Some(glib::timeout_add_local_once(
            Duration::from_millis(500),
            move || {
                timer_ref.take();
                save();
            },
        )));
        false
    });
    move || {
        if pending.get() {
            flush();
        }
    }
}

fn controls(window: &gtk::Window, paused: Rc<Cell<bool>>) {
    window.add_events(gdk::EventMask::BUTTON_PRESS_MASK | gdk::EventMask::POINTER_MOTION_MASK);
    let shown = Cell::new(None);
    window.connect_motion_notify_event(move |w, event| {
        let edge = edge(event.position(), w.size());
        if shown.replace(edge) != edge {
            if let Some(surface) = w.window() {
                let cursor =
                    edge.and_then(|e| gdk::Cursor::from_name(&surface.display(), cursor_name(e)));
                surface.set_cursor(cursor.as_ref());
            }
        }
        Propagation::Proceed
    });
    let menu = gtk::Menu::new();
    let toggle = gtk::MenuItem::with_label("Pause");
    let quit = gtk::MenuItem::with_label("Quit");
    let weak = window.downgrade();
    toggle.connect_activate(move |item| {
        paused.set(!paused.get());
        item.set_label(if paused.get() { "Resume" } else { "Pause" });
        if let Some(w) = weak.upgrade() {
            w.queue_draw();
        }
    });
    quit.connect_activate(|_| gtk::main_quit());
    menu.append(&toggle);
    menu.append(&quit);
    menu.show_all();
    window.connect_button_press_event(move |w, event| {
        match event.button() {
            1 => {
                let (x, y) = event.root();
                let (x, y) = (x as i32, y as i32);
                match edge(event.position(), w.size()) {
                    Some(edge) => w.begin_resize_drag(edge, 1, x, y, event.time()),
                    None => w.begin_move_drag(1, x, y, event.time()),
                }
            }
            3 => menu.popup_at_pointer(Some(event)),
            _ => return Propagation::Proceed,
        }
        Propagation::Stop
    });
    window.connect_destroy(|_| gtk::main_quit());
}

fn sample(
    window: &gtk::Window,
    view: Rc<RefCell<View>>,
    gpu: Option<Nvidia>,
    paused: Rc<Cell<bool>>,
) {
    let cfg = view.borrow().config.clone();
    let mounts = view.borrow().mounts.clone();
    let interval = Duration::from_millis(cfg.interval.into());
    let (request, requests) = mpsc::sync_channel(1);
    #[allow(deprecated)]
    let (results, receiver) = glib::MainContext::channel(glib::Priority::DEFAULT);
    std::thread::spawn(move || {
        let mut cpu = system::Cpu::default();
        let enabled = |name: &str| cfg.charts.iter().any(|s| s == name);
        let sensor = if cfg.storage {
            system::sensor(&cfg.device)
        } else {
            None
        };
        while requests.recv().is_ok() {
            let g = gpu
                .as_ref()
                .map(|g| g.read(enabled("gpu.vram")))
                .unwrap_or_default();
            let frame = Frame {
                gpu: g.util,
                vram: g.memory,
                temp: g.temperature,
                power: g.power,
                limit: g.limit,
                clock: g.clock,
                split: None,
                cpu: if enabled("cpu.util") {
                    cpu.read()
                } else {
                    None
                },
                ram: if enabled("mem.used") {
                    fs::read_to_string("/proc/meminfo")
                        .ok()
                        .and_then(|s| system::memory(&s))
                } else {
                    None
                },
            };
            let temp = sensor.as_deref().and_then(system::temperature);
            let disks = mounts.iter().map(|m| system::disk(m)).collect::<Vec<_>>();
            if results.send((frame, g.jobs, disks, temp)).is_err() {
                break;
            }
        }
    });
    let window = window.clone();
    let frozen = paused.clone();
    receiver.attach(None, move |(frame, mut jobs, disks, temp)| {
        if !frozen.get() {
            let mut v = view.borrow_mut();
            v.history.push(frame, jobs.as_deref_mut());
            v.disks = disks;
            v.ssd_temp = temp;
            window.queue_draw();
        }
        ControlFlow::Continue
    });
    let tick = move || {
        if !paused.get() {
            // A slow read must never build an unbounded queue.
            if let Err(mpsc::TrySendError::Disconnected(_)) = request.try_send(()) {
                eprintln!("Gaugelet sampler stopped");
                return ControlFlow::Break;
            }
        }
        ControlFlow::Continue
    };
    let _ = tick();
    glib::timeout_add_local(interval, tick);
}

fn main() {
    if let Err(e) = gtk::init() {
        eprintln!("Gaugelet needs an X11 display: {e}");
        std::process::exit(1);
    }
    let path = config::path();
    let (cfg, writable) = Config::load(&path);
    let gpu = Nvidia::open(cfg.index);
    let mounts = if cfg.storage {
        let table = fs::read_to_string("/proc/mounts").unwrap_or_default();
        cfg.mounts
            .iter()
            .filter(|m| system::local(m, &table))
            .cloned()
            .collect()
    } else {
        Vec::new()
    };
    let view = View {
        name: gpu.as_ref().map(|g| g.name.clone()),
        history: History::new(cfg.capacity()),
        mounts,
        disks: Vec::new(),
        ssd_temp: None,
        config: cfg,
    };
    let window = gtk::Window::new(gtk::WindowType::Toplevel);
    window.set_title("Gaugelet");
    window.set_decorated(false);
    window.set_keep_above(true);
    window.set_skip_taskbar_hint(true);
    window.set_skip_pager_hint(true);
    window.set_type_hint(gdk::WindowTypeHint::Utility);
    window.stick();
    // Resizable, but never maximized or tiled by dragging it to a screen edge.
    window.connect_realize(|w| {
        if let Some(surface) = w.window() {
            surface.set_functions(
                gdk::WMFunction::MOVE | gdk::WMFunction::RESIZE | gdk::WMFunction::CLOSE,
            );
        }
    });
    window.set_app_paintable(true);
    let (min_width, min_height) = view.min_size();
    window.set_size_request(min_width, min_height);
    let mut alpha = 1.0;
    if let Some(visual) = gdk::Screen::default()
        .filter(|s| s.is_composited())
        .and_then(|s| s.rgba_visual())
    {
        window.set_visual(Some(&visual));
        alpha = view.config.opacity;
    }
    place(&window, &view.config, view.size());
    let view = Rc::new(RefCell::new(view));
    let paused = Rc::new(Cell::new(false));
    controls(&window, paused.clone());
    let flush = writable.then(|| track_geometry(&window, view.clone(), path));
    sample(&window, view.clone(), gpu, paused.clone());
    window.connect_draw(move |w, c| {
        let size = (w.allocated_width(), w.allocated_height());
        if let Err(e) = view.borrow().paint(c, size, alpha, paused.get()) {
            eprintln!("Cannot draw Gaugelet: {e}");
        }
        Propagation::Stop
    });
    window.show_all();
    gtk::main();
    if let Some(save) = flush {
        save();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use gdk::WindowEdge::*;

    #[test]
    fn edges_resize_and_the_middle_moves() {
        let at = |x, y| edge((x, y), (420, 440));
        assert_eq!(at(200.0, 200.0), None);
        assert_eq!(at(10.0, 200.0), None);
        assert_eq!(at(2.0, 200.0), Some(West));
        assert_eq!(at(418.0, 200.0), Some(East));
        assert_eq!(at(200.0, 2.0), Some(North));
        assert_eq!(at(200.0, 438.0), Some(South));
        assert_eq!(at(10.0, 10.0), Some(NorthWest));
        assert_eq!(at(410.0, 430.0), Some(SouthEast));
    }
}
