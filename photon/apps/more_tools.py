"""More productivity apps: Hex View, Bases, Encoder, Regex, Journal, Habits, Budget, Contacts,
Countdown, Flashcards, Morse, Dice, Char Table, Colors."""
import base64
import bisect
import binascii
import calendar
import curses
import datetime
import hashlib
import math
import os
import random
import re
import textwrap
import time
import unicodedata
import urllib.parse

from ..core import (GL, ROLES, THEMES, App, LineEdit, ListView, big_width, data_path, draw_big,
                    fmt_bytes, is_back, is_char, is_enter, load_json, save_json)
from .system import FilterMixin, bg

DAY = datetime.timedelta(days=1)


def _today():
    return datetime.date.today()


def _wrap(text, w):
    out = []
    for para in str(text).split("\n"):
        out.extend(textwrap.wrap(para, max(1, w)) or [""])
    return out


def _parse_date(s):
    try:
        return datetime.datetime.strptime(s.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


def _clip(s, w):
    s = str(s)
    if w <= 0:
        return ""
    if len(s) <= w:
        return s
    return s[: max(0, w - 1)] + GL.ell[:1]


def _row_attr(A, sel, role="norm"):
    return A("sel") if sel else A(role)


# =========================================================================== Hex View
class HexView(App):
    name = "Hex View"
    icon = ("0F A3", "7C 1E")
    cat = "Tools"
    desc = "Browse any file as hex + ASCII, goto and search"
    interval = 1.0
    hints = (("o", "Open"), ("Up/Down", "Scroll"), ("PgUp/PgDn", "Page"), ("g", "Goto"),
             ("/", "Search"), ("n", "Next"), ("r", "Reload"))

    def __init__(self, os_, path=None):
        super().__init__(os_)
        self.path = None
        self.size = 0
        self.top = 0
        self.bpr = 16
        self.rows = 16
        self.cache = (None, b"")
        self.match = None          # (offset, length)
        self.needle = b""
        self.needle_txt = ""
        self.searching = False
        self.result = None
        if path:
            self.open(path)

    def open(self, path):
        path = os.path.abspath(os.path.expanduser(path))
        if os.path.isdir(path):
            self.toast("That is a folder - pick a file", "warn")
            return False
        try:
            size = os.path.getsize(path)
            with open(path, "rb") as f:
                f.read(1)
        except OSError as e:
            self.toast(str(e)[:60], "err")
            return False
        self.path, self.size, self.top, self.match = path, size, 0, None
        self.cache = (None, b"")
        return True

    def title(self):
        return "Hex View " + (os.path.basename(self.path) if self.path else "")

    def read(self, off, n):
        key = (self.path, off, n, self.size)
        if self.cache[0] == key:
            return self.cache[1]
        try:
            with open(self.path, "rb") as f:
                f.seek(off)
                data = f.read(n)
        except OSError:
            data = b""
        self.cache = (key, data)
        return data

    def max_top(self):
        if self.size <= 0:
            return 0
        last_row = (self.size - 1) // self.bpr
        return max(0, (last_row - self.rows + 1) * self.bpr)

    def goto(self, off, center=True):
        off = max(0, min(off, max(0, self.size - 1)))
        row = off // self.bpr
        if center:
            row -= self.rows // 3
        self.top = max(0, min(row * self.bpr, self.max_top()))

    @staticmethod
    def parse_needle(s):
        t = s.strip()
        low = t.lower()
        hexpart = None
        if low.startswith("hex:"):
            hexpart = t[4:]
        elif low.startswith("0x") and len(t) > 2:
            hexpart = t[2:]
        if hexpart is not None:
            try:
                return bytes.fromhex(hexpart.replace(" ", "").replace(":", ""))
            except ValueError:
                return None
        return s.encode("utf-8")

    def start_search(self, start):
        if not self.needle or self.searching or not self.path:
            return
        self.searching = True
        bg(self._search, self.path, self.needle, start, self.size)

    def _search(self, path, needle, start, size):
        found, wrapped = -1, False
        chunk_size = 1 << 20
        try:
            with open(path, "rb") as f:
                for phase in (0, 1):
                    pos = start if phase == 0 else 0
                    end = size if phase == 0 else min(size, start + len(needle))
                    f.seek(pos)
                    tail = b""
                    while pos < end:
                        chunk = f.read(min(chunk_size, end - pos))
                        if not chunk:
                            break
                        buf = tail + chunk
                        i = buf.find(needle)
                        if i >= 0:
                            found = pos - len(tail) + i
                            break
                        pos += len(chunk)
                        keep = len(needle) - 1
                        tail = buf[-keep:] if keep > 0 else b""
                    if found >= 0:
                        wrapped = phase == 1
                        break
        except OSError as e:
            self.result = ("err", str(e))
            self.searching = False
            return
        self.result = ("found", found, wrapped) if found >= 0 else ("none",)
        self.searching = False

    def tick(self):
        if self.result is not None:
            r, self.result = self.result, None
            if r[0] == "found":
                self.match = (r[1], len(self.needle))
                self.goto(r[1])
                self.toast("Found at 0x%X%s" % (r[1], " (wrapped)" if r[2] else ""), "ok")
            elif r[0] == "none":
                self.match = None
                self.toast("Not found: " + self.needle_txt[:40], "warn")
            else:
                self.toast(r[1][:60], "err")
            return True
        return self.searching

    def ask_open(self):
        p = self.os.prompt("Open file", self.path or os.path.expanduser("~") + "/",
                           hint="Full path to any file (it is read lazily)")
        if p:
            self.open(p)

    def key(self, k):
        if k == "o" or (is_enter(k) and not self.path):
            self.ask_open()
            return True
        if not self.path:
            return False
        page = max(1, self.rows - 1) * self.bpr
        if k in (curses.KEY_UP, "k"):
            self.top = max(0, self.top - self.bpr)
        elif k in (curses.KEY_DOWN, "j"):
            self.top = min(self.max_top(), self.top + self.bpr)
        elif k == curses.KEY_PPAGE:
            self.top = max(0, self.top - page)
        elif k in (curses.KEY_NPAGE, " "):
            self.top = min(self.max_top(), self.top + page)
        elif k in (curses.KEY_HOME, "Home"):
            self.top = 0
        elif k in (curses.KEY_END, "G"):
            self.top = self.max_top()
        elif k == "g":
            s = self.os.prompt("Go to offset", hint="e.g. 4096, 0x1F00, 50%, +256, end")
            if s:
                off = self.parse_offset(s)
                if off is None:
                    self.toast("Not an offset: " + s, "warn")
                else:
                    self.goto(off, center=False)
        elif k == "/":
            s = self.os.prompt("Search", self.needle_txt,
                               hint="Text, or hex bytes like  hex:DE AD BE EF  or  0x7F454C46")
            if s:
                nd = self.parse_needle(s)
                if not nd:
                    self.toast("Could not read those hex bytes", "warn")
                else:
                    self.needle, self.needle_txt = nd, s
                    start = (self.match[0] + 1) if self.match else self.top
                    self.start_search(min(start, self.size))
        elif k == "n":
            if not self.needle:
                self.toast("Press / to search first", "info")
            else:
                start = (self.match[0] + 1) if self.match else self.top
                self.start_search(min(start, self.size))
        elif k == "r":
            self.open(self.path)
        else:
            return False
        return True

    def parse_offset(self, s):
        s = s.strip().lower().replace("_", "")
        try:
            if s in ("end", "$"):
                return max(0, self.size - 1)
            if s.endswith("%"):
                return int(self.size * float(s[:-1]) / 100)
            rel = 0
            if s[:1] in "+-":
                rel = 1 if s[0] == "+" else -1
                s = s[1:].strip()
            v = int(s, 16) if s.startswith("0x") else int(s)
            return self.top + rel * v if rel else v
        except ValueError:
            return None

    def draw(self, c):
        A = self.A
        if not self.path:
            p = self.panel(c, 0, 0, c.h, c.w, "Hex View", True)
            p.put(1, 0, "No file open.", A("hi"))
            p.put(3, 0, "Press o (or Enter) to open a file.", A("acc"))
            p.put(4, 0, "Big files are fine - only the visible bytes are read.", A("dim"))
            p.put(6, 0, "Then: Up/Down scroll, PgUp/PgDn page, g goto, / search, n next.", A("dim"))
            p.hit(3, 0, 1, 34, ("key", "o"))
            return
        if c.h < 3 or c.w < 20:
            return
        self.bpr = 16 if c.w >= 80 else 8
        offw = max(8, len("%x" % max(0, self.size)))
        self.rows = max(1, c.h - 2)
        self.top -= self.top % self.bpr
        self.top = max(0, min(self.top, self.max_top()))
        pct = 100.0 * (self.top + self.rows * self.bpr) / self.size if self.size else 100.0
        c.put(0, 0, (" " + self.path).ljust(c.w), A("bar"))
        c.right(0, " %s  %d%% " % (fmt_bytes(self.size), min(100, int(pct))), A("barhi"))
        data = self.read(self.top, self.rows * self.bpr)
        half = self.bpr // 2
        hx = offw + 2
        ax = hx + self.bpr * 3 + 1 + 1
        m0, m1 = (self.match[0], self.match[0] + self.match[1]) if self.match else (-1, -1)
        for r in range(self.rows):
            row = data[r * self.bpr:(r + 1) * self.bpr]
            if not row:
                if r == 0:
                    c.put(1, 0, "(empty file)", A("dim"))
                break
            base = self.top + r * self.bpr
            y = 1 + r
            c.put(y, 0, ("%0*x" % (offw, base)), A("acc"))
            hexs = ""
            for i, b in enumerate(row):
                hexs += ("%02x " % b) + (" " if i == half - 1 else "")
            c.put(y, hx, hexs, A("norm"))
            asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
            c.put(y, ax - 1, GL.v, A("box"))
            c.put(y, ax, asc, A("norm"))
            c.put(y, ax + len(row), GL.v, A("box"))
            for i, b in enumerate(row):
                off = base + i
                xx = hx + i * 3 + (1 if i >= half else 0)
                if m0 <= off < m1:
                    c.put(y, xx, "%02x" % b, A("sel"))
                    c.put(y, ax + i, asc[i], A("sel"))
                elif b == 0:
                    c.put(y, xx, "00", A("dim"))
                elif not 32 <= b < 127:
                    c.put(y, ax + i, ".", A("dim"))
        foot = " top 0x%X (%d)" % (self.top, self.top)
        if self.searching:
            foot += "   searching for %s..." % self.needle_txt[:30]
        elif self.match:
            foot += "   match at 0x%X  (n = next)" % self.match[0]
        c.put(c.h - 1, 0, foot.ljust(c.w), A("bar"))


# =========================================================================== Bases
class Bases(App):
    name = "Bases"
    icon = ("0x 0b", "10 0o")
    cat = "Tools"
    desc = "Number base converter with a clickable bit grid"
    interval = 1.0
    hints = (("type", "Number"), ("Tab", "Input base"), ("Up/Down", "+1/-1"), ("w", "Bit width"),
             ("Click bit", "Toggle"))
    BASES = [("dec", 10), ("hex", 16), ("oct", 8), ("bin", 2)]
    WIDTHS = [8, 16, 32, 64]
    ALLOWED = set("0123456789abcdefABCDEFxXoO_- +")

    def __init__(self, os_):
        super().__init__(os_)
        self.ed = LineEdit("255", maxlen=80)
        self.ib = 0
        self.wi = 2

    def parse(self):
        s = self.ed.text.strip().replace("_", "").replace(" ", "").lower()
        if not s:
            return None
        neg = s.startswith("-")
        s = s.lstrip("+-")
        if not s:
            return None
        base = self.BASES[self.ib][1]
        v = None
        pre = {"x": 16, "b": 2, "o": 8}.get(s[1:2].lower())
        # a prefix only counts when it can't be digits of the input base (in hex, 0b11 is a number)
        if s[:1] == "0" and pre and len(s) > 2 and (pre == base or s[1].lower() not in "0123456789abcdef"[:base]):
            try:
                v = int(s[2:], pre)
            except ValueError:
                v = None
        if v is None:
            try:
                v = int(s, base)
            except ValueError:
                return None
        return -v if neg else v

    def fmt(self, v):
        base = self.BASES[self.ib][1]
        sign = "-" if v < 0 else ""
        a = abs(v)
        if base == 10:
            return str(v)
        if base == 16:
            return sign + "%X" % a
        if base == 8:
            return sign + "%o" % a
        return sign + bin(a)[2:]

    def set_value(self, v):
        self.ed = LineEdit(self.fmt(v), maxlen=80)

    def toggle_bit(self, i):
        v = self.parse() or 0
        bits = self.WIDTHS[self.wi]
        self.set_value((v & ((1 << bits) - 1)) ^ (1 << i))

    def key(self, k):
        if k == 9:
            v = self.parse()
            self.ib = (self.ib + 1) % len(self.BASES)
            if v is not None:
                self.set_value(v)
        elif k == curses.KEY_BTAB:
            v = self.parse()
            self.ib = (self.ib - 1) % len(self.BASES)
            if v is not None:
                self.set_value(v)
        elif k in (curses.KEY_UP, curses.KEY_DOWN):
            self.set_value((self.parse() or 0) + (1 if k == curses.KEY_UP else -1))
        elif k in ("w", "W"):
            self.wi = (self.wi + 1) % len(self.WIDTHS)
        elif is_char(k) and k not in self.ALLOWED:
            return False
        else:
            return self.ed.key(k)
        return True

    def draw(self, c):
        A = self.A
        p = self.panel(c, 0, 0, c.h, c.w, "Bases", True)
        x = 0
        p.put(0, 0, "Input", A("dim"))
        for i, (nm, _b) in enumerate(self.BASES):
            p.put(0, 7 + x, " %s " % nm, A("sel") if i == self.ib else A("dim"))
            p.hit(0, 7 + x, 1, len(nm) + 2, ("call", lambda i=i: self._set_ib(i)))
            x += len(nm) + 3
        p.put(0, 7 + x + 1, "(0x 0b 0o prefixes work too)", A("dim"))
        self.ed.draw(p, 1, 0, max(1, min(60, p.w)), A("input"), A("sel"))
        v = self.parse()
        if v is None:
            if self.ed.text.strip():
                p.put(3, 0, "That's not a valid %s number." % self.BASES[self.ib][0], A("warn"))
            else:
                p.put(3, 0, "Type a number, e.g. 255, 0xff, 0b1010 or -42.", A("dim"))
            p.put(4, 0, "Tab changes the input base; Up/Down adds or subtracts 1.", A("dim"))
            return
        bits = self.WIDTHS[self.wi]
        mask = (1 << bits) - 1
        u = v & mask
        signed = u - (1 << bits) if u >> (bits - 1) else u
        sign = "-" if v < 0 else ""
        a = abs(v)
        bstr = bin(a)[2:]
        bgroup = " ".join(bstr[max(0, i - 4):i] for i in range(len(bstr), 0, -4)[::-1])
        rows = [
            ("Decimal", "{:,}".format(v).replace(",", " ")),
            ("Hex", sign + "0x%X" % a),
            ("Octal", sign + "0o%o" % a),
            ("Binary", sign + bgroup),
            ("Unsigned %d" % bits, str(u)),
            ("Signed %d" % bits, str(signed)),
            ("Hex %d-bit" % bits, "0x%0*X" % (bits // 4, u)),
        ]
        if 32 <= v < 0x110000 and v != 127:
            try:
                ch = chr(v)
                nm = unicodedata.name(ch, "")
                rows.append(("Character", "%s  %s" % (ch if ch.isprintable() else "?", nm.title())))
            except ValueError:
                pass
        y = 3
        for lbl, val in rows:
            if y >= p.h:
                break
            self.kv(p, y, 0, lbl, _clip(val, p.w - 13), kw=13, vattr=A("hi") if lbl == "Decimal" else None)
            y += 1
        if not (-(1 << (bits - 1)) <= v <= mask):
            p.put(y, 0, "Note: value does not fit in %d bits (press w to widen)" % bits, A("warn"))
        y += 2
        per_row = 32 if bits > 32 else bits
        need = per_row * 2 + (per_row // 4 - 1)
        cellw = 2 if p.w >= need else 1
        for r in range(0, bits, per_row):
            if y + 1 >= p.h:
                break
            hi = bits - 1 - r
            xx = 0
            for j in range(per_row):
                bit = hi - j
                if j and j % 4 == 0:
                    xx += 1
                if j % 4 == 0 and cellw == 2:
                    p.put(y, xx, str(bit), A("dim"))
                on = (u >> bit) & 1
                p.put(y + 1, xx, ("1" if on else "0").ljust(cellw), A("sel") if on else A("box"))
                p.hit(y + 1, xx, 1, cellw, ("call", lambda b=bit: self.toggle_bit(b)))
                xx += cellw
            y += 3

    def _set_ib(self, i):
        v = self.parse()
        self.ib = i
        if v is not None:
            self.set_value(v)


# =========================================================================== Encoder
def _rot13(s):
    out = []
    for ch in s:
        o = ord(ch)
        if 65 <= o <= 90:
            out.append(chr((o - 65 + 13) % 26 + 65))
        elif 97 <= o <= 122:
            out.append(chr((o - 97 + 13) % 26 + 97))
        else:
            out.append(ch)
    return "".join(out)


def _bytes_text(b):
    try:
        s = b.decode("utf-8")
        if all(ch.isprintable() or ch in "\n\t" for ch in s):
            return s
    except UnicodeDecodeError:
        pass
    return "(binary) " + b.hex()


class Encoder(App):
    name = "Encoder"
    icon = ("b64 %", "#  13")
    cat = "Tools"
    desc = "Base64, URL, hex, ROT13 and hashes as you type"
    interval = 1.0
    hints = (("type", "Text"), ("Tab", "Select output"), ("w", "Write to file"), ("u", "Use as input"))
    OUTS = ["Base64", "Base64 decode", "URL encode", "URL decode", "Hex", "Hex decode", "ROT13",
            "Binary", "MD5", "SHA1", "SHA256"]

    def __init__(self, os_):
        super().__init__(os_)
        self.ed = LineEdit("Hello, Raspberry Pi!", maxlen=4000)
        self.sel = -1
        self._key = None
        self.vals = []
        self.compute()

    def compute(self):
        t = self.ed.text
        if t == self._key:
            return
        self._key = t
        b = t.encode("utf-8")
        vals = []
        for nm in self.OUTS:
            try:
                if nm == "Base64":
                    v = base64.b64encode(b).decode()
                elif nm == "Base64 decode":
                    s = "".join(t.split())
                    if not s:
                        v = ""
                    else:
                        s += "=" * (-len(s) % 4)
                        try:
                            v = _bytes_text(base64.b64decode(s, altchars=b"-_" if ("-" in s or "_" in s) else None,
                                                             validate=True))
                        except (binascii.Error, ValueError):
                            v = None
                elif nm == "URL encode":
                    v = urllib.parse.quote(t, safe="")
                elif nm == "URL decode":
                    v = urllib.parse.unquote_plus(t)
                    v = "".join(ch if ch.isprintable() or ch in "\n\t" else "?" for ch in v)
                elif nm == "Hex":
                    v = b.hex()
                elif nm == "Hex decode":
                    try:
                        v = _bytes_text(bytes.fromhex(t.replace("0x", "").replace(":", "")))
                    except ValueError:
                        v = None
                elif nm == "ROT13":
                    v = _rot13(t)
                elif nm == "Binary":
                    v = " ".join("{:08b}".format(x) for x in b[:256]) + (" ..." if len(b) > 256 else "")
                else:
                    v = hashlib.new(nm.lower(), b).hexdigest()
            except Exception:
                v = None
            vals.append(v)
        self.vals = vals

    def write_selected(self):
        if self.sel < 0:
            return
        v = self.vals[self.sel]
        if v is None:
            self.toast("Nothing to write - that output is not valid", "warn")
            return
        slug = self.OUTS[self.sel].lower().replace(" ", "-")
        path = data_path("encoder", "%s-%s.txt" % (slug, time.strftime("%Y%m%d-%H%M%S")))
        try:
            with open(path, "w") as f:
                f.write(v + "\n")
            self.toast("Saved " + path, "ok")
        except OSError as e:
            self.toast(str(e)[:60], "err")

    def key(self, k):
        n = len(self.OUTS)
        if k == 9:
            self.sel = self.sel + 1 if self.sel < n - 1 else -1
        elif k == curses.KEY_BTAB:
            self.sel = self.sel - 1 if self.sel >= 0 else n - 1
        elif k == curses.KEY_DOWN:
            self.sel = min(n - 1, self.sel + 1)
        elif k == curses.KEY_UP:
            self.sel = max(-1, self.sel - 1)
        elif self.sel >= 0 and k == "w":
            self.write_selected()
        elif self.sel >= 0 and (k == "u" or is_enter(k)):
            v = self.vals[self.sel]
            if v is None or v.startswith("(binary)"):
                self.toast("That output can't be used as text", "warn")
            else:
                self.ed = LineEdit(v.replace("\n", " ").replace("\t", " ")[:4000], maxlen=4000)
                self.sel = -1
                self.compute()
        elif is_char(k) or is_back(k) or k in (curses.KEY_LEFT, curses.KEY_RIGHT, curses.KEY_DC,
                                                 curses.KEY_HOME, curses.KEY_END):
            self.sel = -1
            r = self.ed.key(k)
            self.compute()
            return r
        else:
            r = self.ed.key(k)
            self.compute()
            return r
        return True

    def draw(self, c):
        A = self.A
        p = self.panel(c, 0, 0, c.h, c.w, "Encoder", True)
        p.put(0, 0, "Input", A("acc") if self.sel < 0 else A("dim"))
        p.right(0, "%d chars, %d bytes" % (len(self.ed.text), len(self.ed.text.encode("utf-8"))), A("dim"))
        self.ed.draw(p, 1, 0, p.w, A("input"), A("sel"), self.sel < 0)
        p.hit(1, 0, 1, p.w, ("call", lambda: setattr(self, "sel", -1)))
        if not self.ed.text:
            p.put(3, 0, "Type some text above - every output updates live.", A("dim"))
        lw = 15
        n = len(self.OUTS)
        y0 = 3
        for i, nm in enumerate(self.OUTS):
            y = y0 + i
            if y >= p.h:
                break
            v = self.vals[i] if i < len(self.vals) else None
            sel = i == self.sel
            p.put(y, 0, (" %s" % nm).ljust(lw), A("sel") if sel else A("acc"))
            if v is None:
                p.put(y, lw + 1, "(not valid input)", A("dim"))
            else:
                p.put(y, lw + 1, _clip(v.replace("\n", " "), p.w - lw - 1), A("hi") if sel else A("norm"))
            p.hit(y, 0, 1, p.w, ("call", lambda i=i: setattr(self, "sel", i)))
        y = y0 + n + 1
        if y < p.h - 1:
            if self.sel >= 0:
                v = self.vals[self.sel]
                p.hline(y, 0, p.w, A("box"))
                p.put(y, 2, " %s  (w write, u use as input) " % self.OUTS[self.sel], A("title"))
                lines = _wrap(v if v is not None else "(not valid input)", p.w)
                for j, line in enumerate(lines[: max(0, p.h - y - 1)]):
                    p.put(y + 1 + j, 0, line, A("norm"))
            else:
                p.put(y, 0, "Tab selects an output to see it in full or save it.", A("dim"))


# =========================================================================== Regex
class Regex(App):
    name = "Regex"
    icon = ("/a.+/", "[0-9]")
    cat = "Tools"
    desc = "Test regular expressions with live highlighting"
    interval = 1.0
    hints = (("type", "Pattern"), ("Tab", "Pattern/Text"), ("i m s x", "Flags (text)"),
             ("a", "Add line"), ("Enter", "Edit line"), ("d", "Delete line"))
    FLAGS = [("i", re.IGNORECASE, "ignore case"), ("m", re.MULTILINE, "multi-line"),
             ("s", re.DOTALL, "dot-all"), ("x", re.VERBOSE, "verbose")]
    SAMPLE = ["Contact: pi@raspberrypi.local or admin@example.com",
              "Phones: 555-0134, 555-0199 and 555-0100",
              "Date: 2026-12-06  CPU temp: 48.3C",
              "The quick brown fox jumps over the lazy dog"]

    def __init__(self, os_):
        super().__init__(os_)
        d = load_json("regex.json", {})
        self.pat = LineEdit(d.get("pattern", r"(\d{3})-(\d{4})"), maxlen=500)
        self.lines = list(d.get("lines") or self.SAMPLE)
        self.flags = set(d.get("flags", []))
        self.focus = "pat"
        self.lv = ListView(self.lines)
        self.mtop = 0
        self.err = None
        self.matches = []
        self.hl = {}
        self._key = None
        self._dirty_at = 0
        self.compute()

    def save(self):
        save_json("regex.json", {"pattern": self.pat.text, "lines": self.lines, "flags": sorted(self.flags)})
        self._dirty_at = 0

    def on_close(self):
        self.save()

    def tick(self):
        if self._dirty_at and time.time() - self._dirty_at > 1.5:
            self.save()
        return False

    def compute(self):
        key = (self.pat.text, tuple(self.lines), tuple(sorted(self.flags)))
        if key == self._key:
            return
        self._key = key
        self.err, self.matches, self.hl = None, [], {}
        p = self.pat.text
        if not p:
            return
        fl = 0
        for ch, f, _d in self.FLAGS:
            if ch in self.flags:
                fl |= f
        try:
            rx = re.compile(p, fl)
        except re.error as e:
            msg = str(e.msg) if hasattr(e, "msg") else str(e)
            self.err = (msg, getattr(e, "pos", None))
            return
        text = "\n".join(self.lines)[:20000]
        starts = []
        pos = 0
        for ln in self.lines:
            starts.append(pos)
            pos += len(ln) + 1
        found, err = _find_matches(rx, text)
        if err:
            self.err = (err, None)
            return
        for spans, groups in found:
            m = _Match(rx, spans, groups)
            if True:
                idx = len(self.matches)
                self.matches.append(m)
                a, b = m.span()
                if b > a:
                    li = bisect.bisect_right(starts, a) - 1
                    while li < len(self.lines) and starts[li] < b:
                        s0 = max(a, starts[li]) - starts[li]
                        s1 = min(b, starts[li] + len(self.lines[li])) - starts[li]
                        if s1 > s0:
                            self.hl.setdefault(li, []).append((s0, s1, idx))
                        li += 1

    def changed(self):
        self.compute()
        self._dirty_at = time.time()

    def toggle_flag(self, ch):
        if ch in self.flags:
            self.flags.discard(ch)
        else:
            self.flags.add(ch)
        self.changed()

    def key(self, k):
        if k in (9, curses.KEY_BTAB):
            self.focus = "text" if self.focus == "pat" else "pat"
            return True
        if self.focus == "pat":
            if k in (curses.KEY_UP, curses.KEY_DOWN):
                return self.lv.key(k)
            r = self.pat.key(k)
            if r:
                self.changed()
            return r
        i = self.lv.sel
        if is_char(k) and k in "imsx":
            self.toggle_flag(k)
        elif k == "a":
            t = self.os.prompt("Add a test line")
            if t is not None:
                ins = i + 1 if self.lines else 0
                self.lines.insert(ins, t)
                self.lv.set(self.lines)
                self.lv.sel = ins
                self.changed()
        elif (is_enter(k) or k == "e") and self.lines:
            t = self.os.prompt("Edit line %d" % (i + 1), self.lines[i])
            if t is not None:
                self.lines[i] = t
                self.changed()
        elif k in ("d", curses.KEY_DC) and self.lines:
            self.lines.pop(i)
            self.lv.set(self.lines)
            self.changed()
        elif k == "C":
            if self.os.confirm("Replace test text with the sample?"):
                self.lines[:] = list(self.SAMPLE)
                self.lv.set(self.lines, keep=False)
                self.changed()
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        pf = self.focus == "pat"
        c.put(0, 0, " Pattern ", A("sel") if pf else A("dim"))
        c.hit(0, 0, 1, 9, ("call", lambda: setattr(self, "focus", "pat")))
        self.pat.draw(c, 0, 10, max(1, c.w - 10), A("input"), A("sel"), pf)
        x = 0
        for ch, _f, d in self.FLAGS:
            on = ch in self.flags
            lab = "[%s] %s " % (GL.check if on else " ", "%s %s" % (ch, d))
            c.put(1, x, lab, A("acc") if on else A("dim"))
            c.hit(1, x, 1, len(lab), ("call", lambda ch=ch: self.toggle_flag(ch)))
            x += len(lab) + 1
        if self.err:
            msg, pos = self.err
            c.right(1, " pattern error ", A("err"))
            c.put(2, 0, " " + _clip("Oops: %s%s" % (msg, " (at position %d)" % pos if pos is not None else ""),
                                     c.w - 1), A("err"))
        elif not self.pat.text:
            c.put(2, 0, " Type a regular expression above, e.g.  \\d+  or  (\\w+)@(\\w+)", A("dim"))
        else:
            n = len(self.matches)
            c.right(1, " %d match%s " % (n, "" if n == 1 else "es"), A("ok") if n else A("warn"))
        tw = c.w if c.w < 60 else c.w * 3 // 5
        tp = self.panel(c, 3, 0, c.h - 3, tw, "Test text (%d lines)" % len(self.lines), not pf)
        if not self.lines:
            tp.put(0, 0, "No test text. Tab here, then press a to add a line.", A("dim"))
        numw = len(str(len(self.lines))) + 1

        self.lv.page = max(1, tp.h - 1)
        if self.lv.sel < self.lv.top:
            self.lv.top = self.lv.sel
        if self.lv.sel >= self.lv.top + tp.h:
            self.lv.top = self.lv.sel - tp.h + 1
        self.lv.top = max(0, min(self.lv.top, max(0, len(self.lines) - tp.h)))
        for r in range(tp.h):
            li = self.lv.top + r
            if li >= len(self.lines):
                break
            line = self.lines[li]
            sel = li == self.lv.sel and not pf
            tp.put(r, 0, ("%*d" % (numw - 1, li + 1)), A("acc") if sel else A("dim"))
            tx = numw + 1
            tp.put(r, tx - 1, GL.arrow if sel else " ", A("acc"))
            tp.put(r, tx, line.expandtabs(4), A("hi") if sel else A("norm"))
            for (s0, s1, idx) in self.hl.get(li, []):
                tp.put(r, tx + s0, line[s0:s1], A("sel") if idx % 2 == 0 else A("selbar"))
            tp.hit(r, 0, 1, tp.w, ("list", self.lv, li))
        if tw >= c.w:
            return
        mp = self.panel(c, 3, tw, c.h - 3, c.w - tw, "Matches")
        if self.err:
            mp.put(0, 0, "Fix the pattern to see matches.", A("dim"))
            return
        if not self.matches:
            mp.put(0, 0, "No matches." if self.pat.text else "Waiting for a pattern.", A("dim"))
            return
        y = 0
        names = {}
        rx = self.matches[0].re
        for nm, gi in rx.groupindex.items():
            names[gi] = nm
        for mi, m in enumerate(self.matches):
            if y >= mp.h:
                break
            mp.put(y, 0, "#%d" % (mi + 1), A("acc"))
            mp.put(y, 5, _clip(repr(m.group(0))[1:-1] or "(empty)", mp.w - 5), A("hi"))
            y += 1
            for gi in range(1, (rx.groups or 0) + 1):
                if y >= mp.h:
                    break
                g = m.group(gi)
                lab = names.get(gi, str(gi))
                mp.put(y, 2, _clip(lab, 8) + ":", A("dim"))
                mp.put(y, 4 + min(8, len(lab)), _clip("-" if g is None else repr(g)[1:-1], mp.w - 12), A("acc2"))
                y += 1


class _Match:
    """A finished regex match (found in a child process), with the bits the tester shows."""
    def __init__(self, rx, spans, groups):
        self.re, self._span, self._groups = rx, spans, groups

    def span(self):
        return self._span

    def group(self, i=0):
        return self._groups[i]


def _find_matches(rx, text, limit=500, timeout=0.5):
    """Run the regex in a child process, so a pattern that takes forever ("catastrophic
    backtracking", e.g. (a+)+$) can be stopped instead of freezing PhotonOS."""
    import pickle
    import select
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:                                  # child: match, send results, quit
        try:
            os.close(r)
            out = []
            try:
                for m in rx.finditer(text):
                    out.append((m.span(), [m.group(i) for i in range((rx.groups or 0) + 1)]))
                    if len(out) >= limit:
                        break
                data = pickle.dumps((out, None))
            except Exception as e:                # e.g. recursion limits
                data = pickle.dumps(([], str(e)))
            with os.fdopen(w, "wb") as f:
                f.write(data)
        finally:
            os._exit(0)
    os.close(w)
    buf = b""
    end = time.time() + timeout
    try:
        while True:
            left = end - time.time()
            if left <= 0 or not select.select([r], [], [], left)[0]:
                os.kill(pid, 9)
                return [], "pattern too slow (it backtracks too much)"
            chunk = os.read(r, 65536)
            if not chunk:
                break
            buf += chunk
    finally:
        os.close(r)
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
    try:
        return pickle.loads(buf)
    except Exception:
        return [], "couldn't run the pattern"


# =========================================================================== Journal
class Journal(App):
    name = "Journal"
    icon = ("┌───┐", "│ ~~│")
    cat = "Tools"
    desc = "A private diary: one page per day, searchable"
    interval = 1.0
    hints = (("Enter", "Write today"), ("a", "Add to day"), ("e", "Edit"), ("d", "Delete"),
             ("/", "Search"), ("t", "Today"), ("Up/Down", "Days"))

    def __init__(self, os_):
        super().__init__(os_)
        self.data = load_json("journal.json", {})
        if not isinstance(self.data, dict):
            self.data = {}
        self.query = ""
        self.lv = ListView()
        self.vtop = 0
        self.refresh()

    def save(self):
        save_json("journal.json", self.data)

    def refresh(self, select=None):
        days = sorted((d for d, v in self.data.items() if v), reverse=True)
        if self.query:
            q = self.query.lower()
            days = [d for d in days if any(q in e.get("text", "").lower() for e in self.data[d])]
        cur = select or self.lv.current
        self.lv.set(days)
        if cur in days:
            self.lv.sel = days.index(cur)

    def write(self, day):
        lines = []
        for n in range(1, 31):
            t = self.os.prompt("%s - line %d" % (day, n), hint="Empty line (or Esc) when you are done")
            if not t:
                break
            lines.append(t)
        if lines:
            self.data.setdefault(day, []).append({"t": time.strftime("%H:%M") if day == _today().isoformat() else "",
                                                 "text": "\n".join(lines)})
            self.save()
            self.query = ""
            self.refresh(select=day)
            self.vtop = 10 ** 6
            self.toast("Saved to journal", "ok")

    def key(self, k):
        day = self.lv.current
        if is_enter(k):
            self.write(_today().isoformat())
        elif k == "a":
            self.write(day or _today().isoformat())
        elif k == "t":
            t = _today().isoformat()
            if t in self.lv.items:
                self.lv.sel = self.lv.items.index(t)
            else:
                self.toast("Nothing written today yet - press Enter", "info")
        elif k == "e" and day:
            ents = self.data.get(day, [])
            i = 0 if len(ents) == 1 else self.os.choose("Edit which entry?",
                                                        [_clip(e["text"].replace("\n", " / "), 50) for e in ents])
            if i is not None:
                t = self.os.prompt("Edit entry (use ' / ' for new lines)", ents[i]["text"].replace("\n", " / "))
                if t is not None:
                    if t.strip():
                        ents[i]["text"] = t.replace(" / ", "\n")
                    else:
                        ents.pop(i)
                    self.save()
                    self.refresh()
        elif k in ("d", curses.KEY_DC) and day:
            ents = self.data.get(day, [])
            opts = ["Whole day (%d entr%s)" % (len(ents), "y" if len(ents) == 1 else "ies")] + \
                   [_clip(e["text"].replace("\n", " / "), 50) for e in ents]
            i = self.os.choose("Delete from %s" % day, opts)
            if i is not None and self.os.confirm("Delete %s?" % ("the whole day" if i == 0 else "that entry"),
                                                 danger=True):
                if i == 0:
                    self.data.pop(day, None)
                else:
                    ents.pop(i - 1)
                self.save()
                self.refresh()
        elif k == "/":
            q = self.os.prompt("Search journal", self.query, hint="Leave empty to show every day")
            if q is not None:
                self.query = q.strip()
                self.refresh()
                if self.query and not self.lv.items:
                    self.toast("No entries mention '%s'" % self.query, "warn")
        elif k in (curses.KEY_RIGHT, "J"):
            self.vtop += 1
        elif k in (curses.KEY_LEFT, "K"):
            self.vtop = max(0, self.vtop - 1)
        else:
            if self.lv.key(k):
                self.vtop = 0
                return True
            return False
        return True

    def draw(self, c):
        A = self.A
        today = _today()
        # calendar strip: recent days, newest on the right
        n = max(1, min(28, (c.w - 2) // 3))
        c.put(0, 0, " Last %d days " % n, A("title"))
        for i in range(n):
            d = today - DAY * (n - 1 - i)
            ds = d.isoformat()
            has = bool(self.data.get(ds))
            x = i * 3
            role = "sel" if ds == self.lv.current else ("ok" if has else "dim")
            c.put(1, x, d.strftime("%a")[:2], A("acc2") if d.weekday() >= 5 else A("dim"))
            c.put(2, x, "%2d" % d.day, A(role) if has or ds == self.lv.current else A("dim"))
            if ds == today.isoformat():
                c.put(2, x + 2, "<", A("acc"))
            c.hit(1, x, 2, 3, ("call", lambda ds=ds: self.click_day(ds)))
        lw = max(24, min(34, c.w // 3))
        title = "Days (%d)" % len(self.lv.items) + ("  /" + self.query if self.query else "")
        p = self.panel(c, 3, 0, c.h - 3, lw, title, True)
        if not self.lv.items:
            if self.query:
                p.put(0, 0, "No matches. / to search", A("dim"))
                p.put(1, 0, "again (empty = show all).", A("dim"))
            else:
                p.put(0, 0, "Your journal is empty.", A("dim"))
                p.put(1, 0, "Press Enter to write", A("acc"))
                p.put(2, 0, "today's page.", A("acc"))

        def row(cc, y, x, w, ds, sel):
            d = _parse_date(ds)
            lab = d.strftime("%a %d %b %Y") if d else ds
            cnt = len(self.data.get(ds, []))
            cc.put(y, x, (" " + lab).ljust(w), _row_attr(A, sel))
            if cnt > 1:
                cc.right(y, "%d " % cnt, A("sel") if sel else A("dim"))
        self.lv.draw(p, 0, 0, p.h, p.w, row, attr_sb=A("box"))
        ds = self.lv.current
        d = _parse_date(ds) if ds else None
        q = self.panel(c, 3, lw, c.h - 3, c.w - lw, d.strftime("%A %d %B %Y") if d else "Entry")
        if not ds:
            q.put(0, 0, "Pick a day on the left, or press Enter to write today.", A("dim"))
            return
        out = []
        for e in self.data.get(ds, []):
            out.append(("acc", (e.get("t") or "") + " " + GL.h * 3))
            for line in _wrap(e.get("text", ""), q.w):
                out.append(("norm", line))
            out.append(("norm", ""))
        self.vtop = max(0, min(self.vtop, max(0, len(out) - q.h)))
        ql = self.query.lower()
        for i, (role, line) in enumerate(out[self.vtop: self.vtop + q.h]):
            q.put(i, 0, line, A(role))
            if ql and role == "norm":
                j = line.lower().find(ql)
                if j >= 0:
                    q.put(i, j, line[j:j + len(ql)], A("sel"))
        if len(out) > q.h:
            q.right(q.h - 1, " Left/Right scroll ", A("dim"))

    def click_day(self, ds):
        if ds in self.lv.items:
            self.lv.sel = self.lv.items.index(ds)
        elif self.os.confirm("Write a journal page for %s?" % ds):
            self.write(ds)


# =========================================================================== Habits
def _streaks(done, today):
    """Return (current, best) streak lengths for a set of ISO date strings."""
    cur = 0
    d = today
    if d.isoformat() not in done:
        d -= DAY
    while d.isoformat() in done:
        cur += 1
        d -= DAY
    best = run = 0
    prev = None
    for ds in sorted(done):
        dd = _parse_date(ds)
        if dd is None:
            continue
        run = run + 1 if (prev is not None and dd - prev == DAY) else 1
        best = max(best, run)
        prev = dd
    return cur, max(best, cur)


class Habits(App):
    name = "Habits"
    icon = ("█ █░█", "█░███")
    cat = "Tools"
    desc = "Track daily habits, streaks and 4-week history"
    interval = 1.0
    hints = (("a", "Add"), ("Space", "Mark day"), ("Left/Right", "Pick day"), ("e", "Rename"),
             ("d", "Delete"), ("J/K", "Move"))

    def __init__(self, os_):
        super().__init__(os_)
        self.items = load_json("habits.json", [])
        if not isinstance(self.items, list):
            self.items = []
        for h in self.items:
            h.setdefault("done", [])
        self.lv = ListView(self.items)
        self.dcur = 0          # 0 = today, 1 = yesterday ... 6
        self._cache = {}

    def save(self):
        save_json("habits.json", self.items)
        self._cache = {}

    def stats(self, h):
        key = (id(h), len(h["done"]), _today())
        r = self._cache.get(key)
        if r is None:
            s = set(h["done"])
            r = (s,) + _streaks(s, _today())
            self._cache[key] = r
        return r

    def toggle(self, h, d):
        ds = d.isoformat()
        if ds in h["done"]:
            h["done"].remove(ds)
        else:
            h["done"].append(ds)
            h["done"].sort()
            cur = _streaks(set(h["done"]), _today())[0]
            if d == _today() and cur and cur % 7 == 0:
                self.toast("%d-day streak for %s!" % (cur, h["name"]), "ok")
        self.save()

    def key(self, k):
        h = self.lv.current
        i = self.lv.sel
        if k in ("a", "n"):
            t = self.os.prompt("New habit", hint="e.g. Walk 20 minutes, Read, Drink water")
            if t and t.strip():
                self.items.append({"name": t.strip(), "done": [], "created": _today().isoformat()})
                self.lv.set(self.items)
                self.lv.sel = len(self.items) - 1
                self.save()
        elif k == " " and h:
            self.toggle(h, _today() - DAY * self.dcur)
        elif k == curses.KEY_LEFT:
            self.dcur = min(6, self.dcur + 1)
        elif k == curses.KEY_RIGHT:
            self.dcur = max(0, self.dcur - 1)
        elif k == "t":
            self.dcur = 0
        elif k == "e" and h:
            t = self.os.prompt("Rename habit", h["name"])
            if t and t.strip():
                h["name"] = t.strip()
                self.save()
        elif k in ("d", curses.KEY_DC) and h:
            if self.os.confirm("Delete habit '%s' and its history?" % h["name"], danger=True):
                self.items.pop(i)
                self.lv.set(self.items)
                self.save()
        elif k == "J" and h and i < len(self.items) - 1:
            self.items[i], self.items[i + 1] = self.items[i + 1], self.items[i]
            self.lv.sel += 1
            self.save()
        elif k == "K" and h and i > 0:
            self.items[i], self.items[i - 1] = self.items[i - 1], self.items[i]
            self.lv.sel -= 1
            self.save()
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        today = _today()
        done_today = sum(1 for h in self.items if today.isoformat() in self.stats(h)[0])
        dh = 9 if c.h >= 18 else 0
        p = self.panel(c, 0, 0, c.h - dh, c.w, "Habits  %d/%d done today" % (done_today, len(self.items)), True)
        if not self.items:
            p.put(0, 0, "No habits yet. Press a to add one (e.g. 'Read 10 pages').", A("dim"))
            p.put(1, 0, "Then press Space each day you do it to build a streak.", A("dim"))
            return
        nw = max(8, min(24, p.w - 7 * 3 - 18))
        gx = nw + 1
        for j in range(7):
            d = today - DAY * (6 - j)
            lab = d.strftime("%a")[:2]
            p.put(0, gx + j * 3, lab, A("sel") if (6 - j) == self.dcur else
                  (A("acc2") if d.weekday() >= 5 else A("dim")))
        p.put(0, gx + 22, "streak  best", A("dim"))

        def row(cc, y, x, w, h, sel):
            s, cur, best = self.stats(h)
            cc.put(y, x, (" " + h["name"])[:nw].ljust(nw), _row_attr(A, sel))
            for j in range(7):
                d = today - DAY * (6 - j)
                on = d.isoformat() in s
                ch = GL.full * 2 if on else GL.light * 2
                attr = A("ok") if on else A("box")
                if sel and (6 - j) == self.dcur:
                    attr = A("sel")
                cc.put(y, x + gx + j * 3, ch, attr)
                cc.hit(y, x + gx + j * 3, 1, 2, ("call", lambda h=h, d=d: self.toggle(h, d)))
            cc.put(y, x + gx + 22, ("%dd" % cur).rjust(5), A("warn") if cur >= 7 else A("acc") if cur else A("dim"))
            cc.put(y, x + gx + 29, ("%dd" % best).rjust(4), A("dim"))
        self.lv.draw(p, 1, 0, max(0, p.h - 1), p.w, row, attr_sb=A("box"))
        if not dh:
            return
        h = self.lv.current
        if not h:
            return
        s, cur, best = self.stats(h)
        q = self.panel(c, c.h - dh, 0, dh, c.w, h["name"] + " - last 4 weeks")
        # 4 week grid: rows are weeks (Mon-Sun), last row is this week
        monday = today - DAY * today.weekday()
        for j, dn in enumerate(["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]):
            q.put(0, 7 + j * 3, dn, A("dim"))
        last28 = 0
        for w in range(4):
            start = monday - DAY * 7 * (3 - w)
            q.put(1 + w, 0, start.strftime("%d %b"), A("dim"))
            for j in range(7):
                d = start + DAY * j
                if d > today:
                    q.put(1 + w, 7 + j * 3, GL.dot * 2, A("dim"))
                    continue
                on = d.isoformat() in s
                last28 += 1 if on and (today - d).days < 28 else 0
                q.put(1 + w, 7 + j * 3, GL.full * 2 if on else GL.light * 2, A("ok") if on else A("box"))
        sx = 7 + 7 * 3 + 3
        self.kv(q, 0, sx, "Current streak", "%d day%s" % (cur, "" if cur == 1 else "s"), kw=16,
                vattr=A("warn") if cur >= 7 else A("hi"))
        self.kv(q, 1, sx, "Best streak", "%d day%s" % (best, "" if best == 1 else "s"), kw=16)
        self.kv(q, 2, sx, "Last 28 days", "%d/28 (%d%%)" % (last28, last28 * 100 // 28), kw=16)
        self.kv(q, 3, sx, "Total", "%d day%s" % (len(s), "" if len(s) == 1 else "s"), kw=16)
        self.kv(q, 4, sx, "Since", h.get("created", "?"), kw=16)
        if q.h > 5:
            sel_d = today - DAY * self.dcur
            q.put(5, sx, "Space marks %s" % ("today" if self.dcur == 0 else sel_d.strftime("%a %d %b")), A("acc"))


# =========================================================================== Budget
EXP_CATS = ["Food", "Rent", "Bills", "Transport", "Shopping", "Fun", "Health", "Other"]
INC_CATS = ["Salary", "Gift", "Sale", "Other"]


class Budget(App):
    name = "Budget"
    icon = ("$ ▄█ ", "$▄██▄")
    cat = "Tools"
    desc = "Log income and spending, monthly totals by category"
    interval = 1.0
    hints = (("a", "Add expense"), ("i", "Add income"), ("e", "Edit"), ("d", "Delete"),
             ("Left/Right", "Month"), ("t", "This month"), ("c", "Currency"))

    def __init__(self, os_):
        super().__init__(os_)
        d = load_json("budget.json", {})
        if not isinstance(d, dict):
            d = {}
        self.entries = d.get("entries", [])
        self.cur = d.get("currency", "")
        t = _today()
        self.ym = (t.year, t.month)
        self.lv = ListView()
        self.refresh()

    def save(self):
        save_json("budget.json", {"entries": self.entries, "currency": self.cur})

    def money(self, v, sign=False):
        s = "%s%s%.2f" % ("-" if v < 0 else ("+" if sign and v > 0 else ""), self.cur, abs(v))
        return s

    def month_key(self):
        return "%04d-%02d" % self.ym

    def refresh(self):
        mk = self.month_key()
        cur = self.lv.current
        items = sorted((e for e in self.entries if e.get("date", "").startswith(mk)),
                       key=lambda e: e.get("date", ""), reverse=True)
        self.lv.set(items)
        if cur in items:
            self.lv.sel = items.index(cur)
        inc = sum(e["amt"] for e in items if e["amt"] > 0)
        exp = -sum(e["amt"] for e in items if e["amt"] < 0)
        cats = {}
        for e in items:
            if e["amt"] < 0:
                cats[e["cat"]] = cats.get(e["cat"], 0) + -e["amt"]
        self.summary = (inc, exp, sorted(cats.items(), key=lambda kv: -kv[1]))

    def shift(self, n):
        y, m = self.ym
        m += n
        while m > 12:
            y, m = y + 1, m - 12
        while m < 1:
            y, m = y - 1, m + 12
        self.ym = (y, m)
        self.lv.sel = self.lv.top = 0
        self.refresh()

    def default_date(self):
        t = _today()
        if (t.year, t.month) == self.ym:
            return t.isoformat()
        y, m = self.ym
        return datetime.date(y, m, min(t.day, calendar.monthrange(y, m)[1])).isoformat()

    def edit(self, income, e=None):
        kind = "income" if income else "expense"
        s = self.os.prompt("Amount of %s" % kind, ("%.2f" % abs(e["amt"])) if e else "", hint="e.g. 12.50")
        if not s:
            return
        try:
            amt = float(s.replace(",", ".").replace(self.cur, "").strip() if self.cur else s.replace(",", "."))
        except ValueError:
            self.toast("Not a number: " + s, "warn")
            return
        if not math.isfinite(amt) or amt <= 0:
            self.toast("Enter a positive amount", "warn")
            return
        base = INC_CATS if income else EXP_CATS
        used = sorted({x["cat"] for x in self.entries if (x["amt"] > 0) == income} - set(base))
        cats = base + used + ["+ New category"]
        presel = cats.index(e["cat"]) if e and e["cat"] in cats else 0
        ci = self.os.choose("Category", cats, presel)
        if ci is None:
            return
        cat = cats[ci]
        if cat == "+ New category":
            cat = self.os.prompt("New category name")
            if not cat or not cat.strip():
                return
            cat = cat.strip()[:20]
        note = self.os.prompt("Note (optional)", e.get("note", "") if e else "")
        if note is None:
            return
        ds = self.os.prompt("Date", e["date"] if e else self.default_date(), hint="YYYY-MM-DD")
        if ds is None:
            return
        d = _parse_date(ds)
        if not d:
            self.toast("Date must look like 2026-01-31", "warn")
            return
        rec = {"date": d.isoformat(), "amt": amt if income else -amt, "cat": cat, "note": note.strip()}
        if e is not None:
            e.update(rec)
        else:
            self.entries.append(rec)
            e = rec
        self.ym = (d.year, d.month)
        self.save()
        self.refresh()
        if e in self.lv.items:
            self.lv.sel = self.lv.items.index(e)
        self.toast("Saved %s %s" % (kind, self.money(amt)), "ok")

    def key(self, k):
        e = self.lv.current
        if k in ("a", "x", "-"):
            self.edit(False)
        elif k in ("i", "+"):
            self.edit(True)
        elif k == "e" and e:
            self.edit(e["amt"] > 0, e)
        elif k in ("d", curses.KEY_DC) and e:
            if self.os.confirm("Delete %s %s (%s)?" % (e["cat"], self.money(e["amt"]), e["date"]), danger=True):
                self.entries.remove(e)
                self.save()
                self.refresh()
        elif k in (curses.KEY_LEFT, "["):
            self.shift(-1)
        elif k in (curses.KEY_RIGHT, "]"):
            self.shift(1)
        elif k == "t":
            t = _today()
            self.ym = (t.year, t.month)
            self.refresh()
        elif k == "c":
            s = self.os.prompt("Currency symbol", self.cur, hint="e.g. $ or EUR  (empty for none)")
            if s is not None:
                self.cur = s.strip()[:4]
                self.save()
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        y, m = self.ym
        inc, exp, cats = self.summary
        net = inc - exp
        mname = datetime.date(y, m, 1).strftime("%B %Y")
        c.put(0, 0, " %s %s %s " % (GL.larrow, mname, GL.arrow), A("sel"))
        c.hit(0, 0, 1, 2, ("call", lambda: self.shift(-1)))
        c.hit(0, len(mname) + 3, 1, 3, ("call", lambda: self.shift(1)))
        x = len(mname) + 8
        for lab, val, role in (("In", inc, "ok"), ("Out", -exp, "err"), ("Net", net, "ok" if net >= 0 else "err")):
            c.put(0, x, lab + " ", A("dim"))
            s = self.money(val, sign=(lab == "Net"))
            c.put(0, x + len(lab) + 1, s, A(role))
            x += len(lab) + len(s) + 4
        lw = c.w if c.w < 70 else c.w * 3 // 5
        p = self.panel(c, 1, 0, c.h - 1, lw, "Entries (%d)" % len(self.lv.items), True)
        if not self.lv.items:
            p.put(0, 0, "No entries for %s." % mname, A("dim"))
            p.put(1, 0, "Press a to add an expense, i to add income.", A("acc"))
            p.put(2, 0, "Left/Right switches month.", A("dim"))

        def row(cc, yy, xx, w, e, sel):
            amt = self.money(e["amt"], sign=True)
            line = " %s  %-10s %s" % (e["date"][8:10], _clip(e["cat"], 10), e.get("note", ""))
            if sel:
                cc.put(yy, xx, line[: max(0, w - len(amt) - 2)].ljust(w), A("sel"))
                cc.put(yy, xx + w - len(amt) - 1, amt, A("sel"))
                return
            cc.put(yy, xx, line[: max(0, w - len(amt) - 2)], A("norm"))
            cc.put(yy, xx + 1, e["date"][8:10], A("dim"))
            cc.put(yy, xx + w - len(amt) - 1, amt, A("ok") if e["amt"] > 0 else A("warn"))
        self.lv.draw(p, 0, 0, p.h, p.w, row, attr_sb=A("box"))
        if lw >= c.w:
            return
        q = self.panel(c, 1, lw, c.h - 1, c.w - lw, "Spending by category")
        if not cats:
            q.put(0, 0, "No spending this month.", A("dim"))
            return
        top = cats[0][1] or 1
        row_y = 0
        for cat, v in cats:
            if row_y + 1 >= q.h:
                break
            pct = v * 100 / exp if exp else 0
            q.put(row_y, 0, _clip(cat, q.w - 14), A("acc"))
            q.right(row_y, "%s %3d%%" % (self.money(v), pct), A("norm"))
            q.bar(row_y + 1, 0, q.w, v / top, A("warn"), A("box"))
            row_y += 2
        if inc and row_y + 2 < q.h:
            q.put(q.h - 2, 0, "Spent %d%% of income" % (exp * 100 / inc), A("dim"))
            q.bar(q.h - 1, 0, q.w, exp / inc, A("err") if exp > inc else A("ok"), A("box"))


# =========================================================================== Contacts
class Contacts(App, FilterMixin):
    name = "Contacts"
    icon = (" (o) ", "/|_|\\")
    cat = "Tools"
    desc = "Address book with names, phones, emails and notes"
    interval = 1.0
    hints = (("a", "Add"), ("Enter", "Edit"), ("d", "Delete"), ("/", "Filter"))
    FIELDS = [("name", "Name"), ("phone", "Phone"), ("email", "Email"), ("notes", "Notes")]

    def __init__(self, os_):
        super().__init__(os_)
        self.items = load_json("contacts.json", [])
        if not isinstance(self.items, list):
            self.items = []
        self.lv = ListView()
        self.refilter()

    def save(self):
        save_json("contacts.json", self.items)

    def refilter(self):
        f = self.filter_text()
        cur = self.lv.current
        self.items.sort(key=lambda x: x.get("name", "").lower())
        items = [x for x in self.items
                 if not f or any(f in str(x.get(k, "")).lower() for k, _l in self.FIELDS)]
        self.lv.set(items)
        if cur in items:
            self.lv.sel = items.index(cur)

    def edit(self, rec=None):
        new = dict(rec or {})
        for k, lab in self.FIELDS:
            hint = {"phone": "e.g. +44 7700 900123", "email": "e.g. sam@example.com",
                    "notes": "Anything: birthday, address, how you met..."}.get(k)
            v = self.os.prompt(lab + (" (required)" if k == "name" else " (optional)"), new.get(k, ""), hint=hint)
            if v is None:
                return
            new[k] = v.strip()
            if k == "name" and not new[k]:
                self.toast("A contact needs a name", "warn")
                return
        if rec is not None:
            rec.update(new)
            target = rec
        else:
            self.items.append(new)
            target = new
        self.save()
        self.refilter()
        if target in self.lv.items:
            self.lv.sel = self.lv.items.index(target)
        self.toast("Saved " + new["name"], "ok")

    def key(self, k):
        if self.filter_key(k):
            return True
        e = self.lv.current
        if k in ("a", "n"):
            self.edit()
        elif (is_enter(k) or k == "e") and e:
            self.edit(e)
        elif k in ("d", curses.KEY_DC) and e:
            if self.os.confirm("Delete contact %s?" % e["name"], danger=True):
                self.items.remove(e)
                self.save()
                self.refilter()
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        lw = c.w if c.w < 60 else max(26, c.w * 2 // 5)
        p = self.panel(c, 0, 0, c.h - 1, lw, "Contacts (%d)" % len(self.lv.items), True)
        if not self.items:
            p.put(0, 0, "Your address book is empty.", A("dim"))
            p.put(1, 0, "Press a to add a contact.", A("acc"))
        elif not self.lv.items:
            p.put(0, 0, "No contact matches the filter.", A("dim"))

        def row(cc, y, x, w, e, sel):
            cc.put(y, x, (" " + e.get("name", "")).ljust(w)[:w], _row_attr(A, sel))
            ph = e.get("phone", "")
            if ph and w > 30:
                cc.right(y, ph[:14] + " ", A("sel") if sel else A("dim"))
        self.lv.draw(p, 0, 0, p.h, p.w, row, attr_sb=A("box"))
        self.draw_filter(c, c.h - 1)
        if not (self.filtering or self.filter_text()):
            c.put(c.h - 1, 0, " / to filter by name, phone, email or notes", A("dim"))
        if lw >= c.w:
            return
        e = self.lv.current
        q = self.panel(c, 0, lw, c.h - 1, c.w - lw, e["name"] if e else "Details")
        if not e:
            q.put(0, 0, "Select a contact to see details.", A("dim"))
            return
        y = 0
        for k, lab in self.FIELDS[1:3]:
            self.kv(q, y, 0, lab, e.get(k) or "-", kw=8, vattr=A("hi") if e.get(k) else A("dim"))
            y += 1
        y += 1
        q.put(y, 0, "Notes", A("dim"))
        y += 1
        for line in _wrap(e.get("notes") or "-", q.w)[: max(0, q.h - y - 1)]:
            q.put(y, 0, line, A("norm"))
            y += 1
        q.put(q.h - 1, 0, "Enter edit   d delete", A("dim"))


# =========================================================================== Countdown
class Countdown(App):
    name = "Countdown"
    icon = (" ___ ", "|_12|")
    cat = "Tools"
    desc = "Days until birthdays, trips and other events"
    interval = 1.0
    hints = (("a", "Add"), ("e", "Edit"), ("d", "Delete"), ("Up/Down", "Select"))

    def __init__(self, os_):
        super().__init__(os_)
        self.items = load_json("countdown.json", None)
        if not isinstance(self.items, list):
            self.items = [{"name": "New Year's Day", "date": "2000-01-01", "yearly": True}]
            self.save()
        self.lv = ListView()
        self._day = None
        self.refresh()

    def save(self):
        save_json("countdown.json", self.items)

    @staticmethod
    def next_date(e, today):
        d = _parse_date(e.get("date", ""))
        if d is None:
            return today
        if not e.get("yearly"):
            return d
        for yr in (today.year, today.year + 1):
            try:
                cand = d.replace(year=yr)
            except ValueError:   # 29 Feb on a non-leap year
                cand = datetime.date(yr, 2, 28)
            if cand >= today:
                return cand
        return d

    def refresh(self, select=None):
        today = _today()
        self._day = today
        cur = select or self.lv.current
        rows = [(self.next_date(e, today), e) for e in self.items]
        up = sorted((r for r in rows if r[0] >= today), key=lambda r: r[0])
        past = sorted((r for r in rows if r[0] < today), key=lambda r: r[0], reverse=True)
        self.rows = up + past
        items = [r[1] for r in self.rows]
        self.lv.set(items)
        if cur in items:
            self.lv.sel = items.index(cur)

    def tick(self):
        if self._day != _today():
            self.refresh()
            return True
        return False

    def edit(self, e=None):
        n = self.os.prompt("Event name", e["name"] if e else "", hint="e.g. Mum's birthday, Holiday")
        if not n or not n.strip():
            return
        s = self.os.prompt("Date", e["date"] if e else "", hint="YYYY-MM-DD,  MM-DD (every year)  or  +30 (days)")
        if not s:
            return
        s = s.strip()
        yearly = False
        d = None
        if s.startswith("+") and s[1:].isdigit():
            try:
                d = _today() + DAY * min(int(s[1:]), 36500)
            except OverflowError:
                d = None
        elif re.match(r"^\d{1,2}-\d{1,2}$", s):
            try:
                mm, dd = [int(x) for x in s.split("-")]
                d = datetime.date(2000, mm, dd)   # 2000 is a leap year
                yearly = True
            except ValueError:
                d = None
        else:
            d = _parse_date(s)
        if d is None:
            self.toast("Couldn't read that date - try 2027-03-14", "warn")
            return
        if not yearly:
            yearly = self.os.confirm("Repeat every year (birthday, anniversary)?")
        rec = {"name": n.strip(), "date": d.isoformat(), "yearly": yearly}
        if e is not None:
            e.update(rec)
            rec = e
        else:
            self.items.append(rec)
        self.save()
        self.refresh(select=rec)

    def key(self, k):
        e = self.lv.current
        if k in ("a", "n"):
            self.edit()
        elif (k == "e" or is_enter(k)) and e:
            self.edit(e)
        elif k in ("d", curses.KEY_DC) and e:
            if self.os.confirm("Delete '%s'?" % e["name"], danger=True):
                self.items.remove(e)
                self.save()
                self.refresh()
        else:
            return self.lv.key(k)
        return True

    @staticmethod
    def rel(days):
        if days == 0:
            return "today"
        if days == 1:
            return "tomorrow"
        if days == -1:
            return "yesterday"
        return "in %dd" % days if days > 0 else "%dd ago" % -days

    def draw(self, c):
        A = self.A
        today = _today()
        lw = c.w if c.w < 60 else max(30, c.w * 2 // 5)
        p = self.panel(c, 0, 0, c.h, lw, "Events (%d)" % len(self.items), True)
        if not self.items:
            p.put(0, 0, "No events yet.", A("dim"))
            p.put(1, 0, "Press a to add one (e.g. a birthday).", A("acc"))
        dates = {id(e): d for d, e in self.rows}

        def row(cc, y, x, w, e, sel):
            d = dates.get(id(e), today)
            days = (d - today).days
            r = self.rel(days)
            name = (" %s%s" % ("* " if e.get("yearly") else "", e["name"]))
            if sel:
                cc.put(y, x, name[: max(0, w - len(r) - 2)].ljust(w), A("sel"))
                cc.right(y, r + " ", A("sel"))
                return
            role = "dim" if days < 0 else ("warn" if days <= 7 else "norm")
            cc.put(y, x, name[: max(0, w - len(r) - 2)], A(role))
            cc.right(y, r + " ", A("dim") if days < 0 else A("acc"))
        self.lv.draw(p, 0, 0, p.h, p.w, row, attr_sb=A("box"))
        if lw >= c.w:
            return
        e = self.lv.current
        q = self.panel(c, 0, lw, c.h, c.w - lw, e["name"] if e else "Countdown")
        if not e:
            q.put(0, 0, "Add an event to start counting down.", A("dim"))
            return
        d = dates.get(id(e), today)
        days = (d - today).days
        num = str(abs(days))
        attr = A("dim") if days < 0 else (A("warn") if days <= 7 else A("acc"))
        y = 1
        scale = 2 if big_width(num, 2) <= q.w else 1
        if big_width(num, scale) <= q.w and q.h >= 10:
            draw_big(q, y, max(0, (q.w - big_width(num, scale)) // 2), num, attr, scale)
            y += 6
        else:
            q.center(y, num, attr)
            y += 2
        if days == 0:
            q.center(y, "It's today!", A("ok"))
        else:
            q.center(y, "day%s %s" % ("" if abs(days) == 1 else "s", "to go" if days > 0 else "ago"), A("hi"))
        y += 2
        q.center(y, d.strftime("%A %d %B %Y"), A("norm"))
        y += 1
        if days > 0:
            w, dd = divmod(days, 7)
            q.center(y, "%d week%s, %d day%s" % (w, "" if w == 1 else "s", dd, "" if dd == 1 else "s"), A("dim"))
            y += 1
        if e.get("yearly"):
            q.center(y, "repeats every year", A("dim"))


# =========================================================================== Flashcards
SEED_DECK = {"name": "World Capitals", "cards": [
    {"q": "Capital of France?", "a": "Paris"}, {"q": "Capital of Japan?", "a": "Tokyo"},
    {"q": "Capital of Canada?", "a": "Ottawa"}, {"q": "Capital of Australia?", "a": "Canberra"},
    {"q": "Capital of Kenya?", "a": "Nairobi"}, {"q": "Capital of Norway?", "a": "Oslo"},
    {"q": "Capital of Egypt?", "a": "Cairo"}, {"q": "Capital of Brazil?", "a": "Brasilia"}]}


class Flashcards(App):
    name = "Flashcards"
    icon = ("┌──┐┐", "│Q?││")
    cat = "Tools"
    desc = "Make decks of cards and quiz yourself"
    interval = 1.0
    DECK_HINTS = (("Enter", "Study"), ("n", "New deck"), ("a", "Add card"), ("c", "Cards"),
                  ("r", "Rename"), ("d", "Delete deck"))
    CARD_HINTS = (("a", "Add"), ("e", "Edit"), ("d", "Delete"), ("Enter", "Study"), ("Bksp", "Decks"))
    STUDY_HINTS = (("Space", "Flip"), ("y", "Knew it"), ("n", "Didn't"), ("Bksp", "Stop"))
    hints = DECK_HINTS

    def __init__(self, os_):
        super().__init__(os_)
        d = load_json("flashcards.json", None)
        if not isinstance(d, dict) or "decks" not in d:
            import copy
            d = {"decks": [copy.deepcopy(SEED_DECK)]}
            save_json("flashcards.json", d)
        self.decks = d["decks"]
        self.dlv = ListView(self.decks)
        self.clv = ListView()
        self.mode = "decks"
        self.queue = []
        self.qi = 0
        self.flipped = False
        self.right = self.wrong = 0
        self.missed = []

    def save(self):
        save_json("flashcards.json", {"decks": self.decks})

    def set_mode(self, m):
        self.mode = m
        self.hints = {"decks": self.DECK_HINTS, "cards": self.CARD_HINTS}.get(m, self.STUDY_HINTS)

    def deck(self):
        return self.dlv.current

    def add_card(self, deck, card=None):
        q = self.os.prompt("Question (front)", card["q"] if card else "")
        if not q or not q.strip():
            return
        a = self.os.prompt("Answer (back)", card["a"] if card else "")
        if not a or not a.strip():
            return
        if card is not None:
            card["q"], card["a"] = q.strip(), a.strip()
        else:
            deck["cards"].append({"q": q.strip(), "a": a.strip()})
            self.toast("Card added to " + deck["name"], "ok")
        self.save()
        self.clv.set(deck["cards"])

    def study(self, cards=None):
        dk = self.deck()
        if not dk or not dk["cards"]:
            self.toast("This deck has no cards yet - press a to add one", "warn")
            return
        self.queue = list(cards if cards else dk["cards"])
        random.shuffle(self.queue)
        self.qi = 0
        self.flipped = False
        self.right = self.wrong = 0
        self.missed = []
        self.set_mode("study")

    def answer(self, ok):
        card = self.queue[self.qi]
        if ok:
            self.right += 1
            card["ok"] = card.get("ok", 0) + 1
        else:
            self.wrong += 1
            card["bad"] = card.get("bad", 0) + 1
            self.missed.append(card)
        self.qi += 1
        self.flipped = False
        if self.qi >= len(self.queue):
            dk = self.deck()
            if dk is not None:
                dk["last"] = "%d/%d" % (self.right, len(self.queue))
            self.save()

    def key(self, k):
        dk = self.deck()
        if self.mode == "study":
            done = self.qi >= len(self.queue)
            if is_back(k) or k == "q":
                self.set_mode("decks")
            elif done:
                if is_enter(k) or k == " ":
                    self.study()
                elif k == "m" and self.missed:
                    self.study(self.missed)
                else:
                    return False
            elif k in (" ", 10, 13, curses.KEY_ENTER, "f"):
                self.flipped = not self.flipped
            elif k in ("y", "Y", curses.KEY_RIGHT) and self.flipped:
                self.answer(True)
            elif k in ("n", "N", curses.KEY_LEFT) and self.flipped:
                self.answer(False)
            elif k in ("y", "n", "Y", "N"):
                self.flipped = True
            else:
                return False
            return True
        if self.mode == "cards":
            card = self.clv.current
            if is_back(k) or k == curses.KEY_LEFT:
                self.set_mode("decks")
            elif k in ("a", "n") and dk:
                self.add_card(dk)
                self.clv.sel = len(dk["cards"]) - 1
            elif k == "e" and card:
                self.add_card(dk, card)
            elif k in ("d", curses.KEY_DC) and card:
                if self.os.confirm("Delete this card?", danger=True):
                    dk["cards"].remove(card)
                    self.clv.set(dk["cards"])
                    self.save()
            elif is_enter(k):
                self.study()
            else:
                return self.clv.key(k)
            return True
        # decks
        if k == "n":
            t = self.os.prompt("New deck name", hint="e.g. Spanish words, Python keywords")
            if t and t.strip():
                self.decks.append({"name": t.strip(), "cards": []})
                self.dlv.set(self.decks)
                self.dlv.sel = len(self.decks) - 1
                self.save()
                self.add_card(self.decks[-1])
        elif is_enter(k) and dk:
            self.study()
        elif k == "a" and dk:
            self.add_card(dk)
        elif k in ("c", curses.KEY_RIGHT) and dk:
            self.clv.set(dk["cards"], keep=False)
            self.set_mode("cards")
        elif k == "r" and dk:
            t = self.os.prompt("Rename deck", dk["name"])
            if t and t.strip():
                dk["name"] = t.strip()
                self.save()
        elif k in ("d", curses.KEY_DC) and dk:
            if self.os.confirm("Delete deck '%s' (%d cards)?" % (dk["name"], len(dk["cards"])), danger=True):
                self.decks.remove(dk)
                self.dlv.set(self.decks)
                self.save()
        else:
            return self.dlv.key(k)
        return True

    def draw(self, c):
        if self.mode == "study":
            return self.draw_study(c)
        A = self.A
        lw = c.w if c.w < 60 else max(28, c.w * 2 // 5)
        p = self.panel(c, 0, 0, c.h, lw, "Decks (%d)" % len(self.decks), self.mode == "decks")
        if not self.decks:
            p.put(0, 0, "No decks. Press n to make one.", A("acc"))

        def drow(cc, y, x, w, d, sel):
            nc = len(d["cards"])
            last = ("  last " + d["last"]) if d.get("last") and w >= 40 else ""
            info = "%d card%s%s " % (nc, "" if nc == 1 else "s", last)
            cc.put(y, x, (" " + d["name"])[: max(0, w - len(info) - 1)].ljust(w), _row_attr(A, sel))
            cc.right(y, info, A("sel") if sel else A("dim"))
        self.dlv.draw(p, 0, 0, p.h, p.w, drow, attr_sb=A("box"))
        if lw >= c.w and self.mode == "decks":
            return
        dk = self.deck()
        if lw >= c.w:
            q = self.panel(c, 0, 0, c.h, c.w, dk["name"] if dk else "Cards", True)
        else:
            q = self.panel(c, 0, lw, c.h, c.w - lw, (dk["name"] if dk else "Cards") +
                           ("" if self.mode == "cards" else "  (c to manage)"), self.mode == "cards")
        if not dk:
            q.put(0, 0, "Make a deck with n.", A("dim"))
            return
        if not dk["cards"]:
            q.put(0, 0, "No cards yet. Press a to add one.", A("acc"))
            return
        self.clv.items = dk["cards"]
        hw = max(8, q.w // 2)

        def crow(cc, y, x, w, card, sel):
            show_sel = sel and self.mode == "cards"
            cc.put(y, x, (" " + card["q"])[:hw - 1].ljust(w), _row_attr(A, show_sel))
            if self.mode == "cards":
                cc.put(y, x + hw, _clip(card["a"], w - hw), A("sel") if show_sel else A("acc"))
            else:
                cc.put(y, x + hw, "?", A("dim"))
        self.clv.draw(q, 0, 0, q.h, q.w, crow, attr_sb=A("box"))

    def draw_study(self, c):
        A = self.A
        dk = self.deck()
        n = len(self.queue)
        p = self.panel(c, 0, 0, c.h, c.w, "Studying: %s" % (dk["name"] if dk else ""), True)
        if self.qi >= n:
            pct = self.right * 100 // max(1, n)
            p.center(1, "Finished!", A("title"))
            p.center(3, "%d / %d correct  (%d%%)" % (self.right, n, pct), A("ok") if pct >= 70 else A("warn"))
            p.bar(5, max(0, (p.w - 40) // 2), min(40, p.w), self.right / max(1, n), A("ok"), A("box"))
            p.center(7, "Enter to study again" + ("   m to retry the %d missed" % len(self.missed)
                                                  if self.missed else ""), A("acc"))
            p.center(8, "Backspace to go back to decks", A("dim"))
            return
        card = self.queue[self.qi]
        p.put(0, 0, "Card %d of %d" % (self.qi + 1, n), A("dim"))
        p.right(0, "right %d  wrong %d" % (self.right, self.wrong), A("dim"))
        p.bar(1, 0, p.w, self.qi / max(1, n), A("acc"), A("box"))
        bw = min(p.w, 60)
        bx = (p.w - bw) // 2
        bh = max(5, min(9, p.h - 6))
        p.box(3, bx, bh, bw, A("acc") if not self.flipped else A("ok"),
              "Answer" if self.flipped else "Question", A("title"))
        text = card["a"] if self.flipped else card["q"]
        lines = _wrap(text, max(1, bw - 4))[: max(1, bh - 2)]
        y0 = 3 + max(1, (bh - len(lines)) // 2)
        for i, line in enumerate(lines):
            p.put(y0 + i, bx + max(2, (bw - len(line)) // 2), line, A("hi"))
        p.hit(3, bx, bh, bw, ("key", " "))
        y = 3 + bh + 1
        if self.flipped:
            p.center(y, "Did you know it?   y = yes    n = no", A("acc"))
            p.hit(y, 0, 1, p.w // 2, ("key", "y"))
            p.hit(y, p.w // 2, 1, p.w - p.w // 2, ("key", "n"))
        else:
            p.center(y, "Think of the answer, then press Space to flip", A("dim"))


# =========================================================================== Morse
MORSE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.", ".": ".-.-.-", ",": "--..--",
    "?": "..--..", "'": ".----.", "!": "-.-.--", "/": "-..-.", "(": "-.--.", ")": "-.--.-", "&": ".-...",
    ":": "---...", ";": "-.-.-.", "=": "-...-", "+": ".-.-.", "-": "-....-", "_": "..--.-", '"': ".-..-.",
    "$": "...-..-", "@": ".--.-.",
}
UNMORSE = dict((v, k) for k, v in MORSE.items())


class Morse(App):
    name = "Morse"
    icon = (".- -.", "-. ..")
    cat = "Tools"
    desc = "Translate text to Morse code and back, live"
    interval = 1.0
    hints = (("type", "Text or code"), ("Tab", "Direction"), ("Up/Down", "Scroll table"))
    MODES = ["Auto", "Text to Morse", "Morse to text"]

    def __init__(self, os_):
        super().__init__(os_)
        self.ed = LineEdit("SOS Hello Pi", maxlen=2000)
        self.mode = 0
        self.ttop = 0

    @staticmethod
    def looks_morse(t):
        s = t.strip()
        return bool(s) and set(s) <= set(".-/ |_") and ("." in s or "-" in s)

    def direction(self):
        if self.mode == 0:
            return "decode" if self.looks_morse(self.ed.text) else "encode"
        return "encode" if self.mode == 1 else "decode"

    @staticmethod
    def encode(t):
        words = []
        bad = 0
        for w in t.upper().split():
            codes = []
            for ch in w:
                if ch in MORSE:
                    codes.append(MORSE[ch])
                else:
                    codes.append("#")
                    bad += 1
            words.append(" ".join(codes))
        return " / ".join(words), bad

    @staticmethod
    def decode(t):
        t = t.replace("_", "-").replace("|", "/")
        words = []
        bad = 0
        for w in re.split(r"\s*/\s*|\s{3,}", t.strip()):
            chars = []
            for code in w.split():
                if code in UNMORSE:
                    chars.append(UNMORSE[code])
                else:
                    chars.append("?")
                    bad += 1
            words.append("".join(chars))
        return " ".join(words), bad

    def key(self, k):
        if k == 9:
            self.mode = (self.mode + 1) % len(self.MODES)
        elif k == curses.KEY_DOWN:
            self.ttop += 1
        elif k == curses.KEY_UP:
            self.ttop = max(0, self.ttop - 1)
        else:
            return self.ed.key(k)
        return True

    def draw(self, c):
        A = self.A
        d = self.direction()
        p = self.panel(c, 0, 0, c.h, c.w, "Morse", True)
        p.put(0, 0, "Input", A("dim"))
        x = 7
        for i, m in enumerate(self.MODES):
            lab = " %s " % m
            p.put(0, x, lab, A("sel") if i == self.mode else A("dim"))
            p.hit(0, x, 1, len(lab), ("call", lambda i=i: setattr(self, "mode", i)))
            x += len(lab) + 1
        self.ed.draw(p, 1, 0, p.w, A("input"), A("sel"))
        t = self.ed.text
        if not t.strip():
            p.put(3, 0, "Type text (e.g. HELLO) or Morse code (e.g. .... ..) above.", A("dim"))
            p.put(4, 0, "Separate letters with spaces and words with / .", A("dim"))
            out, bad = "", 0
        elif d == "encode":
            out, bad = self.encode(t)
        else:
            out, bad = self.decode(t)
        y = 3
        if out:
            p.put(y, 0, "Morse code" if d == "encode" else "Text", A("title"))
            if bad:
                p.right(y, "%d unknown (%s)" % (bad, "#" if d == "encode" else "?"), A("warn"))
            lines = _wrap(out, p.w)
            for line in lines[:4]:
                y += 1
                p.put(y, 0, line, A("hi"))
            if len(lines) > 4:
                y += 1
                p.put(y, 0, "...", A("dim"))
        y = max(y + 2, 9)
        if y >= p.h - 1:
            return
        p.hline(y, 0, p.w, A("box"))
        p.put(y, 2, " Reference ", A("title"))
        y += 1
        used = set(t.upper())
        keys = list(MORSE)
        cw = 12
        cols = max(1, p.w // cw)
        rows = int(math.ceil(len(keys) / float(cols)))
        avail = p.h - y
        self.ttop = max(0, min(self.ttop, max(0, rows - avail)))
        for r in range(self.ttop, min(rows, self.ttop + avail)):
            for col in range(cols):
                i = col * rows + r
                if i >= len(keys):
                    continue
                ch = keys[i]
                xx = col * cw
                hl = ch in used if d == "encode" else False
                p.put(y + r - self.ttop, xx, ch, A("sel") if hl else A("acc"))
                p.put(y + r - self.ttop, xx + 2, MORSE[ch], A("norm"))


# =========================================================================== Dice
DICE_TERM = re.compile(r"\s*([+-])?\s*(?:(\d*)\s*d\s*(\d+|%)(?:\s*(kh|kl|k)\s*(\d+))?|(\d+))\s*", re.I)


def roll_dice(expr, rng=random):
    """Evaluate dice notation like '2d6+3', 'd20', '4d6kh3'. Returns (total, detail)."""
    s = expr.strip()
    if not s:
        raise ValueError("empty")
    pos = 0
    total = 0
    parts = []
    first = True
    while pos < len(s):
        m = DICE_TERM.match(s, pos)
        if not m or m.end() == pos:
            raise ValueError("Couldn't read '%s'" % s[pos:pos + 10])
        sign = -1 if m.group(1) == "-" else 1
        if not first and not m.group(1):
            raise ValueError("Missing + or - before '%s'" % m.group(0).strip())
        first = False
        if m.group(6):
            v = int(m.group(6))
            total += sign * v
            parts.append("%s%d" % ("-" if sign < 0 else "+", v))
        else:
            n = int(m.group(2) or 1)
            sides = 100 if m.group(3) == "%" else int(m.group(3))
            if not (1 <= n <= 500) or not (2 <= sides <= 1000000):
                raise ValueError("Use 1-500 dice with 2 or more sides")
            rolls = [rng.randint(1, sides) for _ in range(n)]
            kept = list(rolls)
            if m.group(4):
                keep = max(0, min(n, int(m.group(5))))
                srt = sorted(rolls, reverse=(m.group(4).lower() != "kl"))
                kept = srt[:keep]
            sub = sum(kept)
            total += sign * sub
            shown = ", ".join(str(r) for r in rolls[:20]) + (", ..." if n > 20 else "")
            label = "%dd%s" % (n, "%" if m.group(3) == "%" else sides)
            if m.group(4):
                label += "%s%s" % (m.group(4).lower(), m.group(5))
            parts.append("%s%s[%s]" % ("-" if sign < 0 else "+", label, shown))
        pos = m.end()
    detail = " ".join(parts).lstrip("+")
    return total, detail


class Dice(App):
    name = "Dice"
    icon = ("┌───┐", "│o o│")
    cat = "Tools"
    desc = "Roll dice (2d6+3), flip coins, pick from a list"
    interval = 1.0
    hints = (("Enter", "Roll"), ("Tab", "Preset"), ("Up/Down", "Recall"))
    PRESETS = ["d6", "2d6", "d20", "d4", "d8", "d10", "d12", "d100", "4d6kh3", "coin",
               "pick pizza, pasta, curry"]

    def __init__(self, os_):
        super().__init__(os_)
        self.ed = LineEdit("2d6", maxlen=200, select=True)
        self.hist = load_json("dice.json", [])
        if not isinstance(self.hist, list):
            self.hist = []
        self.pi = 0
        self.recall = -1
        self.last = self.hist[0] if self.hist else None

    def run(self, expr):
        e = expr.strip()
        low = e.lower()
        try:
            if low in ("coin", "flip", "toss") or re.match(r"^(coin|flip)\s+\d+$", low):
                n = int(low.split()[1]) if " " in low else 1
                n = max(1, min(100, n))
                flips = [random.choice(("Heads", "Tails")) for _ in range(n)]
                if n == 1:
                    res = {"expr": e, "big": flips[0], "detail": "Coin flip"}
                else:
                    h = flips.count("Heads")
                    res = {"expr": e, "big": "%d H" % h,
                           "detail": "%d heads, %d tails: %s" % (h, n - h, " ".join(f[0] for f in flips[:40]))}
            elif low.startswith("pick"):
                rest = e[4:].lstrip(" :")
                opts = [o.strip() for o in re.split(r"[,;]", rest) if o.strip()]
                if len(opts) < 2:
                    raise ValueError("List at least two options: pick tea, coffee")
                res = {"expr": e, "big": random.choice(opts), "detail": "Picked from %d options" % len(opts)}
            else:
                total, detail = roll_dice(e)
                res = {"expr": e, "big": str(total), "detail": detail, "num": True}
        except ValueError as ex:
            msg = str(ex)
            self.toast(msg if msg != "empty" else "Type something to roll, e.g. 2d6", "warn")
            return
        res["t"] = time.strftime("%H:%M:%S")
        self.last = res
        self.hist.insert(0, res)
        del self.hist[100:]
        save_json("dice.json", self.hist)
        self.recall = -1

    def key(self, k):
        if is_enter(k):
            self.run(self.ed.text or (self.last or {}).get("expr", ""))
        elif k == 9:
            self.ed = LineEdit(self.PRESETS[self.pi], maxlen=200, select=True)
            self.pi = (self.pi + 1) % len(self.PRESETS)
        elif k in (curses.KEY_UP, curses.KEY_DOWN):
            exprs = []
            for h in self.hist:
                if h["expr"] not in exprs:
                    exprs.append(h["expr"])
            if not exprs:
                return True
            self.recall += 1 if k == curses.KEY_UP else -1
            self.recall = max(0, min(len(exprs) - 1, self.recall))
            self.ed = LineEdit(exprs[self.recall], maxlen=200, select=True)
        elif k == "C" and not self.ed.text:
            self.hist = []
            self.last = None
            save_json("dice.json", self.hist)
        else:
            return self.ed.key(k)
        return True

    def preset(self, s):
        self.ed = LineEdit(s, maxlen=200, select=True)
        self.run(s)

    def draw(self, c):
        A = self.A
        p = self.panel(c, 0, 0, c.h, c.w, "Dice", True)
        p.put(0, 0, "Roll", A("dim"))
        self.ed.draw(p, 0, 6, max(1, min(40, p.w - 6)), A("input"), A("sel"))
        if p.w > 50:
            p.put(0, 48, "Enter to roll", A("dim"))
        x = 0
        for s in self.PRESETS:
            lab = " %s " % s
            if x + len(lab) > p.w:
                break
            p.put(1, x, lab, A("selbar"))
            p.hit(1, x, 1, len(lab), ("call", lambda s=s: self.preset(s)))
            x += len(lab) + 1
        hw = p.w if p.w < 64 else p.w * 3 // 5
        r = self.last
        if not r:
            p.put(3, 0, "Type dice notation and press Enter:", A("acc"))
            for i, t in enumerate(["2d6+3     two six-sided dice plus 3", "d20       one twenty-sided die",
                                   "4d6kh3    roll four, keep the highest three", "coin      flip a coin (coin 10 = ten)",
                                   "pick a, b, c   choose one at random", "or click a preset above"]):
                p.put(5 + i, 2, t, A("dim"))
            return
        big = r["big"]
        y = 3
        if r.get("num") and big_width(big, 2) <= hw and p.h >= 12:
            draw_big(p, y, max(0, (hw - big_width(big, 2)) // 2), big, A("acc"), 2)
            y += 6
        else:
            p.put(y + 1, max(0, (hw - len(big)) // 2), _clip(big, hw), A("acc"))
            y += 3
        p.put(y, 0, _clip(r["expr"], hw), A("title"))
        for line in _wrap(r["detail"], max(1, hw))[: max(0, p.h - y - 1)]:
            y += 1
            p.put(y, 0, line, A("norm"))
        if hw >= p.w:
            return
        hx = hw + 2
        p.vline(3, hw, p.h - 3, A("box"))
        p.put(3, hx, "History", A("title"))
        for i, h in enumerate(self.hist[: max(0, p.h - 4)]):
            p.put(4 + i, hx, _clip(h["expr"], 12).ljust(13), A("dim"))
            p.put(4 + i, hx + 13, _clip(h["big"], max(1, p.w - hx - 13)), A("hi") if i == 0 else A("norm"))


# =========================================================================== Char Table
CTRL_NAMES = ["NUL", "SOH", "STX", "ETX", "EOT", "ENQ", "ACK", "BEL", "BS", "TAB", "LF", "VT", "FF", "CR",
              "SO", "SI", "DLE", "DC1", "DC2", "DC3", "DC4", "NAK", "SYN", "ETB", "CAN", "EM", "SUB", "ESC",
              "FS", "GS", "RS", "US", "SPC"]
CTRL_LONG = ["null", "start of heading", "start of text", "end of text", "end of transmission", "enquiry",
             "acknowledge", "bell", "backspace", "horizontal tab", "line feed (newline)", "vertical tab",
             "form feed", "carriage return", "shift out", "shift in", "data link escape", "device control 1 (XON)",
             "device control 2", "device control 3 (XOFF)", "device control 4", "negative acknowledge",
             "synchronous idle", "end of transmission block", "cancel", "end of medium", "substitute",
             "escape", "file separator", "group separator", "record separator", "unit separator", "space"]
SAFE_GLYPHS = set("┌┐└┘─│├┤┬┴┼█▀▄░▒▓")
EXTRA_GLYPHS = "■□▪▫▲►▼◄△▽◆◇○●◎★☆♥♦♣♠♪♫✓✗·•…←↑→↓↔°±×÷"


class CharTable(App):
    name = "Char Table"
    icon = ("A 41 ", "a 61 ")
    cat = "Tools"
    desc = "ASCII table plus box-drawing and block glyphs"
    interval = 1.0
    hints = (("Tab", "Page"), ("Arrows", "Move"), ("PgUp/PgDn", "Scroll"))
    PAGES = ["ASCII 0-127", "Latin-1 128-255", "Box & blocks"]

    def __init__(self, os_):
        super().__init__(os_)
        self.page = 0
        self.sel = [65, 0, 0]
        self.top = 0
        self.cols = 4
        self.vrows = 10
        self.codes = [list(range(128)), list(range(128, 256)),
                      list(range(0x2500, 0x25A0)) + [ord(ch) for ch in EXTRA_GLYPHS]]

    def label(self, cp):
        if cp < 33:
            return CTRL_NAMES[cp]
        if cp == 127:
            return "DEL"
        if 128 <= cp < 160:
            return "C1"
        if cp == 160:
            return "NBSP"
        if cp == 173:
            return "SHY"
        return chr(cp)

    def long_name(self, cp):
        if cp < 33:
            return CTRL_LONG[cp]
        if cp == 127:
            return "delete"
        if 128 <= cp < 160:
            return "C1 control character"
        return unicodedata.name(chr(cp), "unnamed").lower()

    def key(self, k):
        codes = self.codes[self.page]
        i = self.sel[self.page]
        n = len(codes)
        if k == 9:
            self.page = (self.page + 1) % len(self.PAGES)
            self.top = 0
            return True
        if k == curses.KEY_BTAB:
            self.page = (self.page - 1) % len(self.PAGES)
            self.top = 0
            return True
        if k == curses.KEY_LEFT:
            i -= 1
        elif k == curses.KEY_RIGHT:
            i += 1
        elif k == curses.KEY_UP:
            i -= self.cols
        elif k == curses.KEY_DOWN:
            i += self.cols
        elif k == curses.KEY_PPAGE:
            i -= self.cols * max(1, self.vrows - 1)
        elif k == curses.KEY_NPAGE:
            i += self.cols * max(1, self.vrows - 1)
        elif k == curses.KEY_HOME:
            i = 0
        elif k == curses.KEY_END:
            i = n - 1
        else:
            return False
        self.sel[self.page] = max(0, min(n - 1, i))
        return True

    def click(self, idx):
        self.sel[self.page] = idx

    def draw(self, c):
        A = self.A
        x = 0
        for i, nm in enumerate(self.PAGES):
            lab = " %s " % nm
            c.put(0, x, lab, A("sel") if i == self.page else A("dim"))
            c.hit(0, x, 1, len(lab), ("call", lambda i=i: self._page(i)))
            x += len(lab) + 1
        codes = self.codes[self.page]
        sel = self.sel[self.page]
        dh = 4
        p = self.panel(c, 1, 0, max(3, c.h - 1 - dh), c.w, self.PAGES[self.page], True)
        glyph = self.page == 2
        cellw = 4 if glyph else 12
        lab_w = 6 if glyph else 0
        maxc = 16 if glyph else 8
        self.cols = cols = max(1, min(maxc, (p.w - lab_w) // cellw))
        rows = int(math.ceil(len(codes) / float(cols)))
        self.vrows = max(1, p.h)
        srow = sel // cols
        if srow < self.top:
            self.top = srow
        if srow >= self.top + self.vrows:
            self.top = srow - self.vrows + 1
        self.top = max(0, min(self.top, max(0, rows - self.vrows)))
        for r in range(self.top, min(rows, self.top + self.vrows)):
            y = r - self.top
            if glyph:
                p.put(y, 0, "%04X" % codes[min(len(codes) - 1, r * cols)], A("dim"))
            for j in range(cols):
                idx = r * cols + j
                if idx >= len(codes):
                    break
                cp = codes[idx]
                xx = lab_w + j * cellw
                is_sel = idx == sel
                if glyph:
                    ch = chr(cp)
                    role = "acc" if ch in SAFE_GLYPHS else "norm"
                    p.put(y, xx, " %s " % ch, A("sel") if is_sel else A(role))
                else:
                    lab = self.label(cp)
                    txt = "%3d %02X %-4s" % (cp, cp, lab)
                    if is_sel:
                        p.put(y, xx, txt, A("sel"))
                    else:
                        p.put(y, xx, "%3d" % cp, A("dim"))
                        p.put(y, xx + 4, "%02X" % cp, A("acc"))
                        p.put(y, xx + 7, lab, A("warn") if len(lab) > 1 else A("hi"))
                p.hit(y, xx, 1, cellw, ("call", lambda idx=idx: self.click(idx)))
        # detail panel
        cp = codes[sel]
        q = self.panel(c, c.h - dh, 0, dh, c.w, "U+%04X" % cp)
        shown = self.label(cp)
        q.put(0, 0, shown, A("hi"))
        q.put(0, 6, self.long_name(cp), A("acc"))
        info = "dec %d   hex 0x%X   oct 0o%o   bin %s" % (cp, cp, cp, bin(cp)[2:].zfill(8))
        if cp < 256:
            info += "   html &#%d;" % cp
        q.put(1, 0, _clip(info, q.w), A("norm"))
        if not glyph and 0 < cp < 27:
            q.right(0, "Ctrl+%s" % chr(64 + cp), A("dim"))
        if glyph:
            note = "safe on Pi console" if chr(cp) in SAFE_GLYPHS else (
                "may not show on Pi console" if GL.mode == "safe" else "")
            if note and len(self.long_name(cp)) + len(note) + 8 <= q.w:
                q.right(0, note, A("dim"))

    def _page(self, i):
        self.page = i
        self.top = 0


# =========================================================================== Colors
BASIC_NAMES = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
_SYS16 = [(0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0), (0, 0, 128), (128, 0, 128), (0, 128, 128),
          (192, 192, 192), (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0), (0, 0, 255),
          (255, 0, 255), (0, 255, 255), (255, 255, 255)]


def xterm_rgb(n):
    if n < 16:
        return _SYS16[n]
    if n < 232:
        n -= 16
        lv = [0, 95, 135, 175, 215, 255]
        return (lv[n // 36], lv[(n // 6) % 6], lv[n % 6])
    v = 8 + (n - 232) * 10
    return (v, v, v)


class Colors(App):
    name = "Colors"
    icon = ("█▓▒░ ", "░▒▓█ ")
    cat = "Tools"
    desc = "Theme colours and the terminal's colour palette"
    interval = 1.0
    hints = (("Tab", "Page"), ("Arrows", "Pick colour"))
    PAGES = ["Theme", "Palette"]

    def __init__(self, os_):
        super().__init__(os_)
        self.page = 0
        self.sel = 196

    def caps(self):
        try:
            return curses.COLORS if curses.has_colors() else 0, curses.COLOR_PAIRS
        except (AttributeError, curses.error):
            return 0, 0

    def pair_range(self, count):
        """Pick spare pair numbers that never touch the theme's pairs (1-16)."""
        _ncol, npairs = self.caps()
        top = min(npairs, 256)
        per = min(count, max(0, top - 33))
        if per <= 0:
            return 0, 0
        base = 64 if top >= 64 + per else top - per
        return base, per

    def key(self, k):
        ncol, _ = self.caps()
        n = min(256, ncol) or 8
        if k == 9 or k == curses.KEY_BTAB:
            self.page = 1 - self.page
            return True
        if self.page != 1:
            return False
        cols = 16 if n > 16 else 8
        if k == curses.KEY_LEFT:
            self.sel -= 1
        elif k == curses.KEY_RIGHT:
            self.sel += 1
        elif k == curses.KEY_UP:
            self.sel -= cols
        elif k == curses.KEY_DOWN:
            self.sel += cols
        elif k == curses.KEY_PPAGE:
            self.sel -= 128
        elif k == curses.KEY_NPAGE:
            self.sel += 128
        else:
            return False
        self.sel = max(0, min(n - 1, self.sel))
        return True

    def draw(self, c):
        A = self.A
        x = 0
        for i, nm in enumerate(self.PAGES):
            lab = " %s " % nm
            c.put(0, x, lab, A("sel") if i == self.page else A("dim"))
            c.hit(0, x, 1, len(lab), ("call", lambda i=i: setattr(self, "page", i)))
            x += len(lab) + 1
        ncol, npairs = self.caps()
        caps = "TERM=%s  colours %d  pairs %d " % (os.environ.get("TERM", "?"), ncol, npairs)
        if x + len(caps) + 2 <= c.w:
            c.right(0, caps, A("dim"))
        if self.page == 0:
            self.draw_theme(c.sub(1, 0, c.h - 1, c.w))
        else:
            self.draw_palette(c.sub(1, 0, c.h - 1, c.w))

    def draw_theme(self, c):
        A = self.A
        th = getattr(self.A, "name", "?")
        rich = getattr(self.A, "rich", False)
        p = self.panel(c, 0, 0, c.h, c.w, "Theme '%s' (%s mode)" % (th, "256-colour" if rich else "8-colour"), True)
        half = (len(ROLES) + 1) // 2
        colw = max(20, p.w // 2)
        for i, role in enumerate(ROLES):
            col, r = divmod(i, half)
            if r >= p.h:
                continue
            xx = col * colw
            p.put(r, xx, role.ljust(8), A("dim"))
            p.put(r, xx + 8, " Sample text 123 ", A(role))
        y = half + 1
        if y < p.h:
            p.put(y, 0, "Attributes:", A("dim"))
            xx = 12
            for lab, at in (("bold", curses.A_BOLD), ("dim", curses.A_DIM), ("underline", curses.A_UNDERLINE),
                            ("reverse", curses.A_REVERSE), ("standout", curses.A_STANDOUT)):
                p.put(y, xx, lab, A("norm") | at)
                xx += len(lab) + 2
        y += 2
        if y < p.h:
            t = THEMES.get(th, {})
            if rich and t:
                p.put(y, 0, "Palette numbers: " + "  ".join("%s=%s" % (k, t[k]) for k in
                                                         ("bg", "fg", "acc", "acc2", "ok", "warn", "err")), A("dim"))
            else:
                p.put(y, 0, "The Pi console has 8 colours; over SSH with xterm-256color you get 256.", A("dim"))
        if y + 1 < p.h:
            p.put(y + 1, 0, "Change the theme in Settings.  Tab shows the palette.", A("dim"))

    def draw_palette(self, c):
        A = self.A
        ncol, _ = self.caps()
        n = min(256, ncol)
        p = self.panel(c, 0, 0, c.h, c.w, "Palette", True)
        if n < 8:
            p.put(0, 0, "This terminal reports no colour support.", A("warn"))
            return
        cols = 16 if n > 16 else 8
        per_page = min(n, 128)
        base, avail = self.pair_range(per_page)
        if avail <= 0:
            p.put(0, 0, "Not enough colour pairs to draw a palette here.", A("warn"))
            return
        per_page = min(per_page, avail)
        self.sel = max(0, min(n - 1, self.sel))
        start = (self.sel // per_page) * per_page
        end = min(n, start + per_page)
        cw = max(2, min(5, (p.w - 1) // cols))
        black, white = (16, 231) if n >= 256 else (curses.COLOR_BLACK, curses.COLOR_WHITE)
        for idx in range(start, end):
            r, g, b = xterm_rgb(idx) if n >= 16 else _SYS16[idx]
            if n < 16:
                light = idx in (2, 3, 6, 7)
            else:
                light = (r * 299 + g * 587 + b * 114) / 1000 > 128
            pair = base + (idx - start)
            try:
                curses.init_pair(pair, black if light else white, idx)
                attr = curses.color_pair(pair)
            except (curses.error, ValueError, OverflowError):
                attr = A("norm")
            row, col = divmod(idx - start, cols)
            y = row
            xx = col * cw
            if y >= p.h - 3:
                continue
            txt = ("%d" % idx).rjust(cw - 1)[:cw - 1] + " " if cw >= 4 else " " * cw
            if idx == self.sel:
                txt = ("[" + ("%d" % idx)[: cw - 2] + "]").rjust(cw)[:cw] if cw >= 4 else GL.arrow * cw
                attr |= curses.A_BOLD
            p.put(y, xx, txt, attr)
            p.hit(y, xx, 1, cw, ("call", lambda i=idx: setattr(self, "sel", i)))
        r, g, b = xterm_rgb(self.sel) if n >= 16 else _SYS16[self.sel]
        y = p.h - 2
        name = BASIC_NAMES[self.sel % 8] if self.sel < 16 else ("grey" if self.sel >= 232 else "cube")
        info = "colour %d  %s  ~#%02x%02x%02x" % (self.sel, name, r, g, b)
        th = THEMES.get(getattr(self.A, "name", ""), {})
        used = [k for k in ("bg", "fg", "dim", "acc", "acc2", "box", "bar", "ok", "warn", "err")
                if th.get(k) == self.sel] if n >= 256 else []
        if used:
            info += "   used by theme for: " + ", ".join(used)
        p.put(y, 0, _clip(info, p.w), A("hi"))
        if n > per_page:
            p.put(y + 1, 0, "Showing %d-%d of %d   PgUp/PgDn for more" % (start, end - 1, n), A("dim"))
        elif n < 256:
            p.put(y + 1, 0, _clip("%d colours. Use xterm-256color (e.g. over SSH) for the full 256." % n, p.w), A("dim"))


APPS = [HexView, Bases, Encoder, Regex, Journal, Habits, Budget, Contacts, Countdown, Flashcards,
        Morse, Dice, CharTable, Colors]
