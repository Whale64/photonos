# ◆ PhotonOS

```
█▀█ █ █ █▀█ ▀█▀ █▀█ █▄ █
█▀▀ █▀█ █ █  █  █ █ █ ▀█
▀   ▀ ▀ ▀▀▀  ▀  ▀▀▀ ▀  ▀
the light-speed shell for Raspberry Pi
```

PhotonOS is a fast, good-looking text-mode desktop that runs on top of **Raspberry Pi OS Lite (64-bit)**.
It's built for the Raspberry Pi 3. It's written in pure Python using only the standard library (`curses`), so there is
**nothing to install with pip**. It starts in under a second, and it uses about 0.1% CPU while idle.

It works on the Pi's own HDMI console (8 colors, console-safe glyphs) and over SSH (256 colors, rounded
Unicode boxes), and switches between the two automatically.

## Install

On your Pi (Raspberry Pi OS Lite, 64-bit), run this one line:

```bash
curl -fsSL https://raw.githubusercontent.com/Whale64/photonos/main/install.sh | bash
```

That's it. The installer downloads PhotonOS, adds a `photon` command, and asks if you'd like to:

- start PhotonOS automatically on the Pi's screen (tty1). This never happens over SSH.
- turn on console auto-login, so the Pi boots straight into PhotonOS
- install extras (`mpg123` for Music, `traceroute` for Net Tools, `gpm` for the mouse on the Pi's screen)
- switch the console to the crisp Terminus font

Then type `photon` to start it. Other options: `photon --app Monitor`, `photon --no-splash`, `photon --list`.

**Update:** open the **Updater** app (Settings tab). It checks GitHub for new releases, shows what's new, and installs
an update with one key, then restarts PhotonOS. PhotonOS also checks a few times a day on its own and puts a **NEW**
badge on the Updater tile when there's an update (turn this off under Settings → Update checks). Running the one-liner
again works too. Your settings, notes and todos are always kept.

**Uninstall:** `curl -fsSL https://raw.githubusercontent.com/Whale64/photonos/main/uninstall.sh | bash`

**Prefer git?** `git clone https://github.com/Whale64/photonos && cd photonos && ./install.sh`,
or run it without installing: `python3 -m photon` from the folder.

## Screenshots

| | |
|---|---|
| ![Home](screenshots/favorites.png) | ![Welcome tour](screenshots/welcome_theme.png) |
| ![Monitor](screenshots/monitor.png) | ![GPIO](screenshots/gpio.png) |
| ![Weather](screenshots/weather.png) | ![Settings in Synthwave](screenshots/synth.png) |

## Made to be easy

- **Welcome tour** on first start: choose your name, pick a theme with a live preview, learn the few keys you need,
  and decide whether PhotonOS should start at boot. Replay it any time from Settings.
- **Mouse works everywhere**: click to select, click again to open, scroll lists with the wheel. The key buttons
  in the bottom bar are clickable too. Right-click a Home tile to pin it. (On the Pi's own screen this needs `gpm`,
  which the installer can add.)
- **Favorites tab** opens first with the everyday apps. Press `*` (or right-click) on any app to pin or unpin it.
- **Help everywhere**: `F1` explains the keys of whatever you're looking at.
- **The bottom bar always shows the keys** for the current screen.
- **Plain-English settings**: each setting is explained as you select it. "Reset all settings" undoes any mess.
- **Pre-filled text boxes are selected**, so you can just type to replace them.
- **Your programs show up on Home**: the **Installed** tab lists terminal programs that are on your Pi (htop, vim,
  mc, ranger, cmus, nethack and about 40 more). Anything you install from the Packages app gets its own tile right
  away. Press `+` to add any command as a tile, or `-` to remove one.
- **Risky actions ask first** (delete, kill, reboot, shut down), and a crashing app never takes the desktop down.

## 38 apps

| System | Network | Tools | Fun |
|---|---|---|---|
| **Monitor**: CPU cores, RAM, temperature and network graphs | **Network**: interfaces, IPs, gateway, DNS, public IP, traffic | **Files**: file manager with preview, copy/cut/paste, rename, delete | **Snake** |
| **Processes**: sort, filter, kill | **Wi-Fi**: scan, connect, disconnect, **hotspot** (nmcli) | **Editor**: line numbers, find, goto, undo, auto-indent, sudo save | **Blocks**: falling blocks with ghost piece, hold, levels |
| **Pi Info**: clocks, voltages, GPU memory, **under-voltage and throttle check** | **Net Tools**: ping with latency graph, DNS, port scan, LAN neighbours, traceroute | **Terminal**: drop to bash, type `exit` to come back | **Mines**: 3 difficulties, best times |
| **GPIO**: live 40-pin header, toggle pins, pull-ups | **Weather**: current conditions plus a 3-day forecast (wttr.in) | **Calculator**: scientific, variables, history, hex/bin | **Pong** vs CPU |
| **Services**: start, stop, restart, enable systemd units | **Speed Test**: ping, download and upload | **Converter**: 9 kinds of units | **Tic-Tac-Toe**: an AI you can't beat |
| **Logs**: journalctl with follow, priority and kernel filters | | **Notes**: markdown notes | **Life**: Conway's Game of Life, double resolution |
| **Disks**: filesystems plus a folder-size analyzer | | **Todo**: priorities, progress bar | **Typing Test**: WPM and accuracy |
| **Packages**: apt search, install, remove, upgrade, plus suggested tools | | **Calendar**: events and upcoming list | **Matrix**, **Starfield**, **Pipes** screensavers |
| **Power**: lock, reboot, shut down, exit | | **Clock**: big clock, world time, stopwatch, timer, pomodoro | **Fortune** |
| | | **Passwords**: generator with entropy meter, passphrases | |
| | | **Music**: plays MP3/WAV, with a visualizer | |

Under **Settings** you'll find 8 themes (Photon, Synthwave, Amber, Matrix, Glacier, Crimson, Forest, Mono) with a live
preview, plus settings for glyphs, the 12/24h clock, °C/°F, the screensaver, the boot splash, autostart, the console
font, raspi-config and the timezone. **About** shows a neofetch-style system summary.

## Keys

| Key | Action |
|---|---|
| `Esc` | Back to Home. The app keeps running in the background |
| `Ctrl+P` / `F2` / `/` | Search everything: apps, themes and actions such as reboot |
| `Ctrl+T` / `F3` | Task switcher |
| `Ctrl+Q` / `F10` | Close the current app (on Home: exit PhotonOS) |
| `Ctrl+L` | Lock screen |
| `F1` | Help |
| Home: arrows / `hjkl`, `Tab`, `1`–`8` | Move between tiles, switch categories |
| Home: `*` | Pin / unpin the app in Favorites |
| Home: `+` / `-` | Add a program as a tile / remove one from the Installed tab |
| Home: start typing | Quick-launch search |
| Mouse | Click to select, click again to open, wheel to scroll |

Each app lists its own keys in the bottom bar.

## Why it doesn't lag on a Pi 3

- It reads `/proc` and `/sys` directly instead of starting a subprocess on every frame.
- It only redraws when something changes, and curses sends only the changed cells to the screen.
- Slow work (apt, Wi-Fi scans, weather, firmware queries, folder scans) runs in background threads, so the
  interface never freezes.
- The Esc delay is cut to 25 ms, so Esc responds instantly.
- Animations run only while you're looking at them.

## Files

- Config: `~/.config/photonos/config.json`
- Data (notes, todos, calendar, high scores): `~/.local/share/photonos/`
- If an app crashes, PhotonOS shows a notification instead of quitting, and writes the details to
  `~/.local/share/photonos/error.log`.

## Adding your own app

```python
# photon/apps/hello.py
from ..core import App

class Hello(App):
    name, cat, desc = "Hello", "Fun", "My first PhotonOS app"
    icon = (" \\o/ ", "  |  ")
    def draw(self, c):
        c.center(c.h // 2, "Hello from PhotonOS!", self.A("acc"))
    def key(self, k):
        return False
```

Then add `"hello"` to `PACKS` in `photon/apps/__init__.py` and put `APPS = [Hello]` at the bottom of your file.
