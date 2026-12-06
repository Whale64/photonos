"""The address bar shown above the Web browser (surf) in the split layout.

surf keeps its current address in the X property _SURF_URI and loads whatever is put in _SURF_GO
(that's how its own Ctrl+G works), so the bar talks to it with xprop; back/forward/reload are sent
as keys with xdotool.
"""
import curses
import os
import re
import subprocess
import sys
import time

from .core import GL, Canvas, Config, LineEdit, Theme, is_enter, KEY_ESC


def sh(args, timeout=2):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def prop(xid, name):
    out = sh(["xprop", "-id", xid, name])
    if "=" not in out:
        return ""
    val = out.split("=", 1)[1].strip()
    if val.startswith('"') and val.endswith('"'):
        val = val[1:-1]
    return val.replace('\\"', '"')


def parse_title(t):
    """surf's window title is "[42%] <toggle flags>:<page flags> | <page title>"."""
    m = re.match(r"^\[(\d+)%\]\s*", t)
    loading = m.group(1) if m else None
    rest = t[m.end():] if m else t
    title = rest.split(" | ", 1)[1].strip() if " | " in rest else rest.strip()
    if loading:
        return "Loading %s%%  %s" % (loading, title)
    return title or "(untitled page)"


class Bar:
    def __init__(self, scr, xid_file):
        self.scr = scr
        self.xid_file = xid_file
        self.cfg = Config()
        self.theme = Theme()
        self.theme.apply(self.cfg["theme"])
        GL.apply(self.cfg["glyphs"])
        try:
            scr.bkgd(" ", self.theme("norm"))
        except curses.error:
            pass
        self.xid = ""
        self.url = ""
        self.title = "Loading..."
        self.edit = None           # LineEdit while typing
        self.buttons = []
        self.last_poll = 0

    def A(self, r):
        return self.theme(r)

    # ------------------------------------------------------------- surf
    def find_xid(self):
        if self.xid:
            return self.xid
        try:
            with open(self.xid_file) as f:
                line = f.readline().strip()
            if line.isdigit():
                self.xid = hex(int(line))
                return self.xid
        except OSError:
            pass
        # surf may not have printed its id yet (output buffering): find its window instead
        if time.time() - getattr(self, "_last_search", 0) > 1:
            self._last_search = time.time()
            for wid in sh(["xdotool", "search", "--class", "surf"]).split():
                if wid.isdigit() and prop(hex(int(wid)), "_SURF_URI"):
                    self.xid = hex(int(wid))
                    break
        return self.xid

    def poll(self):
        if not self.find_xid() or time.time() - self.last_poll < 0.7:
            return
        self.last_poll = time.time()
        u = prop(self.xid, "_SURF_URI")
        if u:
            self.url = u
        t = prop(self.xid, "_NET_WM_NAME") or prop(self.xid, "WM_NAME")
        if t:
            self.title = parse_title(t)

    def go(self, text):
        from .apps.web import to_url
        if self.find_xid():
            sh(["xprop", "-id", self.xid, "-f", "_SURF_GO", "8u", "-set", "_SURF_GO", to_url(text)])
            self.url = to_url(text)
            self.title = "Loading..."
        self.focus_page()

    def key_to_page(self, keys):
        if self.find_xid():
            sh(["xdotool", "key", "--window", str(int(self.xid, 16)), keys])

    def focus_page(self):
        self.edit = None
        sh(["swaymsg", '[shell="xwayland"] focus'])

    # ------------------------------------------------------------- drawing
    def draw(self):
        A = self.A
        H, W = self.scr.getmaxyx()
        self.scr.erase()
        c = Canvas(self.scr, 0, 0, H, W)
        self.buttons = []
        x = 1
        for label, action in ((" %s " % GL.larrow, "back"), (" %s " % GL.arrow, "forward"), (" R ", "reload")):
            c.put(0, x, label, A("selbar"))
            self.buttons.append((0, x, x + len(label), action))
            x += len(label) + 1
        go = " Go "
        fw = max(10, W - x - len(go) - 3)
        if self.edit:
            self.edit.draw(c, 0, x, fw, A("sel"), A("hi"), True)
        else:
            shown = self.url or "type an address or search"
            secure = shown.startswith("https://")
            c.put(0, x, " " * fw, A("bar"))
            c.put(0, x + 1, ((GL.check + " ") if secure else "") + shown[: fw - 4], A("norm") if self.url else A("dim"))
        self.buttons.append((0, x, x + fw, "edit"))
        gx = x + fw + 1
        c.put(0, gx, go, A("sel") if self.edit else A("selbar"))
        self.buttons.append((0, gx, gx + len(go), "go"))
        if H > 1:
            hint = "Enter: go   Esc: back to page" if self.edit else "Ctrl+G or click to type an address"
            c.put(1, 1, self.title[: max(0, W - len(hint) - 4)], A("acc2"))
            c.right(1, hint, A("dim"), 1)
        self.scr.noutrefresh()
        curses.doupdate()

    # ------------------------------------------------------------- input
    def start_edit(self):
        if not self.edit:
            self.edit = LineEdit(self.url, select=True)

    def click(self, y, x):
        for by, x0, x1, action in self.buttons:
            if y == by and x0 <= x < x1:
                if action == "back":
                    self.key_to_page("ctrl+h")
                elif action == "forward":
                    self.key_to_page("ctrl+l")
                elif action == "reload":
                    self.key_to_page("ctrl+r")
                elif action == "edit":
                    self.start_edit()
                elif action == "go" and self.edit:
                    self.go(self.edit.text)
                return

    def run(self):
        curses.curs_set(0)
        curses.mousemask(curses.BUTTON1_PRESSED | curses.BUTTON1_CLICKED)
        sys.stdout.write("\033[?1004h")      # ask foot to tell us when the bar gets focus
        sys.stdout.flush()
        self.scr.keypad(True)
        self.scr.timeout(500)
        while True:
            self.poll()
            try:
                self.draw()
            except curses.error:
                pass
            try:
                k = self.scr.get_wch()
            except curses.error:              # no key within the timeout
                continue
            if k == -1 or k is None:
                continue
            if isinstance(k, str) and len(k) == 1 and (ord(k) < 32 or ord(k) == 127):
                k = ord(k)                        # control keys as numbers, like the rest of PhotonOS
            if k == curses.KEY_MOUSE:
                try:
                    _i, mx, my, _z, _b = curses.getmouse()
                    self.click(my, mx)
                except curses.error:
                    pass
                continue
            if isinstance(k, int) and k > 255:
                name = curses.keyname(k) if hasattr(curses, "keyname") else b""
                if name == b"kxIN":                # focus in (newer ncurses decodes it for us)
                    self.start_edit()
                    continue
                if name == b"kxOUT":
                    self.edit = None
                    continue
            if k == KEY_ESC:
                self.scr.timeout(30)
                try:
                    k2 = self.scr.get_wch()
                    k3 = self.scr.get_wch() if k2 == "[" else None
                except curses.error:
                    k2 = k3 = None
                self.scr.timeout(500)
                if k2 == "[" and k3 == "I":       # focus in: ready to type
                    self.start_edit()
                    continue
                if k2 == "[" and k3 == "O":       # focus out
                    self.edit = None
                    continue
                self.focus_page()                 # plain Esc
                continue
            if self.edit is None:
                self.start_edit()
            if is_enter(k):
                self.go(self.edit.text)
            else:
                self.edit.key(k)


def main(xid_file):
    os.environ.setdefault("ESCDELAY", "25")
    try:
        curses.wrapper(lambda scr: Bar(scr, xid_file).run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main(sys.argv[1])
