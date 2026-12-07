"""Release notes, shown once after PhotonOS is updated (and any time from the search palette).

Add a new entry at the TOP of RELEASES and bump core.VERSION whenever you ship something.
"""
import curses
import re
import textwrap

from . import core
from .core import GL, ListView, is_enter, KEY_ESC

RELEASES = [
    ("1.6.0", "AI Chat", [
        "New app: AI Chat. Talk to a small AI model that runs on the Pi itself through Ollama - "
        "nothing you type leaves the Pi.",
        "Two models to pick from (Ctrl+O): Qwen 2.5 0.5B for general chat, and Qwen 2.5 Coder 0.5B "
        "for programming help. Each is about 400 MB, small enough for a Pi 3.",
        "AI Chat installs Ollama and downloads the model for you (with a progress bar), shows answers "
        "as they're written, and remembers your chat. Ctrl+X stops an answer, Ctrl+N starts a new chat.",
    ]),
    ("1.5.2", "Coming back from GUI apps, and a pointer that stays", [
        "If a GUI app or its window manager crashes, PhotonOS now takes the screen and keyboard back "
        "itself, so you don't come back to a scrambled screen or dead keys.",
        "When a GUI app crashes, PhotonOS now says so and why. If the Pi ran out of memory, it tells "
        "you that.",
        "Mouse pointer: PhotonOS now draws it itself with gpm too, so it no longer vanishes whenever "
        "the screen refreshes.",
    ]),
    ("1.5.1", "Web: the dark block is gone", [
        "Web and other GUI apps: a dark block often covered the top-left of the page. It was left behind "
        "by the stats panel and address bar, which opened big and were then shrunk; the Pi 3 never "
        "redrew the area they uncovered. They now open at their final size.",
        "The screen is drawn by the graphics chip again (1.5.0 had moved it to the CPU), so windows "
        "stay smooth. Web pages are still painted on the CPU, which is more reliable on the Pi 3.",
    ]),
    ("1.5.0", "Mouse that works, sharper Web, and a big bug hunt", [
        "Mouse on the Pi's own screen: gpm refuses to talk to programs when your user doesn't own the "
        "console, then quietly keeps highlighting text. PhotonOS now notices and reads the mouse itself "
        "(with its own pointer), so clicks always land and nothing gets highlighted. "
        "photon --mouse-test shows which way it's using.",
        "Web: the browser engine and the screen are now drawn without the Pi 3's graphics chip, which "
        "was leaving blank blocks on pages and crashing.",
        "Calculator: huge numbers (like factorial(10^7)) no longer freeze PhotonOS.",
        "Regex tester: a pattern that would run forever is stopped after half a second.",
        "Files: pasting or renaming never overwrites an existing file, and copying a folder into itself is refused.",
        "Editor keeps tabs when saving, and the cursor no longer jumps past the line start.",
        "Wi-Fi: network names with \\ or : work, failures are reported, and the screen no longer freezes "
        "while disconnecting or starting a hotspot.",
        "Net Tools: a running ping no longer leaks into other tools; port scans work with IPv6 and "
        "report unknown hosts. Browser always shows the page you clicked last.",
        "GPIO can switch output pins back to low. Services can enable services that are switched off. "
        "Cron jobs with % in them work. Disks shows drives with spaces in their names.",
        "Updates: test versions (like 2.0.0-rc1) are never offered as newer than the real release.",
        "Settings can't be wiped by two saves at once, a bad setting no longer crashes PhotonOS, and "
        "--no-splash no longer turns the splash off for good.",
        "Plus: AM/PM in every language, Ctrl+arrow keys no longer act like Esc, Pong scoring, Budget "
        "amounts, Bases hex input, and the timer and countdown inputs.",
    ]),
    ("1.4.2", "Mouse and Web, take two", [
        "Mouse on the Pi's own screen: the console's mouse library was quietly keeping the clicks and "
        "letting gpm highlight text. PhotonOS now switches that off and reads the mouse itself. "
        "Programs you open from PhotonOS keep their normal mouse.",
        "New: photon --mouse-test shows exactly what the mouse is doing, if it ever acts up.",
        "Web and other GUI apps: windows no longer show blank or misplaced areas. The layer that runs "
        "X11 apps (Xwayland) now passes pictures through plain memory, which works properly on the Pi 3.",
    ]),
    ("1.4.1", "Smoother return from GUI apps, Web fix", [
        "After closing a GUI app, PhotonOS waits for the Pi to hand the screen back before restoring "
        "it: theme colours return straight away, the square cursor stays hidden, and the mouse works.",
        "Web: pages no longer show blank or misplaced areas on the Pi 3 (WebKit's GPU drawing is "
        "turned off; it doesn't work well with the Pi's graphics driver).",
    ]),
    ("1.4.0", "A cleaner, calmer look", [
        "Cleaner key bar at the bottom of every screen: keys in your theme's accent colour instead of "
        "bright blocks.",
        "Meters fill smoothly (in eighths of a character) over a thin track, in terminals that support it.",
        "Search highlights the letters you typed, shows what the selected app does, and lists its keys.",
        "Monitor's graphs have a scale with faint gridlines, so a quiet Pi no longer looks like an empty panel.",
        "The Home sidebar fills its space: a taller CPU graph and a Running panel that explains itself.",
        "Pop-ups cast a proper dark shadow.",
        "Mouse on the Pi's own screen: clicks always register now, even if the mouse moves a little, "
        "and clicking no longer highlights text in white. (Hold Shift and drag to select text.)",
        "Theme colours come back properly after closing a GUI app.",
    ]),
    ("1.3.5", "Real theme colours on the Pi's screen", [
        "Themes now look the same on the Pi's own screen as over Raspberry Pi Connect or SSH. "
        "PhotonOS loads each theme's exact colours into the console, so Glacier gets its navy bars, "
        "ice-blue highlights and charcoal background instead of plain cyan and bright blue.",
        "Highlighted items (the selected tile, tab and setting) are easy to read again.",
        "Programs you open from PhotonOS, and the console after you exit, keep their normal colours.",
    ]),
    ("1.3.4", "Console fonts done right", [
        "No more # on the Pi's screen at any font size: Console font now uses a character set that "
        "has the half blocks and shades PhotonOS draws, and PhotonOS swaps any symbol your font "
        "lacks for a look-alike.",
        "Your font choice now survives a reboot (it's saved where the Pi's boot reads it), and "
        "PhotonOS loads it at start-up too, just in case.",
        "Two more sizes: Terminus 11x22 and 14x28.",
        "Already picked a font? Choose it again in Settings > Console font once to switch it over.",
    ]),
    ("1.3.3", "Pi screen fixes", [
        "System messages printed on the Pi's screen (like \"Undervoltage detected\" or boot messages) "
        "no longer wreck the display: PhotonOS repaints itself within a few seconds.",
        "The installer also keeps kernel messages off the screen (they still go to the system log). "
        "Run the one-line install again to get this.",
        "Settings > Console font now offers Terminus in four sizes (8x16 up to 16x32 for TVs) and "
        "applies it right away, no questions about character sets.",
        "Symbols like the logo's blocks no longer turn into # on the Pi's screen: the font is set up "
        "with the full Uni2 character set.",
        "PhotonOS redraws itself properly after the font or screen size changes, instead of leaving a blank screen.",
        "Installing apps no longer fails with \"404 Not Found\" when the Pi's package lists are out of date: "
        "PhotonOS refreshes them and tries again by itself (GUI Setup, Web, Packages, Remote Access).",
        "Tip: using Raspberry Pi Connect or SSH? Try the Glacier theme (Settings > Theme). It looks great "
        "in a browser or a modern terminal, where all 256 colours are available.",
    ]),
    ("1.3.2", "Address bar for Web", [
        "Web now has an address bar across the top: back, forward and reload buttons, the current "
        "address (with a tick for secure https sites) and the page title.",
        "Click the address or press Ctrl+G, type an address or search words, and press Enter. Esc goes back to the page.",
        "Open Web once after updating: it installs two small helpers (xprop and xdotool) the bar needs.",
    ]),
    ("1.3.1", "A real web browser", [
        "New Web tile on the GUI tab: a full web browser (surf, using the WebKit engine) with "
        "JavaScript, so modern websites work. It opens next to the stats panel.",
        "Type an address or just search words (DuckDuckGo). Recent sites are remembered.",
        "The stats panel lists the browser's keys: Ctrl+G new address, Ctrl+H back, Ctrl+L forward...",
        "surf is now installed with graphics support. Already set up? Open Web once and it offers to install it.",
    ]),
    ("1.3.0", "Stats panel next to GUI apps", [
        "GUI apps now open next to a live stats panel on the left (about 17% of the screen): CPU with "
        "a history graph and each core, temperature, RAM, zram and swap, GPU clock and memory, "
        "power warnings, network, SD card and the busiest programs.",
        "Click Close app in the panel, or press Ctrl+Alt+Q, to go back to PhotonOS.",
        "Prefer the old full-screen look? Settings > GUI layout.",
        "Your keyboard layout is used inside GUI apps too.",
        "Already set up graphics? Open GUI Setup and press g once to add the panel (sway + foot).",
    ]),
    ("1.2.2", "GUI apps never open remotely", [
        "GUI apps are blocked over SSH (even with X forwarding) and in the Raspberry Pi Connect "
        "remote shell, with a clear message saying why.",
        "The GUI tab shows a warning when you're connected remotely, and GUI Setup says how you're connected.",
        "Settings-only entries (like \"Text Editor Settings\") no longer clutter the GUI tab.",
    ]),
    ("1.2.1", "Safer updates", [
        "Updates are now built next to your current version and only switched in once they pass a "
        "self-test. A failed download or a full SD card can't break PhotonOS any more.",
        "Old files from previous versions are always cleaned up.",
        "The photon command always starts the installed copy, even from a folder that has its own "
        "photon directory (like a git clone).",
    ]),
    ("1.2.0", "GUI apps, RAM & Swap, What's new", [
        "GUI apps: the new GUI tab lists graphical apps (Thonny, Chromium, VLC...). "
        "They open full-screen on the Pi's monitor and closing one brings you back here.",
        "GUI Setup adds graphics support with one key and suggests light apps for the Pi 3.",
        "RAM & Swap (Settings > RAM & swap): see RAM, zram and swap use, turn on zram with one key, "
        "set swappiness and the swap file size.",
        "This What's new screen, shown once after each update. Open it again any time: press / and type \"what\".",
        "Fire and Aquarium can be your screensaver (Settings > Screensaver).",
        "News opens stories in the Browser window you already have open.",
    ]),
    ("1.1.0", "41 new apps, Installed programs, Updater", [
        "41 new apps, for 79 in total:",
        "Tools: Hex View, Bases, Encoder, Regex, Journal, Habits, Budget, Contacts, Countdown, "
        "Flashcards, Morse, Dice, Char Table, Colors.",
        "Games: Sudoku, Hangman, Bricks, Four in a Row, Memory, Maze, Dodge, Reaction, Scramble, "
        "Guess, RPS, Fire, Aquarium.",
        "System: Cron, Users, Cleaner, Boot Time, Hardware, Audio, Benchmark, Bluetooth.",
        "Network: Ports, Remote Access, Browser, News, Wiki.",
        "Installed tab: terminal programs on your Pi (htop, vim, mc...) get Home tiles. Anything you install "
        "with Packages shows up there. Press + to add any command, - to remove one.",
        "Updater: checks GitHub for new versions and installs them with one key. A NEW badge appears "
        "on its tile when there's an update.",
    ]),
    ("1.0.0", "First release", [
        "38 apps, 8 themes, mouse support, Favorites, a welcome tour and help on F1.",
    ]),
]


