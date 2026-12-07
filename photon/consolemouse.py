"""Mouse on the Pi's own screen, read straight from gpm (the Linux console mouse service).

Through ncurses, gpm keeps "drag" for itself: if the mouse moves even slightly while the button is
down, gpm starts highlighting text and PhotonOS never hears about the click. Talking to gpm directly
lets PhotonOS take presses and drags, so clicks always arrive and no white selection appears.
Hold Shift to select text the old way.

gpm only talks to a program if its user owns the console device (/dev/ttyN). When it doesn't, gpm
accepts the connection and then silently hangs up, and goes on selecting text. Then PhotonOS reads
the mouse itself from /dev/input (the Pi's normal user is in the "input" group), takes it for
itself so gpm can't select text, and draws its own pointer.
"""
import curses
import fcntl
import glob
import os
import re
import select
import socket
import struct
import sys

GPMCTL = "/dev/gpmctl"
GPM_MOVE, GPM_DRAG, GPM_DOWN, GPM_UP = 1, 2, 4, 8
GPM_B_RIGHT, GPM_B_MIDDLE, GPM_B_LEFT, GPM_B_UP, GPM_B_DOWN = 1, 2, 4, 16, 32
SHIFT_MODS = (1 << 0) | (1 << 4) | (1 << 5)          # KG_SHIFT, KG_SHIFTL, KG_SHIFTR

NO_NCURSES_GPM = "photonos-reads-gpm-itself"   # a terminal name no ncurses will match

CONNECT = struct.Struct("@HHHHii")                     # Gpm_Connect
EVENT = struct.Struct("@BBHhhhhiiihh")                 # Gpm_Event
INPUT_EVENT = struct.Struct("@llHHi")                  # struct input_event (64-bit time)
EVIOCGRAB = 0x40044590
EV_KEY, EV_REL = 1, 2
REL_X, REL_Y, REL_WHEEL = 0, 1, 8
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112

last_problem = ""      # why the mouse couldn't be set up, for photon --mouse-test


def console_number():
    try:
        m = re.match(r"^/dev/tty(\d+)$", os.ttyname(sys.__stdout__.fileno()))
    except (OSError, AttributeError, ValueError):
        return None
    return int(m.group(1)) if m else None


def tty_name():
    try:
        return os.ttyname(sys.__stdout__.fileno())
    except (OSError, AttributeError, ValueError):
        return "?"


class GpmMouse:
    kind = "gpm"

    def __init__(self, sock):
        self.sock = sock
        self.buf = b""
        self.pointer = None
        self.moved = False

    @classmethod
    def connect(cls):
        """A connection to gpm, or None when there's no gpm or this isn't a Linux console."""
        if os.environ.get("TERM") != "linux" or not os.path.exists(GPMCTL):
            return None
        vc = console_number()
        if vc is None:
            return None
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(1)
            s.connect(GPMCTL)
            # we take everything, moves too, and draw the pointer ourselves: gpm's own pointer gets
            # wiped out whenever PhotonOS repaints, so it seemed to vanish at random.
            # With Shift held, gpm gets everything, so Shift+drag still selects text.
            s.sendall(CONNECT.pack(GPM_DOWN | GPM_UP | GPM_DRAG | GPM_MOVE, 0, 0,
                                   0xFFFF & ~SHIFT_MODS, os.getpid(), vc))
            s.setblocking(False)
            # gpm turns a client away by hanging up straight after reading the request (one it
            # accepts gets the pointer's position, or nothing yet)
            r, _w, _x = select.select([s], [], [], 0.15)
            if r and not s.recv(1, socket.MSG_PEEK):
                s.close()
                global last_problem
                last_problem = "gpm refused: %s isn't owned by this user" % tty_name()
                return None
            return cls(s)
        except OSError:
            return None

    def fileno(self):
        return self.sock.fileno()

    def all_fds(self):
        return [self.sock.fileno()]

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def read(self):
        """Pending events as PhotonOS mouse tuples ("mouse", y, x, curses button state), or None
        when gpm has gone away (stopped or restarted)."""
        try:
            while True:
                chunk = self.sock.recv(4096)
                if not chunk:
                    return None
                self.buf += chunk
        except (BlockingIOError, InterruptedError):
            pass
        except OSError:
            return None
        out = []
        while len(self.buf) >= EVENT.size:
            ev = EVENT.unpack(self.buf[:EVENT.size])
            self.buf = self.buf[EVENT.size:]
            pos = (max(0, ev[6] - 1), max(0, ev[5] - 1))
            if pos != self.pointer:
                self.pointer = pos
                self.moved = True
            ev = convert(ev)
            if ev:
                out.append(ev)
        return out


