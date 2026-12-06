"""The Linux console (the Pi's own screen): which symbols its font can show, and loading the saved font.

A console font only has 256 or 512 characters. Anything else is drawn as a stand-in (often #), so
PhotonOS asks the console which characters its font has and swaps missing symbols for look-alikes.
"""
import ctypes
import fcntl
import os
import shutil
import subprocess
import sys

CONSOLE_SETUP = "/etc/default/console-setup"
FONT_DIR = "/usr/share/consolefonts"
# The "Full" sets have the half blocks and shades PhotonOS draws, plus all Western European accents.
# (Uni2, Uni3 and the Lat sets don't have half blocks.)
CODESET = "FullCyrSlav"
GIO_UNIMAP = 0x4B66

# missing symbol -> look-alikes to try, best first (the last one is always plain ASCII)
FALLBACKS = {
    "▀": "▀█^", "▄": "▄█_", "▓": "▓▒█#", "▒": "▒░#", "░": "░▒:", "▌": "▌█|", "▐": "▐█|",
    "▁": "▁▂▃▄_", "▂": "▂▃▄_", "▃": "▃▄_", "▅": "▅▄█", "▆": "▆▇█▄", "▇": "▇█",
    "█": "█#", "▪": "▪■•·*", "■": "■█#", "□": "□▢[", "▢": "▢□[", "▣": "▣■█#", "▫": "▫·.",
    "●": "●•◆*", "○": "○◦o", "◎": "◎○o", "•": "•·*", "∙": "∙·•.", "·": "·.",
    "◆": "◆♦■*", "◇": "◇◊○o", "★": "★☆*", "☆": "☆*", "⚑": "⚑►>!",
    "✓": "✓√v", "✗": "✗×x", "╳": "╳×x",
    "▸": "▸►▶>", "►": "►▸▶>", "◂": "◂◄◀<", "◄": "◄◂◀<", "▲": "▲△^", "▼": "▼▽v", "△": "△▲^", "▽": "▽▼v",
    "→": "→>", "←": "←<", "↑": "↑^", "↓": "↓v", "↔": "↔-",
    "╭": "╭┌+", "╮": "╮┐+", "╰": "╰└+", "╯": "╯┘+", "┌": "┌+", "┐": "┐+", "└": "└+", "┘": "┘+",
    "─": "─-", "│": "│|", "├": "├+", "┤": "┤+", "┬": "┬+", "┴": "┴+", "┼": "┼+",
    "━": "━─═-", "┃": "┃│║|", "═": "═=", "║": "║|", "╱": "╱/", "╲": "╲\\", "‖": "‖║|",
    "♪": "♪♫*", "♫": "♫♪*", "♥": "♥*", "♣": "♣*", "♠": "♠*", "♦": "♦◆*",
    "…": "….", "°": "°o", "×": "×x", "÷": "÷/",
}


class _UniPair(ctypes.Structure):
    _fields_ = [("unicode", ctypes.c_ushort), ("fontpos", ctypes.c_ushort)]


class _UniMapDesc(ctypes.Structure):
    _fields_ = [("entry_ct", ctypes.c_ushort), ("entries", ctypes.POINTER(_UniPair))]


def on_console():
    return os.environ.get("TERM") == "linux"


def font_chars(fd=None):
    """Set of characters the console font can show, or None if this isn't a Linux console."""
    if fd is None:
        try:
            fd = sys.__stdout__.fileno()
        except (AttributeError, ValueError, OSError):
            return None
    try:
        size = 4096
        for _ in range(3):
            buf = (_UniPair * size)()
            desc = _UniMapDesc(size, ctypes.cast(buf, ctypes.POINTER(_UniPair)))
            try:
                fcntl.ioctl(fd, GIO_UNIMAP, desc)
            except OSError as e:
                if e.errno == 12 and desc.entry_ct > size:   # ENOMEM: tells us how many there are
                    size = desc.entry_ct
                    continue
                return None
            return {chr(buf[i].unicode) for i in range(desc.entry_ct) if buf[i].unicode < 0xFFFE}
    except Exception:
        return None
    return None


def build_map(have):
    """str.translate table swapping symbols the font lacks for ones it has."""
    if not have or len(have) < 64:
        return None
    table = {}
    for ch, options in FALLBACKS.items():
        if ch in have:
            continue
        for alt in options:
            if alt in have or ord(alt) < 128:
                table[ord(ch)] = alt
                break
    return table or None


def read_setup():
    vals = {}
    try:
        with open(CONSOLE_SETUP) as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return vals


def font_file(codeset, face, size):
    """/usr/share/consolefonts name for e.g. ("FullCyrSlav", "Terminus", "10x20")."""
    if not (codeset and face and size) or codeset.lower() == "guess":
        return None
    w, _, h = size.partition("x")
    name = h if w == "8" else "%sx%s" % (h, w)
    if not name:
        return None
    path = os.path.join(FONT_DIR, "%s-%s%s.psf.gz" % (codeset, face, name))
    return path if os.path.exists(path) else None


def load_saved_font():
    """Load the font chosen in /etc/default/console-setup onto this console. The console's owner can
    do this without sudo. A safety net for Pis whose boot doesn't apply it (the graphics driver can
    reset the font after console-setup has run)."""
    if not on_console() or not shutil.which("setfont"):
        return False
    v = read_setup()
    path = font_file(v.get("CODESET", ""), v.get("FONTFACE", ""), v.get("FONTSIZE", ""))
    if not path:
        return False
    try:
        return subprocess.call(["setfont", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=5) == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def setup_script(face, size):
    """Shell script (run with sudo) that saves the font in console-setup and applies it, now and at boot."""
    lines = ["f=%s" % CONSOLE_SETUP]
    for k, v in (("CODESET", CODESET), ("FONTFACE", face), ("FONTSIZE", size)):
        lines.append('if grep -q "^%s=" "$f"; then sed -i \'s/^%s=.*/%s="%s"/\' "$f"; '
                     'else echo \'%s="%s"\' >> "$f"; fi' % (k, k, k, v, k, v))
    # --save updates the cached copy that boot actually loads (without it the old font comes back)
    lines.append("setupcon --force --save || setupcon --save")
    return "; ".join(lines)