def _v(s):
    return tuple(int(n) for n in re.findall(r"\d+", s or "")[:3]) or (0,)


def releases_since(version):
    """Releases newer than `version` (all of them if version is empty)."""
    return [r for r in RELEASES if _v(r[0]) > _v(version)] if version else RELEASES[:1]


def build_lines(releases, width):
    lines = []   # (text, role)
    for i, (ver, title, items) in enumerate(releases):
        if i:
            lines.append(("", "norm"))
        lines.append(("%s PhotonOS %s  %s" % (GL.diamond if hasattr(GL, "diamond") else "*", ver, title), "acc"))
        lines.append(("", "norm"))
        for item in items:
            wrapped = textwrap.wrap(item, max(20, width - 4)) or [""]
            lines.append(("  %s %s" % (GL.bullet, wrapped[0]), "norm"))
            for more in wrapped[1:]:
                lines.append(("    " + more, "norm"))
    return lines


def show(shell, since=None, everything=False):
    """Show the What's new dialog. since: the version the user had before updating."""
    rels = RELEASES if everything else releases_since(since)
    if not rels:
        return
    A = shell.theme
    lv = ListView([])
    state = {"w": 0}
    title = " What's new in PhotonOS %s " % core.VERSION

    def draw(c):
        w = min(76, c.w - 4)
        h = min(max(12, c.h - 6), c.h - 2)
        inner = shell._dialog_box(c, h, w, title, "acc")
        if state["w"] != inner.w:
            state["w"] = inner.w
            lv.set(build_lines(rels, inner.w), keep=False)
        sub = ("Updated from %s" % since) if since and not everything else "All releases"
        inner.put(0, 0, sub, A("dim"))
        body_h = inner.h - 3

        def row(cc, y, x, ww, item, sel):
            text, role = item
            cc.put(y, x, text[:ww], A(role))
        lv.sel = lv.top          # scroll as a page, no selection bar
        lv.draw(inner, 1, 0, body_h, inner.w, row, attr_sb=A("box"), clickable=False)
        more = len(lv.items) > body_h
        hint = "Up/Down to scroll   " if more else ""
        btn = "  Got it  "
        inner.put(inner.h - 1, 0, hint + ("Enter to close" if not more else ""), A("dim"))
        bx = inner.w - len(btn)
        inner.put(inner.h - 1, bx, btn, A("sel"))
        inner.hit(inner.h - 1, bx, 1, len(btn), ("key", 10))

    def key(k):
        if is_enter(k) or k in (KEY_ESC, "q", " "):
            return True
        n = len(lv.items)
        if k in (curses.KEY_DOWN, "j"):
            lv.top = min(max(0, n - 1), lv.top + 1)
        elif k in (curses.KEY_UP, "k"):
            lv.top = max(0, lv.top - 1)
        elif k == curses.KEY_NPAGE:
            lv.top = min(max(0, n - 1), lv.top + 10)
        elif k == curses.KEY_PPAGE:
            lv.top = max(0, lv.top - 10)
        return None
    shell.modal(draw, key)


def check_after_update(shell):
    """Call at start-up: shows the notes once when the version changed since the last run."""
    cfg = shell.cfg
    last = cfg["last_version"] or ""
    if last == core.VERSION:
        return
    if last or cfg["welcomed"]:
        # welcomed but no last_version means an update from before this feature existed
        show(shell, since=last or "1.0.0")
    cfg["last_version"] = core.VERSION
