"""GPIO header explorer, Settings and About."""
import curses
import os
import re
import time

from .. import core
from ..core import GL, LOGO, App, fmt_bytes, fmt_dur, is_enter
from ..sysinfo import have, run
from .system import bg

HEADER = [
    (1, "3V3", "pwr"), (2, "5V", "pwr"), (3, "GPIO2", 2, "SDA"), (4, "5V", "pwr"), (5, "GPIO3", 3, "SCL"),
    (6, "GND", "gnd"), (7, "GPIO4", 4, "GPCLK0"), (8, "GPIO14", 14, "TXD"), (9, "GND", "gnd"),
    (10, "GPIO15", 15, "RXD"), (11, "GPIO17", 17, ""), (12, "GPIO18", 18, "PWM0"), (13, "GPIO27", 27, ""),
    (14, "GND", "gnd"), (15, "GPIO22", 22, ""), (16, "GPIO23", 23, ""), (17, "3V3", "pwr"),
    (18, "GPIO24", 24, ""), (19, "GPIO10", 10, "MOSI"), (20, "GND", "gnd"), (21, "GPIO9", 9, "MISO"),
    (22, "GPIO25", 25, ""), (23, "GPIO11", 11, "SCLK"), (24, "GPIO8", 8, "CE0"), (25, "GND", "gnd"),
    (26, "GPIO7", 7, "CE1"), (27, "ID_SD", 0, "EEPROM"), (28, "ID_SC", 1, "EEPROM"), (29, "GPIO5", 5, ""),
    (30, "GND", "gnd"), (31, "GPIO6", 6, ""), (32, "GPIO12", 12, "PWM0"), (33, "GPIO13", 13, "PWM1"),
    (34, "GND", "gnd"), (35, "GPIO19", 19, "MISO1"), (36, "GPIO16", 16, ""), (37, "GPIO26", 26, ""),
    (38, "GPIO20", 20, "MOSI1"), (39, "GND", "gnd"), (40, "GPIO21", 21, "SCLK1"),
]


CONSOLE_SETUP = "/etc/default/console-setup"
# (label, FONTFACE, FONTSIZE); None means keep the font and only fix the character set
FONTS = [
    ("Terminus 8x16   (standard, most text)", "Terminus", "8x16"),
    ("Terminus 10x20  (bigger)", "Terminus", "10x20"),
    ("Terminus 12x24  (big, good on TVs)", "Terminus", "12x24"),
    ("Terminus 16x32  (huge, far away TVs)", "Terminus", "16x32"),
    ("Fixed 8x16      (Raspberry Pi OS default look)", "Fixed", "8x16"),
]


def read_console_setup():
    vals = {}
    try:
        with open(CONSOLE_SETUP) as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return vals


def console_font_label():
    v = read_console_setup()
    if not v:
        return "configure..."
    face, size = v.get("FONTFACE", ""), v.get("FONTSIZE", "")
    return ("%s %s" % (face, size)).strip() or "default"


def font_script(face, size):
    """Shell script (run with sudo) that sets the font plus the Uni2 character set, which has the block
    and box symbols PhotonOS draws (the "guess" set often lacks them and shows # instead)."""
    sets = [("CODESET", "Uni2"), ("FONTFACE", face), ("FONTSIZE", size)]
    lines = ["f=%s" % CONSOLE_SETUP]
    for k, v in sets:
        lines.append('if grep -q "^%s=" "$f"; then sed -i \'s/^%s=.*/%s="%s"/\' "$f"; '
                     'else echo \'%s="%s"\' >> "$f"; fi' % (k, k, k, v, k, v))
    lines.append("setupcon --force 2>/dev/null || setupcon")
    return "; ".join(lines)


