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
- add support for graphical apps (sway, foot, cage and Xwayland) and the surf web browser (with xprop and xdotool for its address bar)
- switch the console to the crisp Terminus font

Then type `photon` to start it. Other options: `photon --app Monitor`, `photon --no-splash`, `photon --list`.

**Update:** open the **Updater** app (Settings tab). It checks GitHub for new releases, shows what's new, and installs
an update with one key, then restarts PhotonOS. PhotonOS also checks a few times a day on its own and puts a **NEW**
badge on the Updater tile when there's an update (turn this off under Settings → Update checks). Running the one-liner
again works too. Your settings, notes and todos are always kept. After an update, a **What's new** screen lists the changes once (open it again any time by searching for "what").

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
- **Graphical apps too, without a desktop**: the **GUI** tab lists graphical apps like Thonny, Chromium or VLC.
  Opening one shows it on the Pi's monitor next to a live **stats panel** (CPU, temperature, RAM, zram, swap, GPU,
  network, busiest programs), using the light [sway](https://swaywm.org) compositor. Click **Close app** or press
  `Ctrl+Alt+Q` to come straight back to PhotonOS. Nothing graphical runs (or uses memory) the rest of the time.
  Prefer full-screen? Settings → GUI layout switches to [cage](https://github.com/cage-kiosk/cage). Open **GUI Setup**
  to add graphics support (one key, about 80 MB) and pick apps. GUI apps need a monitor plugged into the Pi, so they
  can't open over SSH or the Raspberry Pi Connect remote shell.
- **Risky actions ask first** (delete, kill, reboot, shut down), and a crashing app never takes the desktop down.

## 82 apps

Plus every terminal program you have installed (on the **Installed** tab) and every graphical app (on the **GUI** tab).

### System (17)

- **Monitor**: live CPU, memory, thermal and network dashboard
- **Processes**: sortable process list, kill and inspect
- **Pi Info**: hardware, clocks, voltages, throttling and firmware
- **GPIO**: live 40-pin header: read and toggle pins
- **Services**: systemd units: start, stop, restart, enable
- **Logs**: journalctl viewer with filters and follow mode
- **Disks**: mounted filesystems and folder size analyzer
- **Packages**: apt: search, install, remove, update and upgrade
- **Power**: lock, reboot, shut down or exit to shell
- **Cron**: schedule commands to run automatically
- **Users**: user accounts, groups and who is logged in
- **Cleaner**: free up SD card space: caches, logs, trash
- **Boot Time**: what makes your Pi slow to start up
- **Hardware**: USB, I2C, SPI, cameras, storage and CPU details
- **Audio**: volume, mute and a speaker test (ALSA)
- **Benchmark**: test CPU, memory and SD card speed
- **Bluetooth**: scan, pair and connect Bluetooth devices

### Network (10)

- **Network**: interfaces, addresses, routes, DNS and traffic
- **Wi-Fi**: scan, connect, disconnect and hotspot via nmcli
- **Net Tools**: ping, DNS lookup, port scan, LAN neighbours
- **Weather**: current conditions and 3-day forecast (wttr.in)
- **Speed Test**: measure ping, download and upload speed
- **Ports**: which programs are listening on network ports
- **Remote Access**: control this Pi from another computer via SSH
- **Browser**: A tiny text web browser
- **News**: read RSS news feeds
- **Wiki**: search and read Wikipedia

### Tools (25)

- **Files**: file manager with preview, copy, move, rename
- **Editor**: text editor with search, undo and line numbers
- **Terminal**: drop to a full bash shell (type exit to return)
- **Calculator**: scientific calculator with history and variables
- **Converter**: unit converter: length, mass, data, temp and more
- **Notes**: markdown notes, opened in the Editor
- **Todo**: tasks with priorities, persisted between sessions
- **Calendar**: month view with events and reminders
- **Clock**: big clock, world time, stopwatch, timer, pomodoro
- **Passwords**: strong password and passphrase generator
- **Music**: play MP3/WAV from ~/Music with a visualizer
- **Hex View**: browse any file as hex + ASCII, goto and search
- **Bases**: number base converter with a clickable bit grid
- **Encoder**: base64, URL, hex, ROT13 and hashes as you type
- **Regex**: test regular expressions with live highlighting
- **Journal**: A private diary: one page per day, searchable
- **Habits**: track daily habits, streaks and 4-week history
- **Budget**: log income and spending, monthly totals by category
- **Contacts**: address book with names, phones, emails and notes
- **Countdown**: days until birthdays, trips and other events
- **Flashcards**: make decks of cards and quiz yourself
- **Morse**: translate text to Morse code and back, live
- **Dice**: roll dice (2d6+3), flip coins, pick from a list
- **Char Table**: ASCII table plus box-drawing and block glyphs
- **Colors**: theme colours and the terminal's colour palette

### Fun (24)

- **Snake**: classic snake. Eat, grow, don't bite yourself
- **Blocks**: falling blocks puzzle with ghost piece and levels
- **Mines**: find the mines without blowing up
- **Pong**: paddle duel against the CPU. First to 7
- **Tic-Tac-Toe**: beat the unbeatable AI, or play a friend
- **Life**: conway's Game of Life in double resolution
- **Typing Test**: how fast can you type? 30 second WPM test
- **Matrix**: digital rain (also a screensaver)
- **Starfield**: warp through space (also a screensaver)
- **Pipes**: retro growing pipes screensaver
- **Fortune**: quotes, facts and nerdy wisdom
- **Sudoku**: number placement puzzle with three difficulties
- **Hangman**: guess the word letter by letter before you hang
- **Bricks**: brick breaker: bounce the ball, clear the wall
- **Four in a Row**: drop discs, connect four. Versus CPU or a friend
- **Memory**: flip cards and find all the matching pairs
- **Maze**: find your way out of a random maze
- **Dodge**: dodge the falling blocks. It only gets faster
- **Reaction**: how fast are your reflexes? Average of 5 tries
- **Scramble**: unscramble as many words as you can in 90 seconds
- **Guess**: guess the secret number with hot/cold clues
- **RPS**: rock, paper, scissors vs a CPU that learns you
- **Fire**: demoscene fire effect (also a screensaver)
- **Aquarium**: relaxing ASCII fish tank (screensaver style)

### GUI (2)

- **Web**: a real web browser with JavaScript (surf, WebKit engine) with a PhotonOS address bar, next to the stats panel
- **GUI Setup**: adds graphics support and installs light graphical apps (Thonny, Mousepad, mpv, Chromium...)

### Settings (4)

- **Settings**: themes, clock, screensaver, autostart and more
- **About**: photonOS and system summary
- **RAM & Swap**: RAM, zram and swap at a glance; turn on zram with one key, set swappiness and the swap file size
- **Updater**: check GitHub for a new PhotonOS release and install it

Under **Settings** you'll find 8 themes (Photon, Synthwave, Amber, Matrix, Glacier, Crimson, Forest, Mono) with a live
preview, plus settings for glyphs, the 12/24h clock, °C/°F, the screensaver (Starfield, Matrix, Pipes, Fire, Aquarium, Clock), the boot splash, update checks, autostart, the console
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
| Home: arrows / `hjkl`, `Tab`, `1`–`9` | Move between tiles, switch categories |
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
