"""Mouse on the Pi's own screen, read straight from gpm (the Linux console mouse service).

Through ncurses, gpm keeps "drag" for itself: if the mouse moves even slightly while the button is
down, gpm starts highlighting text and PhotonOS never hears about the click. Talking to gpm directly
lets PhotonOS take presses and drags, so clicks always arrive and no white selection appears.
Hold Shift to select text the old way.
"""
import curses
import os
import re
import socket
import struct
import sys

GPMCTL = "/dev/gpmctl"
GPM_MOVE, GPM_DRAG, GPM_DOWN, GPM_UP = 1, 2, 4, 8
GPM_B_RIGHT, GPM_B_MIDDLE, GPM_B_LEFT, GPM_B_UP, GPM_B_DOWN = 1, 2, 4, 16, 32
SHIFT_MODS = (1 << 0) | (1 << 4) | (1 << 5)          # KG_SHIFT, KG_SHIFTL, KG_SHIFTR

CONNECT = struct.Struct("@HHHHii")                     # Gpm_Connect
EVENT = struct.Struct("@BBHhhhhiiihh")                 # Gpm_Event


def console_number():
    try:
        m = re.match(r"^/dev/tty(\d+)$", os.ttyname(sys.__stdout__.fileno()))
    except (OSError, AttributeError, ValueError):
        return None
    return int(m.group(1)) if m else None


class GpmMouse:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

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
            # we take presses, releases and drags; gpm keeps drawing the pointer (moves).
            # With Shift held, gpm gets everything, so Shift+drag still selects text.
            s.sendall(CONNECT.pack(GPM_DOWN | GPM_UP | GPM_DRAG, GPM_MOVE, 0,
                                   0xFFFF & ~SHIFT_MODS, os.getpid(), vc))
            s.setblocking(False)
            return cls(s)
        except OSError:
            return None

    def fileno(self):
        return self.sock.fileno()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def read(self):
        """Pending events as PhotonOS mouse tuples ("mouse", y, x, curses button state)."""
        try:
            while True:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                self.buf += chunk
        except (BlockingIOError, InterruptedError):
            pass
        except OSError:
            return []
        out = []
        while len(self.buf) >= EVENT.size:
            ev = EVENT.unpack(self.buf[:EVENT.size])
            self.buf = self.buf[EVENT.size:]
            ev = convert(ev)
            if ev:
                out.append(ev)
        return out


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
