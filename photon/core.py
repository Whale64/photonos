"""PhotonOS core: config, themes, glyphs, drawing canvas and reusable widgets."""
import curses
import itertools
import json
import os
import sys
import threading
import time

VERSION = "1.5.2"
REPO = "Whale64/photonos"
CONFIG_DIR = os.path.expanduser("~/.config/photonos")
DATA_DIR = os.path.expanduser("~/.local/share/photonos")

DEFAULT_CONFIG = {
    "theme": "Photon",
    "glyphs": "auto",          # auto | fancy | safe
    "clock24": True,
    "username": "",
    "weather_city": "",
    "screensaver": "Starfield",  # Starfield | Matrix | Clock | Off
    "saver_minutes": 10,
    "splash": True,
    "show_sidebar": True,
    "temp_unit": "C",
    "mouse": True,
    "auto_update": True,
    "last_update_check": 0,
    "latest_seen": "",
    "custom_apps": [],
    "hidden_programs": [],
    "welcomed": False,
    "last_version": "",
    "gui_layout": "split",
    "favorites": ["Monitor", "Files", "Wi-Fi", "Weather", "Editor", "Terminal", "Pi Info",
                  "Packages", "Calculator", "Snake", "Settings", "Power"],
}


# --------------------------------------------------------------------------- config
def _same_kind(v, default):
    """True if a loaded config value has the type its DEFAULT_CONFIG entry expects."""
    if isinstance(default, bool):
        return isinstance(v, bool)
    if isinstance(default, (int, float)):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, type(default))


def _clean_config(loaded):
    """Loaded config values, minus any whose type is wrong (a hand-edited or damaged file).
    Keys PhotonOS has no default for are kept as they are."""
    out = {}
    if not isinstance(loaded, dict):
        return out
    for k, v in loaded.items():
        if k not in DEFAULT_CONFIG:
            out[k] = v
            continue
        if not _same_kind(v, DEFAULT_CONFIG[k]):
            continue
        if k in ("favorites", "hidden_programs"):
            v = [x for x in v if isinstance(x, str)]
        elif k == "custom_apps":
            v = [x for x in v if isinstance(x, dict)]
        out[k] = v
    return out


_tmp_seq = itertools.count()


