# Installation

How to install, start and close the widget. Its command is `gaugelet`. Run every
command in a terminal on the Linux machine.

You need Ubuntu 22.04 or newer with an X11 session, and an NVIDIA driver
for the GPU charts. To check the session type, run `echo $XDG_SESSION_TYPE`;
it should print `x11`.

## 1. Get the code

```bash
git clone https://github.com/GoshKolotyan/gpu-widget.git
cd gpu-widget
```

## 2. Install

Building the widget needs **one** of these:

- **Docker**, working without `sudo`.
- **Rust** from <https://rustup.rs> (Ubuntu 22.04's own package is too
  old), plus these packages:

  ```bash
  sudo apt install build-essential pkg-config libgtk-3-dev
  ```

Then run:

```bash
./install.sh
```

It uses Rust if it is ready, otherwise Docker. It installs the widget as
`~/.local/bin/gaugelet` and sets it to start every time you log in. If the
Python widget was set to start at login, this replaces it.

If the terminal later says `gaugelet: command not found`, log out and back
in. Ubuntu adds `~/.local/bin` to your `PATH` at login.

## 3. Run it

| Command | What it does |
|---|---|
| `gaugelet` | Runs in this terminal. Closing the terminal closes the widget. |
| `setsid gaugelet >/dev/null 2>&1 &` | Runs on its own. You can close the terminal. |
| `gaugelet ~/other.json` | Uses a different settings file. |

Drag the widget to move it, or drag an edge or corner to resize it.
Right-click it to pause.

## 4. Close it

Any of these works:

- Right-click the widget and choose **Quit**.
- Press Ctrl+C in the terminal it runs in.
- From any terminal:

  ```bash
  pkill -x gaugelet
  ```

## Starting at login

`install.sh` already turned this on. To turn it off:

```bash
rm ~/.config/autostart/gpu-widget.desktop
```

## Update

Close the widget, then run:

```bash
git pull
./install.sh
```

Start it again as in step 3.

## Uninstall

```bash
pkill -x gaugelet
rm ~/.local/bin/gaugelet ~/.config/autostart/gpu-widget.desktop
```

Your settings stay in `~/.config/gpu-widget/config.json`. Delete that file
too if you no longer want them.