class GPIO(App):
    name = "GPIO"
    icon = ("::::::", "::::::")
    cat = "System"
    desc = "Live 40-pin header: read and toggle pins"
    interval = 1.0
    hints = (("Arrows", "Pin"), ("Enter", "Toggle"), ("o/i", "Output/Input"), ("u/d/n", "Pull up/down/none"))

    def __init__(self, os_):
        super().__init__(os_)
        self.sel = 6
        self.state = {}
        self.tool = "pinctrl" if have("pinctrl") else ("raspi-gpio" if have("raspi-gpio") else None)
        self._t = 0
        self._new = False

    def load(self):
        st = {}
        if self.tool == "pinctrl":
            rc, out = run(["pinctrl", "get"], timeout=3)
            for line in out.splitlines():
                m = re.match(r"\s*(\d+):\s*(\w+)\s*(\w*)\s*\|\s*(hi|lo)", line)
                if m:
                    st[int(m.group(1))] = dict(func=m.group(2), pull=m.group(3), level=m.group(4) == "hi")
        elif self.tool == "raspi-gpio":
            rc, out = run(["raspi-gpio", "get"], timeout=3)
            for line in out.splitlines():
                m = re.match(r"GPIO (\d+): level=(\d) .*func=(\S+)(?: pull=(\S+))?", line)
                if m:
                    st[int(m.group(1))] = dict(func=m.group(3).lower()[:6], pull=(m.group(4) or "").lower()[:4],
                                               level=m.group(2) == "1")
        self.state = st
        self._new = True

    def tick(self):
        if self.tool and time.time() - self._t > 1:
            self._t = time.time()
            bg(self.load)
        if self._new:
            self._new = False
            return True

    def gpio_set(self, n, *args):
        cmd = [self.tool, "set", str(n)] + list(args)
        rc, out = run(cmd, timeout=3)
        if rc != 0:
            rc, out = run(["sudo", "-n"] + cmd, timeout=3)
        if rc != 0:
            self.toast(out.strip()[:60] or "failed", "err")
        self._t = 0

    def key(self, k):
        if k == curses.KEY_UP:
            self.sel = (self.sel - 2) % 40
        elif k == curses.KEY_DOWN:
            self.sel = (self.sel + 2) % 40
        elif k in (curses.KEY_LEFT, curses.KEY_RIGHT):
            self.sel ^= 1
        else:
            pin = HEADER[self.sel]
            if len(pin) < 4 or not self.tool:
                return False
            n = pin[2]
            s = self.state.get(n, {})
            if is_enter(k) or k == " ":
                if s.get("func") not in ("op", "output"):
                    if not self.os.confirm("Make GPIO%d an output?" % n):
                        return True
                self.gpio_set(n, "op", "dl" if s.get("level") else "dh")
            elif k == "o":
                self.gpio_set(n, "op")
            elif k == "i":
                self.gpio_set(n, "ip")
            elif k in ("u", "d", "n"):
                self.gpio_set(n, {"u": "pu", "d": "pd", "n": "pn"}[k])
            else:
                return False
        return True

    def draw(self, c):
        A = self.A
        if not self.tool:
            c.put(0, 1, "pinctrl / raspi-gpio not found - showing pinout only.", A("warn"))
        rowsh = 20
        y0 = max(1, (c.h - rowsh - 4) // 2)
        cw = 22
        x0 = max(0, (c.w - cw * 2 - 12) // 2)
        c.box(y0 - 1, x0 + cw - 1, rowsh + 2, 14, A("box"), "J8")
        for i, pin in enumerate(HEADER):
            num, label, kind = pin[0], pin[1], pin[2]
            r, side = divmod(i, 2)
            y = y0 + r
            sel = i == self.sel
            if kind == "pwr":
                role, dot = ("err" if label == "5V" else "warn"), GL.full
            elif kind == "gnd":
                role, dot = "dim", GL.full
            else:
                s = self.state.get(kind, {})
                role = "ok" if s.get("level") else "acc"
                dot = GL.bullet if s.get("level") else GL.empty
            pad = "%2d %s" % (num, dot) if side == 0 else "%s %-2d" % (dot, num)
            px = x0 + cw + 1 if side == 0 else x0 + cw + 7
            c.put(y, px, pad, A("sel") if sel else A(role))
            extra = pin[3] if len(pin) > 3 else ""
            txt = ("%s %s" % (extra, label)).strip() if side == 0 else ("%s %s" % (label, extra)).strip()
            if side == 0:
                c.put(y, x0 + cw - 2 - len(txt), txt, A("hi") if sel else A(role if kind in ("pwr", "gnd") else "norm"))
            else:
                c.put(y, x0 + cw + 14, txt, A("hi") if sel else A(role if kind in ("pwr", "gnd") else "norm"))
        pin = HEADER[self.sel]
        info_y = y0 + rowsh + 2
        if len(pin) > 3:
            s = self.state.get(pin[2], {})
            msg = "Pin %d  GPIO%d  %s  func:%s  pull:%s  level:%s" % (
                pin[0], pin[2], pin[3] or "", s.get("func", "?"), s.get("pull", "?") or "-",
                "HIGH" if s.get("level") else "low" if s else "?")
        else:
            msg = "Pin %d  %s" % (pin[0], pin[1])
        c.center(info_y, msg, A("acc2"))


# =========================================================================== Settings
AUTOSTART_START = "# >>> PhotonOS autostart >>>"
AUTOSTART_END = "# <<< PhotonOS autostart <<<"
AUTOSTART_BLOCK = """%s
if [ -z "$SSH_CONNECTION" ] && [ "$(tty)" = "/dev/tty1" ] && command -v photon >/dev/null 2>&1; then
    photon
fi
%s
""" % (AUTOSTART_START, AUTOSTART_END)


def profile_path():
    return os.path.expanduser("~/.bash_profile")


def autostart_enabled():
    try:
        with open(profile_path()) as f:
            return AUTOSTART_START in f.read()
    except OSError:
        return False


def set_autostart(on):
    p = profile_path()
    try:
        with open(p) as f:
            txt = f.read()
    except OSError:
        txt = ""
        if os.path.exists(os.path.expanduser("~/.profile")):
            txt = "[ -f ~/.profile ] && . ~/.profile\n"
    if AUTOSTART_START in txt:
        a = txt.index(AUTOSTART_START)
        b = txt.index(AUTOSTART_END) + len(AUTOSTART_END)
        txt = (txt[:a] + txt[b:]).replace("\n\n\n", "\n\n")
    if on:
        txt = txt.rstrip("\n") + "\n\n" + AUTOSTART_BLOCK
    with open(p, "w") as f:
        f.write(txt)


class Settings(App):
    name = "Settings"
    icon = (" \\|/ ", "-(o)-")
    cat = "Settings"
    desc = "Themes, clock, screensaver, autostart and more"
    interval = 1.0
    hints = (("Left/Right", "Change"), ("Enter", "Edit/Run"))

    def __init__(self, os_):
        super().__init__(os_)
        self.sel = 0

    def options(self):
        cfg = self.cfg
        return [
            ("Theme", cfg["theme"], "cycle", ("theme", list(core.THEMES))),
            ("Glyphs", cfg["glyphs"], "cycle", ("glyphs", ["auto", "fancy", "safe"])),
            ("Clock", "24-hour" if cfg["clock24"] else "12-hour", "bool", "clock24"),
            ("Temperature", cfg["temp_unit"], "cycle", ("temp_unit", ["C", "F"])),
            ("Your name", cfg["username"] or os.environ.get("USER", ""), "text", "username"),
            ("Weather city", cfg["weather_city"] or "(auto)", "text", "weather_city"),
            ("Screensaver", cfg["screensaver"], "cycle", ("screensaver", ["Starfield", "Matrix", "Pipes", "Fire", "Aquarium", "Clock", "Off"])),
            ("Saver after", "%d min" % cfg["saver_minutes"], "cycle", ("saver_minutes", [1, 2, 5, 10, 15, 30, 60])),
            ("Boot splash", "on" if cfg["splash"] else "off", "bool", "splash"),
            ("Home sidebar", "on" if cfg["show_sidebar"] else "off", "bool", "show_sidebar"),
            ("Mouse", "on" if cfg["mouse"] else "off", "bool", "mouse"),
            ("RAM & swap", "open...", "call", "memory"),
            ("GUI layout", "stats panel + app" if cfg["gui_layout"] != "full" else "app full-screen", "cycle",
             ("gui_layout", ["split", "full"])),
            ("Update checks", "on" if cfg["auto_update"] else "off", "bool", "auto_update"),
            ("Autostart on tty1", "on" if autostart_enabled() else "off", "auto", None),
            ("Console font", console_font_label(), "call", "font"),
            ("raspi-config", "open...", "run", ["raspi-config"]),
            ("Timezone", time.strftime("%Z"), "run", ["dpkg-reconfigure", "tzdata"]),
            ("Welcome tour", "start...", "call", "tour"),
            ("Reset all settings", "reset...", "call", "reset"),
        ]

    DESCRIPTIONS = {
        "Theme": "Colour scheme for the whole desktop. Tip: Glacier looks great over Raspberry Pi Connect and SSH.",
        "Glyphs": "auto picks simple characters on the Pi screen, fancy ones over SSH.",
        "Clock": "Show time as 24-hour (14:30) or 12-hour (2:30 PM).",
        "Temperature": "Celsius or Fahrenheit for CPU temperature and weather.",
        "Your name": "Used in the Home screen greeting.",
        "Weather city": "Leave empty to detect your location automatically.",
        "Screensaver": "What appears when you leave the Pi alone.",
        "Saver after": "Minutes of no input before the screensaver starts.",
        "Boot splash": "The short PhotonOS logo animation at start-up.",
        "Home sidebar": "System stats panel on the right of Home (wide screens).",
        "Mouse": "Click and scroll. Turn off to select text with the mouse over SSH.",
        "RAM & swap": "See RAM, zram and swap use. Turn on zram to make the Pi 3's 1 GB go further.",
        "GUI layout": "How GUI apps open: next to a live stats panel (CPU, RAM, GPU...), or full-screen.",
        "Update checks": "Look for a new PhotonOS release on GitHub a few times a day (open Updater to install).",
        "Autostart on tty1": "Open PhotonOS automatically on the Pi's own screen at boot.",
        "Console font": "Font for the Pi's own HDMI screen only. Terminus is crisp and has every symbol PhotonOS draws. SSH/browser use their own font.",
        "raspi-config": "The official Raspberry Pi setup tool.",
        "Timezone": "Set your local time zone.",
        "Welcome tour": "Run the first-start setup again.",
        "Reset all settings": "Put every setting back to default. Notes and files are kept.",
    }

    def pick_font(self):
        if not os.path.exists(CONSOLE_SETUP):
            self.os.message("Console font", "This system has no console-setup, so the font can't be changed here.")
            return
        opts = [f[0] for f in FONTS] + ["Advanced (the full Debian font tool)..."]
        i = self.os.choose("Console font for the Pi's screen", opts)
        if i is None:
            return
        if i == len(FONTS):
            self.os.run_external(self.os.sudo(["dpkg-reconfigure", "console-setup"]))
            return
        _label, face, size = FONTS[i]
        rc = self.os.run_external(self.os.sudo(["sh", "-c", font_script(face, size)]), pause=False,
                                  title="Setting the console font to %s %s" % (face, size))
        if rc != 0:
            self.os.toast("Couldn't change the font", "err")
        elif os.environ.get("TERM") == "linux":
            self.os.toast("Font set to %s %s" % (face, size), "ok")
        else:
            self.os.toast("Saved. It shows on the Pi's own screen after a reboot", "ok")

    def click(self, i):
        if self.sel == i:
            self.key(10)
        else:
            self.sel = i

    def change(self, d):
        label, val, kind, arg = self.options()[self.sel]
        if kind == "cycle":
            key, vals = arg
            cur = self.cfg[key]
            i = vals.index(cur) if cur in vals else 0
            self.cfg[key] = vals[(i + d) % len(vals)]
            if key in ("theme", "glyphs"):
                self.os.apply_look()
        elif kind == "bool":
            self.cfg[arg] = not self.cfg[arg]
            if arg == "mouse":
                self.os.set_mouse()
        elif kind == "auto":
            try:
                set_autostart(not autostart_enabled())
                self.toast("Autostart %s" % ("enabled" if autostart_enabled() else "disabled"), "ok")
            except OSError as e:
                self.toast(str(e), "err")

    def key(self, k):
        opts = self.options()
        if k in (curses.KEY_UP, "k"):
            self.sel = (self.sel - 1) % len(opts)
        elif k in (curses.KEY_DOWN, "j"):
            self.sel = (self.sel + 1) % len(opts)
        elif k in (curses.KEY_LEFT, "h"):
            self.change(-1)
        elif k in (curses.KEY_RIGHT, "l"):
            self.change(1)
        elif is_enter(k) or k == " ":
            label, val, kind, arg = opts[self.sel]
            if kind == "text":
                v = self.os.prompt(label, self.cfg[arg])
                if v is not None:
                    self.cfg[arg] = v
            elif kind == "run":
                self.os.run_external(self.os.sudo(arg))
            elif arg == "memory":
                self.os.open_app("RAM & Swap")
            elif arg == "font":
                self.pick_font()
            elif arg == "tour":
                self.os.welcome()
            elif arg == "reset":
                if self.os.confirm("Reset all settings to default?", danger=True):
                    self.cfg.data = dict(core.DEFAULT_CONFIG, welcomed=True)
                    self.cfg.save()
                    self.os.apply_look()
                    self.os.set_mouse()
                    self.toast("Settings reset", "ok")
            else:
                self.change(1)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        lw = min(60, c.w * 3 // 5)
        p = self.panel(c, 0, 0, c.h, lw, "Settings", True)
        for i, (label, val, kind, arg) in enumerate(self.options()):
            y = i
            if y >= p.h:
                break
            sel = i == self.sel
            p.hit(y, 0, 1, p.w, ("call", lambda i=i: self.click(i)))
            arrows = kind in ("cycle", "bool", "auto")
            v = ("%s %s %s" % (GL.larrow, val, GL.arrow)) if (arrows and sel) else str(val)
            if sel:
                p.put(y, 0, (" " + label).ljust(p.w), A("sel"))
                p.right(y, v + " ", A("sel"))
            else:
                p.put(y, 1, label, A("norm"))
                p.right(y, v + " ", A("acc") if kind not in ("run", "call") else A("dim"))
        desc = self.DESCRIPTIONS.get(self.options()[self.sel][0], "")
        if p.h > len(self.options()) + 2:
            p.hline(p.h - 3, 0, p.w, A("box"))
            p.put(p.h - 2, 0, desc[: p.w], A("acc2"))
            p.put(p.h - 1, 0, "Left/Right changes, Enter opens, or click."[: p.w], A("dim"))
        q = self.panel(c, 0, lw, c.h, c.w - lw, "Preview  " + self.cfg["theme"])
        for i, role in enumerate(["norm", "dim", "acc", "acc2", "ok", "warn", "err", "title"]):
            q.put(i, 0, GL.full * 4, A(role))
            q.put(i, 5, role, A(role))
        q.put(9, 0, " selected ", A("sel"))
        q.put(9, 11, " bar ", A("bar"))
        q.put(9, 17, " alt ", A("selbar"))
        q.bar(11, 0, q.w, 0.62, A("acc"), A("box"))
        q.spark(12, 0, q.w, [abs((i % 16) - 8) for i in range(q.w)], A("acc2"))
        for i, l in enumerate(LOGO):
            q.put(14 + i, 0, l[: q.w], A("acc"))
        q.put(18, 0, "colors: %s" % ("256" if self.A.rich else "8 (console)"), A("dim"))
        q.put(19, 0, "glyphs: %s" % GL.mode, A("dim"))
        if os.environ.get("TERM") == "linux":   # the font only applies to the Pi's own screen
            q.put(20, 0, "Tip: pick the Terminus font in", A("dim"))
            q.put(21, 0, "'Console font' for crisper text.", A("dim"))
        else:
            q.put(20, 0, "Text size: use your terminal's or", A("dim"))
            q.put(21, 0, "browser's zoom (Ctrl + / Ctrl -).", A("dim"))


# =========================================================================== About
class About(App):
    name = "About"
    icon = ("█▀█  ", "█▀▀  ")
    cat = "Settings"
    desc = "PhotonOS and system summary"
    interval = 1.0

    def draw(self, c):
        A, s = self.A, self.sys
        y0 = max(1, c.h // 2 - 10)
        lw = len(LOGO[0])
        rows = [
            ("OS", "PhotonOS %s on %s" % (core.VERSION, s.os_name)), ("Host", s.model), ("Kernel", s.kernel),
            ("Uptime", fmt_dur(s.uptime)), ("Shell", os.path.basename(os.environ.get("SHELL", "bash"))),
            ("Terminal", "%s  %dx%d" % (os.environ.get("TERM", "?"), c.w, c.h + 2)),
            ("CPU", "%d x %s  %s" % (s.ncpu, s.arch, ("%d MHz" % s.freq) if s.freq else "")),
            ("Memory", "%s / %s" % (fmt_bytes(s.mem_used), fmt_bytes(s.mem_total))),
            ("Disk", "%s / %s" % (fmt_bytes(s.disk("/")[1]), fmt_bytes(s.disk("/")[0]))),
            ("Temp", self.os.fmt_temp(s.temp)), ("Local IP", s.ip), ("Apps", str(len(self.os.registry))),
            ("Theme", "%s (%s colors, %s glyphs)" % (self.cfg["theme"], "256" if A.rich else "8", GL.mode)),
        ]
        wide = c.w >= lw + 60
        if wide:
            x0 = (c.w - lw - 56) // 2
            for i, l in enumerate(LOGO):
                c.put(y0 + 2 + i, x0, l, A("acc"))
            c.put(y0 + 6, x0, "the light-speed shell", A("acc2"))
            c.put(y0 + 7, x0, "for Raspberry Pi", A("acc2"))
            rx, ry = x0 + lw + 6, y0
        else:
            for i, l in enumerate(LOGO):
                c.center(y0 + i, l, A("acc"))
            rx, ry = max(2, (c.w - 50) // 2), y0 + 4
        title = "%s@%s" % (os.environ.get("USER", "pi"), s.hostname)
        c.put(ry, rx, title, A("acc"))
        c.put(ry + 1, rx, GL.h * len(title), A("box"))
        for i, (k, v) in enumerate(rows):
            c.put(ry + 2 + i, rx, k, A("acc2"))
            c.put(ry + 2 + i, rx + 10, v[: max(0, c.w - rx - 11)], A("norm"))
        yy = ry + 3 + len(rows)
        for i, role in enumerate(["err", "warn", "ok", "acc", "acc2", "title", "dim", "hi"]):
            c.put(yy, rx + i * 3, GL.full * 3, A(role))
        c.put(yy + 2, rx, "Made with %s, Python and curses." % GL.heart, A("dim"))