def _write_atomic(path, text):
    """Write text to path via a temp file no other writer (thread or process) shares."""
    tmp = "%s.%d.%d.%d.tmp" % (path, os.getpid(), threading.get_ident(), next(_tmp_seq))
    try:
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Config:
    def __init__(self):
        self.path = os.path.join(CONFIG_DIR, "config.json")
        self.data = dict(DEFAULT_CONFIG)
        self._lock = threading.RLock()
        try:
            with open(self.path) as f:
                self.data.update(_clean_config(json.load(f)))
        except Exception:
            pass

    def __getitem__(self, k):
        return self.data.get(k, DEFAULT_CONFIG.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v
        self.save()

    def get(self, k, d=None):
        return self.data.get(k, d)

    def save(self):
        # Saved from the main loop and from background threads (update check): one at a time,
        # from a snapshot, through a temp file of its own.
        with self._lock:
            try:
                text = json.dumps(dict(self.data), indent=2)
                os.makedirs(CONFIG_DIR, exist_ok=True)
                _write_atomic(self.path, text)
            except Exception:
                pass


def data_path(*parts):
    p = os.path.join(DATA_DIR, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def load_json(name, default):
    try:
        with open(data_path(name)) as f:
            return json.load(f)
    except Exception:
        return default


def save_json(name, obj):
    try:
        _write_atomic(data_path(name), json.dumps(obj, indent=1))
    except Exception:
        pass


# --------------------------------------------------------------------------- themes
B, R, G_, Y, BL, M, C, W = (curses.COLOR_BLACK, curses.COLOR_RED, curses.COLOR_GREEN,
                            curses.COLOR_YELLOW, curses.COLOR_BLUE, curses.COLOR_MAGENTA,
                            curses.COLOR_CYAN, curses.COLOR_WHITE)

# 256-colour palette entries + 8-colour fallbacks (for the raw Linux console)
THEMES = {
    "Photon":    dict(bg=234, fg=253, dim=243, acc=51,  acc2=207, box=30,  bar=236, ok=84,  warn=221, err=203, a8=C, b8=M, bar8=BL),
    "Synthwave": dict(bg=233, fg=225, dim=97,  acc=213, acc2=87,  box=96,  bar=54,  ok=121, warn=228, err=197, a8=M, b8=C, bar8=M),
    "Amber":     dict(bg=233, fg=223, dim=137, acc=214, acc2=230, box=130, bar=236, ok=178, warn=220, err=196, a8=Y, b8=W, bar8=Y),
    "Matrix":    dict(bg=232, fg=157, dim=28,  acc=46,  acc2=195, box=22,  bar=234, ok=46,  warn=190, err=160, a8=G_, b8=W, bar8=G_),
    "Glacier":   dict(bg=235, fg=255, dim=245, acc=117, acc2=153, box=67,  bar=24,  ok=115, warn=222, err=210, a8=C, b8=W, bar8=BL),
    "Crimson":   dict(bg=233, fg=252, dim=95,  acc=203, acc2=216, box=88,  bar=52,  ok=150, warn=222, err=196, a8=R, b8=Y, bar8=R),
    "Forest":    dict(bg=234, fg=194, dim=65,  acc=114, acc2=186, box=29,  bar=22,  ok=120, warn=179, err=167, a8=G_, b8=Y, bar8=G_),
    "Mono":      dict(bg=232, fg=250, dim=240, acc=255, acc2=248, box=238, bar=236, ok=255, warn=250, err=255, a8=W, b8=W, bar8=B),
}

def xterm_rgb(n):
    """RGB hex for an xterm-256 colour number."""
    if n < 16:
        base = ["000000", "800000", "008000", "808000", "000080", "800080", "008080", "c0c0c0",
                "808080", "ff0000", "00ff00", "ffff00", "0000ff", "ff00ff", "00ffff", "ffffff"]
        return base[n]
    if n >= 232:
        v = 8 + 10 * (n - 232)
        return "%02x%02x%02x" % (v, v, v)
    n -= 16
    lv = [0, 95, 135, 175, 215, 255]
    return "%02x%02x%02x" % (lv[n // 36], lv[(n // 6) % 6], lv[n % 6])


def on_vt():
    """True on a real Linux virtual console (the Pi's own screen), whose 16 colours can be redefined."""
    if os.environ.get("TERM") != "linux":
        return False
    try:
        import re
        return bool(re.match(r"^/dev/tty\d+$", os.ttyname(sys.__stdout__.fileno())))
    except (OSError, AttributeError, ValueError):
        return False


def console_palette(t):
    """The 16 console colours, redefined so the 8-colour roles show the theme's real colours.
    Slots: 0 bg, 1 err, 2 ok, 3 warn, 4 bar, 5 acc2, 6 acc, 7 fg; 8-15 are what bold (bright) gives."""
    slots = [t["bg"], t["err"], t["ok"], t["warn"], t["bar"], t["acc2"], t["acc"], t["fg"],
             t["dim"], t["err"], t["ok"], t["warn"], t["box"], t["acc2"], t["acc"], 231]
    return "".join("\033]P%X%s" % (i, xterm_rgb(c)) for i, c in enumerate(slots))


KDGETMODE, KD_TEXT = 0x4B3B, 0


def wait_text_mode(timeout=5.0):
    """After a graphical program, wait until the console is back in text mode (the compositor or
    seatd may hand it back a moment after the program exits). True if it had to wait."""
    if not on_vt():
        return False
    import fcntl
    import struct
    end = time.time() + timeout
    waited = False
    while True:
        try:
            buf = fcntl.ioctl(sys.__stdout__.fileno(), KDGETMODE, struct.pack("i", 0))
            if struct.unpack("i", buf)[0] == KD_TEXT:
                fix_keyboard_mode()
                return waited
        except (OSError, ValueError, AttributeError):
            return waited
        if time.time() > end:
            force_text_mode()
            return True
        waited = True
        time.sleep(0.05)


KDSETMODE, KDSKBMODE, K_UNICODE = 0x4B3A, 0x4B45, 0x03


def fix_keyboard_mode():
    """A crashed compositor can leave the keyboard switched off (keys do nothing). Put it back."""
    import fcntl
    import struct
    try:
        fd = sys.__stdout__.fileno()
        mode = struct.unpack("i", fcntl.ioctl(fd, 0x4B44, struct.pack("i", 0)))[0]    # KDGKBMODE
        if mode not in (K_UNICODE, 0x01):                                            # unicode / xlate
            fcntl.ioctl(fd, KDSKBMODE, K_UNICODE)
    except (OSError, ValueError, AttributeError):
        pass


def force_text_mode():
    """Take the console back from a graphical program that crashed without handing it back: text
    mode on, keyboard back to normal (the console's own user may do this on its own terminal)."""
    import fcntl
    try:
        fd = sys.__stdout__.fileno()
        fcntl.ioctl(fd, KDSETMODE, KD_TEXT)
    except (OSError, ValueError, AttributeError):
        pass
    fix_keyboard_mode()
    try:
        sys.__stdout__.write("\033c")            # reset the console's state (colours, modes)
        sys.__stdout__.flush()
    except (OSError, ValueError, AttributeError):
        pass


def hide_console_cursor():
    if on_vt():
        try:
            sys.__stdout__.write("\033[?25l")
            sys.__stdout__.flush()
        except (OSError, ValueError):
            pass


def reset_console_palette():
    if on_vt():
        try:
            sys.__stdout__.write("\033]R")
            sys.__stdout__.flush()
        except (OSError, ValueError):
            pass


ROLES = ["norm", "dim", "acc", "acc2", "ok", "warn", "err", "sel", "bar", "barhi",
         "box", "title", "input", "selbar", "hi", "inv2", "shadow"]


class Theme:
    def __init__(self):
        self.pairs = {}
        self.name = "Photon"
        self.rich = False
        self.vt = False

    def apply(self, name):
        if name not in THEMES:
            name = "Photon"
        self.name = name
        t = THEMES[name]
        try:
            curses.start_color()
        except curses.error:
            pass
        self.rich = curses.has_colors() and curses.COLORS >= 256
        BOLD = curses.A_BOLD
        if self.rich:
            spec = {
                "norm": (t["fg"], t["bg"], 0), "dim": (t["dim"], t["bg"], 0),
                "acc": (t["acc"], t["bg"], BOLD), "acc2": (t["acc2"], t["bg"], BOLD),
                "ok": (t["ok"], t["bg"], 0), "warn": (t["warn"], t["bg"], 0),
                "err": (t["err"], t["bg"], BOLD), "sel": (t["bg"], t["acc"], BOLD),
                "bar": (t["fg"], t["bar"], 0), "barhi": (t["acc"], t["bar"], BOLD),
                "box": (t["box"], t["bg"], 0), "title": (t["acc2"], t["bg"], BOLD),
                "input": (t["fg"], t["bar"], 0), "selbar": (t["bg"], t["acc2"], BOLD),
                "hi": (231, t["bg"], BOLD), "inv2": (t["bg"], t["acc2"], BOLD),
                "shadow": (t["dim"], 16, 0),
            }
        elif on_vt():
            # The Pi's own screen: load the theme's real colours into the console palette (see
            # console_palette) and use the same roles as the 256-colour version. Bold picks slots 8-15.
            try:
                sys.__stdout__.write(console_palette(t))
                sys.__stdout__.flush()
            except (OSError, ValueError):
                pass
            self.vt = True
            spec = {
                "norm": (W, B, 0), "dim": (B, B, BOLD),
                "acc": (C, B, BOLD), "acc2": (M, B, BOLD),
                "ok": (G_, B, BOLD), "warn": (Y, B, BOLD),
                "err": (R, B, BOLD), "sel": (B, C, 0),
                "bar": (W, BL, 0), "barhi": (C, BL, BOLD),
                "box": (BL, B, BOLD), "title": (M, B, BOLD),
                "input": (W, BL, 0), "selbar": (B, M, 0),
                "hi": (W, B, BOLD), "inv2": (B, M, 0), "shadow": (B, B, 0),
            }
        else:
            a, b, br = t["a8"], t["b8"], t["bar8"]
            barfg = B if br in (C, Y, W, G_) else W
            spec = {
                "norm": (W, B, 0), "dim": (B, B, BOLD), "acc": (a, B, BOLD),
                "acc2": (b, B, BOLD), "ok": (G_, B, BOLD), "warn": (Y, B, BOLD),
                "err": (R, B, BOLD), "sel": (B, a, 0), "bar": (barfg, br, 0),
                "barhi": (barfg, br, BOLD), "box": (a, B, 0), "title": (b, B, BOLD),
                "input": (W, BL if br != BL else B, BOLD), "selbar": (B, b, 0),
                "hi": (W, B, BOLD), "inv2": (B, b, 0), "shadow": (B, B, 0),
            }
        for i, role in enumerate(ROLES, start=1):
            fg, bg, extra = spec[role]
            try:
                curses.init_pair(i, fg, bg)
                self.pairs[role] = curses.color_pair(i) | extra
            except curses.error:
                self.pairs[role] = extra

    def __call__(self, role):
        return self.pairs.get(role, 0)


# --------------------------------------------------------------------------- glyphs
class Glyphs:
    FANCY = dict(tl="╭", tr="╮", bl="╰", br="╯", h="─", v="│", lt="├", rt="┤",
                 arrow="▸", larrow="◂", bullet="●", empty="○", check="✓", cross="✗",
                 spark="▁▂▃▄▅▆▇█", full="█", light="░", mid="▒", dense="▓", deg="°",
                 diamond="◆", up="▲", down="▼", star="★", note="♪", dot="·",
                 sep="│", folder="▣", file="▢", ell="…", heart="♥", play="▶", pause="‖",
                 htop="▀", hbot="▄", hh="━", vv="┃", track="─", eighths="▏▎▍▌▋▊▉")
    SAFE = dict(tl="┌", tr="┐", bl="└", br="┘", h="─", v="│", lt="├", rt="┤",
                arrow=">", larrow="<", bullet="*", empty="o", check="+", cross="x",
                spark=" ░▒▓█", full="█", light="░", mid="▒", dense="▓", deg="°",
                diamond="*", up="^", down="v", star="*", note="#", dot="·",
                sep="│", folder="+", file="-", ell="~", heart="<3", play=">", pause="=",
                htop="▀", hbot="▄", hh="─", vv="│", track="░", eighths="")

    def __init__(self):
        self.mode = "fancy"
        self.__dict__.update(self.FANCY)

    def apply(self, mode):
        if mode == "auto":
            mode = "safe" if os.environ.get("TERM", "") == "linux" else "fancy"
        self.mode = mode
        self.__dict__.update(self.FANCY if mode == "fancy" else self.SAFE)


# --------------------------------------------------------------------------- keys
KEY_ESC = 27
ENTER_KEYS = (10, 13, curses.KEY_ENTER)
BACK_KEYS = (curses.KEY_BACKSPACE, 127, 8)


def ctrl(c):
    return ord(c) & 0x1F


def is_enter(k):
    return k in ENTER_KEYS


def is_back(k):
    return k in BACK_KEYS


def is_char(k):
    return isinstance(k, str)


# --------------------------------------------------------------------------- canvas
HITS = []  # clickable regions registered while drawing: (y, x, h, w, action), absolute coords


# Set by the shell on the Linux console: translate table for symbols its font can't show
CONSOLE_MAP = None


class Canvas:
    """A clipped rectangular view onto the screen. All coords are local."""

    def __init__(self, scr, y, x, h, w):
        self.scr, self.y, self.x, self.h, self.w = scr, y, x, max(0, h), max(0, w)

    def sub(self, y, x, h, w):
        y2, x2 = max(0, y), max(0, x)
        h = min(h - (y2 - y), self.h - y2)
        w = min(w - (x2 - x), self.w - x2)
        return Canvas(self.scr, self.y + y2, self.x + x2, h, w)

    def put(self, y, x, s, attr=0):
        if y < 0 or y >= self.h or not s:
            return
        if CONSOLE_MAP:
            s = s.translate(CONSOLE_MAP)   # symbols the Pi's console font lacks -> look-alikes
        if x < 0:
            s = s[-x:]
            x = 0
        if x >= self.w:
            return
        s = s[: self.w - x]
        if not s:
            return
        try:
            self.scr.addstr(self.y + y, self.x + x, s, attr)
        except curses.error:
            pass

    def hit(self, y, x, h, w, action):
        """Register a clickable rectangle (local coords) for mouse support."""
        y0, x0 = max(0, y), max(0, x)
        y1, x1 = min(self.h, y + h), min(self.w, x + w)
        if y1 > y0 and x1 > x0:
            HITS.append((self.y + y0, self.x + x0, y1 - y0, x1 - x0, action))

    def fill(self, attr, ch=" "):
        line = ch * self.w
        for r in range(self.h):
            self.put(r, 0, line, attr)

    def clear_rect(self, y, x, h, w, attr):
        line = " " * w
        for r in range(y, y + h):
            self.put(r, x, line, attr)

    def center(self, y, s, attr=0):
        self.put(y, max(0, (self.w - len(s)) // 2), s, attr)

    def right(self, y, s, attr=0, pad=0):
        self.put(y, self.w - len(s) - pad, s, attr)

    def hline(self, y, x, w, attr, ch=None):
        self.put(y, x, (ch or GL.h) * max(0, w), attr)

    def vline(self, y, x, h, attr, ch=None):
        for r in range(h):
            self.put(y + r, x, ch or GL.v, attr)

    def box(self, y, x, h, w, attr, title=None, tattr=None, fill=None):
        if h < 2 or w < 2:
            return
        if fill is not None:
            self.clear_rect(y + 1, x + 1, h - 2, w - 2, fill)
        self.put(y, x, GL.tl + GL.h * (w - 2) + GL.tr, attr)
        for r in range(1, h - 1):
            self.put(y + r, x, GL.v, attr)
            self.put(y + r, x + w - 1, GL.v, attr)
        self.put(y + h - 1, x, GL.bl + GL.h * (w - 2) + GL.br, attr)
        if title:
            t = " %s " % title
            self.put(y, x + 2, t[: max(0, w - 4)], tattr if tattr is not None else attr)

    def bar(self, y, x, w, frac, attr_on, attr_off, label=None):
        frac = max(0.0, min(1.0, frac or 0.0))
        parts = GL.eighths
        if parts:                                   # smooth: fill in eighths of a cell
            units = int(round(frac * w * 8))
            n, rem = divmod(units, 8)
            self.put(y, x, GL.full * n, attr_on)
            if rem and n < w:
                self.put(y, x + n, parts[rem - 1], attr_on)
                n += 1
        else:
            n = int(round(frac * w))
            self.put(y, x, GL.full * n, attr_on)
        self.put(y, x + n, GL.track * (w - n), attr_off)

    def spark(self, y, x, w, values, attr, maxv=None):
        vals = list(values)[-w:]
        if not vals:
            return
        mv = maxv or max(vals) or 1
        chars = GL.spark
        n = len(chars) - 1
        s = "".join(chars[max(0, min(n, int(v / mv * n + 0.5)))] for v in vals)
        self.put(y, x + w - len(s), s, attr)

    def chart(self, y, x, h, w, values, attr, maxv, fmt, attr_grid, attr_label):
        """graph() with a scale: faint gridlines at 0, 50% and 100% of maxv, labelled on the left."""
        if h < 4 or w < 24:
            return self.graph(y, x, h, w, values, attr, maxv)
        labels = [(1.0, fmt(maxv)), (0.5, fmt(maxv / 2.0)), (0.0, fmt(0))]
        lw = max(len(t) for _f, t in labels) + 1
        gx, gw = x + lw, w - lw
        for frac, text in labels:
            r = int(round((1 - frac) * (h - 1)))
            self.put(y + r, x, text.rjust(lw - 1), attr_label)
            self.put(y + r, gx, GL.dot * gw, attr_grid)
        self.graph(y, gx, h, gw, values, attr, maxv)

    def graph(self, y, x, h, w, values, attr, maxv=None):
        """Multi-row bar graph made of block characters."""
        vals = list(values)[-w:]
        if not vals or h <= 0:
            return
        mv = maxv or max(vals) or 1
        chars = GL.spark
        levels = len(chars) - 1
        off = w - len(vals)
        for i, v in enumerate(vals):
            total = max(0.0, min(1.0, v / mv)) * h * levels
            for r in range(h):
                cell = total - r * levels
                if cell <= 0:
                    break
                ch = chars[-1] if cell >= levels else chars[int(cell)]
                if ch != " ":
                    self.put(y + h - 1 - r, x + off + i, ch, attr)


GL = Glyphs()  # global glyph table (mutated by Glyphs.apply)


# --------------------------------------------------------------------------- big font
BIG = {
    "0": ["███", "█ █", "█ █", "█ █", "███"], "1": [" █ ", "██ ", " █ ", " █ ", "███"],
    "2": ["███", "  █", "███", "█  ", "███"], "3": ["███", "  █", "███", "  █", "███"],
    "4": ["█ █", "█ █", "███", "  █", "  █"], "5": ["███", "█  ", "███", "  █", "███"],
    "6": ["███", "█  ", "███", "█ █", "███"], "7": ["███", "  █", "  █", "  █", "  █"],
    "8": ["███", "█ █", "███", "█ █", "███"], "9": ["███", "█ █", "███", "  █", "███"],
    ":": [" ", "█", " ", "█", " "], ".": [" ", " ", " ", " ", "█"], " ": ["  "] * 5,
    "-": ["   ", "   ", "███", "   ", "   "], "A": ["███", "█ █", "███", "█ █", "█ █"],
    "P": ["███", "█ █", "███", "█  ", "█  "], "M": ["█ █", "███", "█ █", "█ █", "█ █"],
}

LOGO = [
    "█▀█ █ █ █▀█ ▀█▀ █▀█ █▄ █",
    "█▀▀ █▀█ █ █  █  █ █ █ ▀█",
    "▀   ▀ ▀ ▀▀▀  ▀  ▀▀▀ ▀  ▀",
]


def big_width(text, scale=2):
    return sum((len(BIG.get(ch, BIG[" "])[0]) + 1) * scale for ch in text) - scale


def draw_big(c, y, x, text, attr, scale=2):
    cx = x
    for ch in text:
        rows = BIG.get(ch, BIG[" "])
        for r, row in enumerate(rows):
            for i, p in enumerate(row):
                if p != " ":
                    c.put(y + r, cx + i * scale, GL.full * scale, attr)
        cx += (len(rows[0]) + 1) * scale


# --------------------------------------------------------------------------- widgets
class LineEdit:
    def __init__(self, text="", password=False, maxlen=500, select=False):
        self.text = text
        self.cur = len(text)
        self.password = password
        self.maxlen = maxlen
        self.selected = bool(select and text)  # typing replaces pre-filled text

    def key(self, k):
        if self.selected:
            self.selected = False
            if is_char(k) or is_back(k) or k == curses.KEY_DC:
                self.text, self.cur = "", 0
                if not is_char(k):
                    return True
        t = self.text
        if is_char(k):
            if len(t) < self.maxlen:
                self.text = t[: self.cur] + k + t[self.cur:]
                self.cur += len(k)
            return True
        if is_back(k):
            if self.cur > 0:
                self.text = t[: self.cur - 1] + t[self.cur:]
                self.cur -= 1
            return True
        if k == curses.KEY_DC:
            self.text = t[: self.cur] + t[self.cur + 1:]
            return True
        if k == curses.KEY_LEFT:
            self.cur = max(0, self.cur - 1)
            return True
        if k == curses.KEY_RIGHT:
            self.cur = min(len(t), self.cur + 1)
            return True
        if k in (curses.KEY_HOME, ctrl("a")):
            self.cur = 0
            return True
        if k in (curses.KEY_END, ctrl("e")):
            self.cur = len(t)
            return True
        if k == ctrl("u"):
            self.text = t[self.cur:]
            self.cur = 0
            return True
        if k == ctrl("w"):
            i = self.cur
            while i > 0 and t[i - 1] == " ":
                i -= 1
            while i > 0 and t[i - 1] != " ":
                i -= 1
            self.text = t[:i] + t[self.cur:]
            self.cur = i
            return True
        return False

    def draw(self, c, y, x, w, attr, cur_attr, focused=True):
        shown = ("•" if GL.mode == "fancy" else "*") * len(self.text) if self.password else self.text
        start = max(0, self.cur - w + 1)
        seg = shown[start: start + w]
        c.put(y, x, seg.ljust(w), attr)
        if self.selected and focused:
            c.put(y, x, seg, cur_attr)
            return
        if focused:
            cx = self.cur - start
            ch = shown[self.cur] if self.cur < len(shown) else " "
            c.put(y, x + cx, ch, cur_attr)


class ListView:
    def __init__(self, items=None):
        self.items = items or []
        self.sel = 0
        self.top = 0
        self.page = 10

    def set(self, items, keep=True):
        self.items = items
        if not keep:
            self.sel = 0
            self.top = 0
        self.sel = max(0, min(self.sel, len(items) - 1))

    @property
    def current(self):
        if 0 <= self.sel < len(self.items):
            return self.items[self.sel]
        return None

    def key(self, k):
        n = len(self.items)
        if n == 0:
            return False
        if k in (curses.KEY_UP, "k"):
            self.sel = (self.sel - 1) % n
        elif k in (curses.KEY_DOWN, "j"):
            self.sel = (self.sel + 1) % n
        elif k == curses.KEY_PPAGE:
            self.sel = max(0, self.sel - self.page)
        elif k == curses.KEY_NPAGE:
            self.sel = min(n - 1, self.sel + self.page)
        elif k in (curses.KEY_HOME, "g"):
            self.sel = 0
        elif k in (curses.KEY_END, "G"):
            self.sel = n - 1
        else:
            return False
        return True

    def draw(self, c, y, x, h, w, render, scrollbar=True, attr_sb=0, clickable=True):
        """render(c, y, x, w, item, selected) draws one row. clickable=False for text that is only
        read (no rows to pick), so a click can't count as "click the selected row again"."""
        self.page = max(1, h - 1)
        n = len(self.items)
        if self.sel < self.top:
            self.top = self.sel
        if self.sel >= self.top + h:
            self.top = self.sel - h + 1
        self.top = max(0, min(self.top, max(0, n - h)))
        rw = w - 1 if (scrollbar and n > h) else w
        for i in range(h):
            idx = self.top + i
            if idx >= n:
                break
            render(c, y + i, x, rw, self.items[idx], idx == self.sel)
            if clickable:
                c.hit(y + i, x, 1, rw, ("list", self, idx))
        if scrollbar and n > h and h > 0:
            size = max(1, h * h // n)
            pos = (h - size) * self.top // max(1, n - h)
            for i in range(h):
                c.put(y + i, x + w - 1, GL.full if pos <= i < pos + size else GL.v, attr_sb)


def fmt_bytes(n, digits=1):
    n = float(n or 0)
    for unit in ("B", "K", "M", "G", "T"):
        if abs(n) < 1024 or unit == "T":
            return ("%.*f%s" % (digits if unit != "B" else 0, n, unit))
        n /= 1024.0


def fmt_dur(sec):
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    if d:
        return "%dd %dh %dm" % (d, h, m)
    if h:
        return "%dh %dm" % (h, m)
    return "%dm %ds" % (m, s)


def clamp(v, a, b):
    return max(a, min(b, v))


# --------------------------------------------------------------------------- app base
class App:
    """Base class for every PhotonOS app."""
    name = "App"
    icon = ("     ", "     ")
    cat = "Tools"
    desc = ""
    interval = 1.0          # seconds between ticks/redraws while focused
    hints = ()              # (key, label) pairs shown in the bottom bar
    capture_esc = False     # if True, Esc goes to the app instead of going home
    singleton = True

    def __init__(self, os_):
        self.os = os_
        self.A = os_.theme
        self.cfg = os_.cfg
        self.sys = os_.sys

    def tick(self):
        pass

    def draw(self, c):
        pass

    def key(self, k):
        return False

    def on_focus(self):
        pass

    def on_close(self):
        pass

    def title(self):
        return self.name

    # convenience helpers -------------------------------------------------
    def panel(self, c, y, x, h, w, title=None, focus=False):
        A = self.A
        c.box(y, x, h, w, A("acc") if focus else A("box"), title, A("title"))
        return c.sub(y + 1, x + 2, h - 2, w - 4)

    def kv(self, c, y, x, k, v, kw=12, vattr=None):
        c.put(y, x, k, self.A("dim"))
        c.put(y, x + kw, str(v), vattr if vattr is not None else self.A("norm"))

    def toast(self, msg, kind="info"):
        self.os.toast(msg, kind)