def _mouse_devices():
    """/dev/input/eventN devices that move like a mouse (relative X and Y)."""
    out = []
    for d in sorted(glob.glob("/sys/class/input/event*")):
        try:
            with open(os.path.join(d, "device/capabilities/rel")) as f:
                rel = int(f.read().split()[-1], 16)
        except (OSError, ValueError, IndexError):
            continue
        if rel & 3 == 3:
            out.append("/dev/input/" + os.path.basename(d))
    return out


def _cell_pixels(rows, cols):
    """How many mouse counts make one character cell: the screen's pixels per cell."""
    try:
        with open("/sys/class/graphics/fb0/virtual_size") as f:
            w, h = (int(v) for v in f.read().strip().split(","))
        return max(4, w // max(1, cols)), max(8, h // max(1, rows))
    except (OSError, ValueError):
        return 10, 20


class EvdevMouse:
    """The mouse read straight from the kernel. Used when gpm won't talk to us."""
    kind = "direct"

    def __init__(self, fds):
        self.fds = fds
        self.buf = {fd: b"" for fd in fds}
        self.rows, self.cols = self._size()
        self.cw, self.ch = _cell_pixels(self.rows, self.cols)
        self.px, self.py = self.cols * self.cw // 2, self.rows * self.ch // 2
        self.pointer = (self.rows // 2, self.cols // 2)
        self.moved = False

    @staticmethod
    def _size():
        try:
            sz = os.get_terminal_size(sys.__stdout__.fileno())
            return sz.lines, sz.columns
        except (OSError, AttributeError, ValueError):
            return 25, 80

    @classmethod
    def connect(cls):
        global last_problem
        if os.environ.get("TERM") != "linux" or console_number() is None:
            return None
        devs = _mouse_devices()
        fds = []
        denied = False
        for path in devs:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            except PermissionError:
                denied = True
                continue
            except OSError:
                continue
            try:
                fcntl.ioctl(fd, EVIOCGRAB, 1)    # ours alone: gpm stops selecting text
            except OSError:
                pass
            fds.append(fd)
        if not fds:
            if denied:
                last_problem += "; no permission for /dev/input (add your user to the 'input' group)"
            elif not devs:
                last_problem += "; no mouse found in /dev/input"
            return None
        return cls(fds)

    def fileno(self):
        return self.fds[0]

    def all_fds(self):
        return list(self.fds)

    def close(self):
        for fd in self.fds:
            try:
                fcntl.ioctl(fd, EVIOCGRAB, 0)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass
        self.fds = []

    def read(self):
        rows, cols = self._size()
        if (rows, cols) != (self.rows, self.cols):
            self.rows, self.cols = rows, cols
            self.cw, self.ch = _cell_pixels(rows, cols)
        out = []
        alive = 0
        for fd in list(self.fds):
            try:
                while True:
                    chunk = os.read(fd, INPUT_EVENT.size * 64)
                    if not chunk:
                        break
                    self.buf[fd] += chunk
            except (BlockingIOError, InterruptedError):
                pass
            except OSError:                       # unplugged
                self.fds.remove(fd)
                try:
                    os.close(fd)
                except OSError:
                    pass
                continue
            alive += 1
            b = self.buf[fd]
            n = len(b) // INPUT_EVENT.size * INPUT_EVENT.size
            for i in range(0, n, INPUT_EVENT.size):
                _s, _u, etype, code, value = INPUT_EVENT.unpack_from(b, i)
                ev = self._event(etype, code, value)
                if ev:
                    out.append(ev)
            self.buf[fd] = b[n:]
        if not alive:
            return None
        return out

    def _event(self, etype, code, value):
        y, x = self.pointer
        if etype == EV_REL:
            if code == REL_X:
                self.px = min(max(0, self.px + value), self.cols * self.cw - 1)
            elif code == REL_Y:
                self.py = min(max(0, self.py + value), self.rows * self.ch - 1)
            elif code == REL_WHEEL and value:
                return ("mouse", y, x, getattr(curses, "BUTTON4_PRESSED" if value > 0 else "BUTTON5_PRESSED", 0))
            new = (self.py // self.ch, self.px // self.cw)
            if new != self.pointer:
                self.pointer = new
                self.moved = True
        elif etype == EV_KEY and value == 1:
            if code == BTN_LEFT:
                return ("mouse", y, x, curses.BUTTON1_PRESSED)
            if code == BTN_RIGHT:
                return ("mouse", y, x, getattr(curses, "BUTTON3_PRESSED", 0))
        return None


def connect():
    """The best way to hear the mouse on the Pi's own screen: gpm, or the mouse device itself."""
    global last_problem
    last_problem = ""
    m = None
    if os.path.exists(GPMCTL):
        m = GpmMouse.connect()
    else:
        last_problem = "gpm isn't running"
    return m or EvdevMouse.connect()


def convert(ev):
    buttons, _mods, _vc, _dx, _dy, x, y, etype, _clicks, _margin, _wdx, wdy = ev
    b = 0
    if wdy > 0 or (etype & GPM_DOWN and buttons & GPM_B_UP):
        b = getattr(curses, "BUTTON4_PRESSED", 0)     # wheel up
    elif wdy < 0 or (etype & GPM_DOWN and buttons & GPM_B_DOWN):
        b = getattr(curses, "BUTTON5_PRESSED", 0)     # wheel down
    elif etype & GPM_DOWN:
        if buttons & GPM_B_LEFT:
            b = curses.BUTTON1_PRESSED
        elif buttons & GPM_B_RIGHT:
            b = getattr(curses, "BUTTON3_PRESSED", 0)
    if not b:
        return None                                   # releases and drags: nothing to do
    return ("mouse", max(0, y - 1), max(0, x - 1), b)  # gpm counts from 1


def diagnose(seconds=20):
    """photon --mouse-test: show what the mouse is doing on this console."""
    import time
    print("PhotonOS mouse test")
    print("  TERM            %s" % os.environ.get("TERM"))
    tty = tty_name()
    try:
        import pwd
        owner = pwd.getpwuid(os.stat(tty).st_uid).pw_name
    except (OSError, KeyError, ImportError):
        owner = "?"
    print("  terminal        %s (owned by %s)" % (tty, owner))
    print("  console number  %s" % console_number())
    print("  gpm socket      %s" % ("found" if os.path.exists(GPMCTL) else "missing"))
    print("  mouse devices   %s" % (", ".join(_mouse_devices()) or "none"))
    m = connect()
    if last_problem:
        print("  note            %s" % last_problem.lstrip("; "))
    print("  using           %s" % (m.kind if m else "NOTHING - the mouse can't work"))
    if not m:
        return
    print("\nClick, move and scroll for %d seconds (Ctrl+C stops). Nothing should get highlighted.\n" % seconds)
    end = time.time() + seconds
    try:
        while time.time() < end:
            fds = m.all_fds() if hasattr(m, "all_fds") else [m.fileno()]
            r, _w, _x = select.select(fds, [], [], 0.5)
            if not r:
                continue
            evs = m.read()
            if evs is None:
                print("  the mouse connection closed")
                break
            for _tag, y, x, b in evs:
                name = {curses.BUTTON1_PRESSED: "left click", getattr(curses, "BUTTON3_PRESSED", -1): "right click",
                        getattr(curses, "BUTTON4_PRESSED", -2): "wheel up",
                        getattr(curses, "BUTTON5_PRESSED", -3): "wheel down"}.get(b, "button %d" % b)
                sys.stdout.write("\n" if getattr(m, "_shown", 0) else ""); m._shown = 0
                print("  %-11s at row %d, column %d" % (name, y + 1, x + 1))
            if getattr(m, "moved", False):
                m.moved = False
                m._shown = 1
                sys.stdout.write("\r  pointer at row %d, column %d   " % (m.pointer[0] + 1, m.pointer[1] + 1))
                sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    m.close()
    print("\nDone.")
