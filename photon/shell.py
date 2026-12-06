"""The PhotonOS shell: window manager, home launcher, palette, dialogs and main loop."""
import curses
import datetime
import os
import random
import subprocess
import sys
import threading
import time
import traceback

from . import consolefont, consolemouse, core
from .core import (GL, HITS, KEY_ESC, LOGO, Canvas, Config, LineEdit, ListView, Theme, big_width,
                   ctrl, data_path, draw_big, fmt_bytes, fmt_dur, is_back, is_char, is_enter)
from .sysinfo import SysInfo

CATS = ["Favorites", "All", "System", "Network", "Tools", "Fun", "Installed", "GUI", "Settings"]

TIPS = [
    "Press / or Ctrl+P to search everything.",
    "Press * on Home to pin an app to Favorites.",
    "You can click anything with the mouse.",
    "Click a selected item again to open it.",
    "F1 shows help for the app you're in.",
    "Esc keeps an app running in the background.",
    "F3 or Ctrl+T switches between running apps.",
    "Ctrl+L locks the screen with a big clock.",
    "Try the Synthwave theme in Settings.",
    "Start typing on the home screen to launch.",
    "Ctrl+Q closes the current app.",
    "GPIO lets you flip pins on the header live.",
    "Check Pi Info for under-voltage warnings.",
    "Tab / Shift+Tab cycles home categories.",
    "Replay the welcome tour any time in Settings.",
]


class Exit(Exception):
    pass


class Shell:
    def __init__(self, scr):
        from . import apps
        self.scr = scr
        self.cfg = Config()
        self.theme = Theme()
        self.sys = SysInfo()
        self.base_registry = list(apps.REGISTRY)
        self.programs = []
        self.registry = list(self.base_registry)
        self.update_available = None
        self._scan_lock = threading.Lock()
        self.tasks = []
        self.current = None
        self.toasts = []
        self.last_input = time.monotonic()
        self.dirty = True
        self.tip = random.choice(TIPS)
        # home state
        self.cat = 0
        self.hsel = 0
        self.htop = 0
        self._grid_cols = 1
        self._grid_rows = 1
        self.task_menu = False
        curses.raw()
        curses.noecho()
        scr.keypad(True)
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        self.apply_look()
        self.set_mouse()
        self.rescan_programs()
        self.auto_update_check()
        try:
            from . import gui
            self.gui_remote = gui.remote_kind()
        except Exception:
            self.gui_remote = None

    # ------------------------------------------------------------- installed programs
    def rescan_programs(self, wait=False):
        """Find installed terminal programs (in the background unless wait=True)."""
        def work():
            from . import programs, gui
            if not self._scan_lock.acquire(blocking=wait):
                return []
            try:
                before = {a.name for a in self.programs}
                progs = programs.scan(self.cfg.data, [a.name for a in self.base_registry])
                try:
                    progs += gui.scan(self.cfg.data, [a.name for a in self.base_registry + progs])
                except Exception as e:
                    self.report(e, "GUI app scan")
                self.programs = progs
                self.registry = self.base_registry + progs
                self.dirty = True
                return [a.name for a in progs if a.name not in before]
            except Exception as e:
                self.report(e, "program scan")
                return []
            finally:
                self._scan_lock.release()
        if wait:
            return work()
        threading.Thread(target=work, daemon=True).start()
        return []

    def add_program(self):
        name = self.prompt("Add a program to Home - name", hint="e.g. My Script")
        name = (name or "").strip()
        if not name:
            return
        if any(a.name.lower() == name.lower() for a in self.base_registry):
            self.toast("%s is already a PhotonOS app: pick another name" % name, "warn", 5)
            return
        cmd = self.prompt("Command to run for " + name, hint="e.g. htop   or   python3 ~/bot.py")
        if not cmd:
            return
        pause = self.confirm("Wait for Enter after it finishes? (for programs that print and exit)")
        custom = [c for c in (self.cfg["custom_apps"] or []) if c.get("name") != name]
        custom.append({"name": name, "cmd": cmd, "pause": pause})
        self.cfg["custom_apps"] = custom
        self.rescan_programs(wait=True)
        if not any(a.name == name for a in self.programs):
            self.toast("Couldn't add %s (is the command empty?)" % name, "err", 5)
            return
        self.cat = CATS.index("Installed")
        self.hsel = self.htop = 0
        self.toast("Added %s to Installed" % name, "ok")

    def remove_program(self, cls):
        if getattr(cls, "source", "") == "custom":
            if not self.confirm("Remove %s from Home?" % cls.name):
                return
            self.cfg["custom_apps"] = [c for c in (self.cfg["custom_apps"] or []) if c.get("name") != cls.name]
        else:
            if not self.confirm("Hide %s from Home? (the program stays installed)" % cls.name):
                return
            self.cfg["hidden_programs"] = list(self.cfg["hidden_programs"] or []) + [cls.name]
        self.rescan_programs(wait=True)
        self.toast("Removed %s" % cls.name)

    # ------------------------------------------------------------- updates
    def auto_update_check(self):
        if not self.cfg["auto_update"]:
            return
        if time.time() - (self.cfg["last_update_check"] or 0) < 6 * 3600:
            latest = self.cfg["latest_seen"]
            from .apps import updater
            if latest and updater.is_newer(latest, core.VERSION):
                self.update_available = latest
            return

        def work():
            from .apps import updater
            rels, err = updater.fetch_releases()
            self.cfg.data["last_update_check"] = time.time()
            stable = updater.latest_stable(rels) if rels else None
            if stable:
                latest = stable["tag"]
                self.cfg.data["latest_seen"] = latest
                if updater.is_newer(latest, core.VERSION):
                    self.update_available = latest
                    self.toast("PhotonOS %s is available - open Updater" % latest, "ok", 8)
            self.cfg.save()
        threading.Thread(target=work, daemon=True).start()

    def restart(self):
        """Re-launch PhotonOS in place (after an update)."""
        import photon
        root = os.path.dirname(os.path.dirname(os.path.abspath(photon.__file__)))
        for t in list(self.tasks):
            self.safe(t.on_close)
        curses.endwin()
        core.reset_console_palette()
        boot = "import sys; sys.path.insert(0, %r); from photon.shell import start; start()" % root
        os.execv(sys.executable, [sys.executable, "-c", boot, "--no-splash"])

    def set_mouse(self):
        gpm = getattr(self, "gpm", None)
        if gpm:
            gpm.close()
            self.gpm = None
        self._ptr = None
        if self.cfg["mouse"] and core.on_vt():
            # The Pi's own screen: read gpm (or the mouse itself) directly so clicks never turn into
            # text selection. ncurses' own gpm link is switched off (NCURSES_GPM_TERMS in start());
            # mousemask(0) goes first anyway, because gpm gives events to the newest client.
            try:
                curses.mousemask(0)
            except curses.error:
                pass
            self.gpm = consolemouse.connect()
            if self.gpm:
                return
        try:
            if self.cfg["mouse"]:
                mask = curses.BUTTON1_PRESSED | getattr(curses, "BUTTON3_PRESSED", 0)
                mask |= getattr(curses, "BUTTON4_PRESSED", 0) | getattr(curses, "BUTTON5_PRESSED", 0)
                curses.mousemask(mask)
                curses.mouseinterval(0)
            else:
                curses.mousemask(0)
        except curses.error:
            pass

    # ------------------------------------------------------------- look & feel
    def apply_look(self):
        self.theme.apply(self.cfg["theme"])
        GL.apply(self.cfg["glyphs"])
        try:
            self.scr.bkgd(" ", self.theme("norm"))
        except curses.error:
            pass
        self.dirty = True

    def toast(self, msg, kind="info", secs=2.8):
        self.toasts.append([msg, kind, time.monotonic() + secs])
        self.toasts = self.toasts[-4:]

    def greeting(self):
        h = datetime.datetime.now().hour
        part = ("night" if h < 5 else "morning" if h < 12 else "afternoon" if h < 18
                else "evening" if h < 23 else "night")
        user = self.cfg["username"] or os.environ.get("USER") or "friend"
        return "Good %s, %s" % (part, user)

    def clock_str(self, secs=False):
        now = datetime.datetime.now()
        if self.cfg["clock24"]:
            return now.strftime("%H:%M:%S" if secs else "%H:%M")
        ampm = "AM" if now.hour < 12 else "PM"     # %p is empty in many locales
        return now.strftime("%I:%M:%S" if secs else "%I:%M").lstrip("0") + " " + ampm

    def fmt_temp(self, t):
        if t is None:
            return "--"
        if self.cfg["temp_unit"] == "F":
            return "%.0f%sF" % (t * 9 / 5 + 32, GL.deg)
        return "%.0f%sC" % (t, GL.deg)

    # ------------------------------------------------------------- input
    ESC_SEQ = {"[A": curses.KEY_UP, "[B": curses.KEY_DOWN, "[C": curses.KEY_RIGHT, "[D": curses.KEY_LEFT,
               "OA": curses.KEY_UP, "OB": curses.KEY_DOWN, "OC": curses.KEY_RIGHT, "OD": curses.KEY_LEFT,
               "[H": curses.KEY_HOME, "[F": curses.KEY_END, "OH": curses.KEY_HOME, "OF": curses.KEY_END,
               "[1~": curses.KEY_HOME, "[4~": curses.KEY_END, "[5~": curses.KEY_PPAGE, "[6~": curses.KEY_NPAGE,
               "[3~": curses.KEY_DC, "[2~": curses.KEY_IC, "[Z": curses.KEY_BTAB,
               "OP": curses.KEY_F1, "OQ": curses.KEY_F0 + 2, "OR": curses.KEY_F0 + 3, "[[A": curses.KEY_F1,
               "[11~": curses.KEY_F1, "[12~": curses.KEY_F0 + 2, "[13~": curses.KEY_F0 + 3, "[21~": curses.KEY_F0 + 10}

    def set_timeout(self, ms):
        self._timeout = ms
        self.scr.timeout(ms)

    def _escape(self):
        """Esc was read: decode any key sequence ncurses didn't recognise (terminal quirks)."""
        self.scr.timeout(15)
        seq = ""
        try:
            for _ in range(6):
                try:
                    ch = self.scr.get_wch()
                except curses.error:
                    break
                if not isinstance(ch, str):
                    curses.ungetch(ch)       # a real key typed straight after Esc: keep it
                    break
                seq += ch
                if len(seq) > 1 and (ch.isalpha() or ch == "~"):
                    break
        finally:
            self.scr.timeout(getattr(self, "_timeout", 1000))
        if not seq:
            return KEY_ESC
        if seq in self.ESC_SEQ:
            return self.ESC_SEQ[seq]
        if seq[0] in "[O" and len(seq) > 1:
            return None                      # an unknown key sequence (e.g. Ctrl+Left): ignore it
        if len(seq) == 1:
            curses.unget_wch(seq)            # Esc then a key typed quickly: Esc now, the key next
        return KEY_ESC

    def _draw_pointer(self):
        """Our own mouse pointer (when reading the mouse device directly): the cell under it in
        reverse video. The old cell is put back unless the screen was redrawn since."""
        pos = getattr(self.gpm, "pointer", None)
        old = getattr(self, "_ptr", None)
        if old and old[:2] == pos:
            try:
                if self.scr.inch(*pos) & curses.A_REVERSE == old[2] & curses.A_REVERSE ^ curses.A_REVERSE:
                    return False                  # still drawn
            except curses.error:
                pass
        if old:
            try:
                attr = self.scr.inch(old[0], old[1]) & ~0xFF & ~curses.A_CHARTEXT
                if attr == (old[2] ^ curses.A_REVERSE):
                    self.scr.chgat(old[0], old[1], 1, old[2])
            except curses.error:
                pass
            self._ptr = None
        if not pos:
            return False
        try:
            attr = self.scr.inch(*pos) & ~curses.A_CHARTEXT
            self.scr.chgat(pos[0], pos[1], 1, attr ^ curses.A_REVERSE)
            self._ptr = (pos[0], pos[1], attr)
        except curses.error:
            pass
        return True

    def _wait_gpm(self):
        """With the console mouse: wait for a key or a mouse event. Returns a mouse event, or None to
        read a key (or time out) the normal way."""
        pending = getattr(self, "_mouse_queue", None)
        if pending:
            return pending.pop(0)
        import select
        t = getattr(self, "_timeout", 1000)
        deadline = None if t < 0 else time.time() + t / 1000.0
        self._draw_pointer()
        self.scr.timeout(0)                       # anything ncurses already has buffered comes first
        try:
            k = self.scr.get_wch()                # (this also refreshes the screen)
            curses.ungetch(k) if isinstance(k, int) else curses.unget_wch(k)
            return None
        except curses.error:
            pass
        finally:
            self.scr.timeout(t)
        while True:
            left = None if deadline is None else max(0, deadline - time.time())
            try:
                r, _w, _x = select.select([sys.stdin] + self.gpm.all_fds(), [], [], left)
            except (OSError, ValueError):
                return None
            if not r:
                return "none"
            if sys.stdin in r:
                return None
            evs = self.gpm.read()
            if evs is None:                       # gpm restarted / mouse unplugged: connect again
                self.set_mouse()
                return "none"
            if evs:
                self._mouse_queue = evs[1:]
                return evs[0]
            if getattr(self.gpm, "moved", False):  # pointer moved: just move it on screen
                self.gpm.moved = False
                if self._draw_pointer():
                    self.scr.refresh()
            if deadline is not None and time.time() >= deadline:
                return "none"

    def getkey(self):
        if getattr(self, "gpm", None):
            ev = self._wait_gpm()
            if ev == "none":
                return None
            if ev is not None:
                return ev
        try:
            k = self.scr.get_wch()
        except curses.error:
            return None
        except KeyboardInterrupt:
            return ctrl("c")
        if k == curses.KEY_MOUSE:
            try:
                _, x, y, _, b = curses.getmouse()
            except curses.error:
                return None
            return ("mouse", y, x, b)
        if isinstance(k, str):
            if len(k) == 1 and (ord(k) < 32 or ord(k) == 127):
                k = ord(k)
        if k == KEY_ESC:
            return self._escape()
        return k

    # ------------------------------------------------------------- app management
    def apps_in(self, cat):
        if CATS[cat] == "Favorites":
            favs = [self.find_app(n) for n in self.cfg["favorites"]]
            return [a for a in favs if a is not None]
        if CATS[cat] == "All":
            return list(self.registry)
        return [a for a in self.registry if a.cat == CATS[cat]]

    def toggle_favorite(self, cls):
        favs = list(self.cfg["favorites"])
        if cls.name in favs:
            favs.remove(cls.name)
            self.toast("Removed %s from Favorites" % cls.name)
        else:
            favs.append(cls.name)
            self.toast("Pinned %s to Favorites" % cls.name, "ok")
        self.cfg["favorites"] = favs

    def find_app(self, name):
        for a in self.registry:
            if a.name.lower() == name.lower():
                return a
        return None

    def open_app(self, cls, **kw):
        if isinstance(cls, str):
            cls = self.find_app(cls)
            if cls is None:
                return None
        if cls.singleton:
            for t in self.tasks:
                if type(t) is cls and (not kw or hasattr(t, "reopen")):
                    if kw:
                        self.safe(lambda: t.reopen(**kw))   # e.g. Browser: go to a new url in the same window
                    self.focus(t)
                    return t
        try:
            inst = cls(self, **kw)
        except Exception as e:
            self.report(e, "launch " + cls.name)
            return None
        self.tasks.append(inst)
        self.focus(inst)
        return inst

    def focus(self, inst):
        self.current = inst
        if inst is not None:
            self.safe(inst.on_focus)
        self.dirty = True

    def close_app(self, inst=None):
        inst = inst or self.current
        if inst is None:
            return
        self.safe(inst.on_close)
        if inst in self.tasks:
            self.tasks.remove(inst)
        if self.current is inst:
            self.current = None
        self.dirty = True

    def report(self, e, where=""):
        try:
            with open(data_path("error.log"), "a") as f:
                f.write("\n[%s] %s\n%s" % (time.ctime(), where, traceback.format_exc()))
        except Exception:
            pass
        self.toast("%s: %s" % (type(e).__name__, str(e)[:60]), "err", 5)

    def safe(self, fn, *a):
        try:
            return fn(*a)
        except (Exit, KeyboardInterrupt):
            raise
        except Exception as e:
            self.report(e, getattr(fn, "__qualname__", "app"))
            return None

    # ------------------------------------------------------------- external commands
    def run_external(self, cmd, pause=True, title=None, shell=False):
        """Temporarily leave curses and run a command on the real terminal."""
        curses.def_prog_mode()
        curses.endwin()
        core.reset_console_palette()        # other programs get the normal console colours
        if getattr(self, "gpm", None):       # and the console mouse
            self.gpm.close()
            self.gpm = None
        rc = None
        try:
            print("\033[2J\033[H\033[1;36m◆ PhotonOS\033[0m  %s\n" % (title or (cmd if isinstance(cmd, str) else " ".join(cmd))))
            env = dict(os.environ)
            if env.get("NCURSES_GPM_TERMS") == consolemouse.NO_NCURSES_GPM:
                del env["NCURSES_GPM_TERMS"]
            rc = subprocess.call(cmd, shell=shell, env=env)
            if pause:
                input("\n\033[2m[exit %s] Press Enter to return to PhotonOS...\033[0m" % rc)
        except (KeyboardInterrupt, EOFError):
            pass
        except OSError as e:
            print("Command not found." if isinstance(e, FileNotFoundError)
                  else "Couldn't run it: %s" % (e.strerror or e))
            try:
                input("Press Enter to return...")
            except (KeyboardInterrupt, EOFError):
                pass
        finally:
            if core.wait_text_mode():        # a GUI app's compositor hands the screen back a bit late
                time.sleep(0.2)
            curses.reset_prog_mode()
            curses.raw()
            self.restore_console()
            self.repaint()
            self._restore_again = time.monotonic() + 2   # once more, in case anything reset it after us
            self.rescan_programs()  # something may have been installed or removed
            self.dirty = True
        return rc

    def restore_console(self):
        """Theme colours, hidden cursor and mouse on the Pi's own screen."""
        self.set_mouse()
        if self.theme.vt:
            self.apply_look()
        core.hide_console_cursor()
        try:
            curses.curs_set(0)
        except curses.error:
            pass

    def check_size(self):
        """Pick up a terminal size change curses missed (e.g. the console font changed). True if it changed."""
        try:
            sz = os.get_terminal_size(sys.__stdout__.fileno())
        except (OSError, ValueError, AttributeError):
            return False
        if (sz.lines, sz.columns) != self.scr.getmaxyx() and sz.lines > 0 and sz.columns > 0:
            try:
                curses.resizeterm(sz.lines, sz.columns)
            except curses.error:
                return False
            return True
        return False

    def refresh_console_map(self):
        """On the Pi's own screen, find which symbols the console font has (it may have just changed)."""
        if consolefont.on_console():
            core.CONSOLE_MAP = consolefont.build_map(consolefont.font_chars())

    def repaint(self):
        """Redraw everything from scratch: after another program used the screen, or the font changed."""
        self.check_size()
        self.refresh_console_map()
        try:
            self.scr.clear()            # clear() makes the next refresh repaint every cell
            self.draw_frame()
            self.scr.refresh()
        except curses.error:
            pass
        for v in (1, 0):                # some consoles forget the hidden cursor after a font change
            try:
                curses.curs_set(v)
            except curses.error:
                pass
        self.dirty = True

    def apt_install(self, packages, title=None):
        """apt-get install, refreshing the package lists and retrying once if it fails (stale lists
        give "404 Not Found" after Debian replaces a package with a newer security update)."""
        pkgs = " ".join(packages)
        script = ("apt-get install -y {p} || {{ echo; echo '>> Refreshing the package lists and trying again...'; "
                  "echo; apt-get update && apt-get install -y {p}; }}").format(p=pkgs)
        return self.run_external(self.sudo(["sh", "-c", script]), title=title or ("Installing " + pkgs))

    def sudo(self, args):
        return args if os.geteuid() == 0 else ["sudo"] + list(args)

    def power(self, action):
        labels = {"reboot": "Reboot the Pi", "poweroff": "Shut down the Pi"}
        if action == "exit":
            if self.confirm("Exit PhotonOS and return to the shell?"):
                raise Exit()
            return
        if action == "lock":
            self.screensaver("Clock")
            return
        if self.confirm(labels[action] + "?", danger=True):
            self.splash(goodbye=True)
            self.run_external(self.sudo(["systemctl", action]), pause=True)

    # ------------------------------------------------------------- mouse
    @staticmethod
    def hint_key(label):
        if label == "/":
            return "/"
        l = label.split("/")[0].strip()
        named = {"Enter": 10, "Esc": KEY_ESC, "Tab": 9, "Space": " ", "Bksp": 127, "Del": curses.KEY_DC}
        if l in named:
            return named[l]
        if len(l) == 2 and l[0] == "^":
            return ctrl(l[1].lower())
        if len(l) >= 2 and l[0] == "F" and l[1:].isdigit():
            return curses.KEY_F0 + int(l[1:])
        if len(l) == 1:
            return l
        return None

    def resolve_mouse(self, ev, since=0):
        """Handle a mouse event. Returns a key to feed to the focused thing, or None."""
        _, my, mx, b = ev
        if b & getattr(curses, "BUTTON4_PRESSED", 0):
            return curses.KEY_UP
        if b & getattr(curses, "BUTTON5_PRESSED", 0):
            return curses.KEY_DOWN
        right = bool(b & getattr(curses, "BUTTON3_PRESSED", 0))
        if not (b & curses.BUTTON1_PRESSED or right):
            return None
        act = None
        for (y, x, h, w, a) in reversed(HITS[since:]):
            if y <= my < y + h and x <= mx < x + w:
                act = a
                break
        if act is None:
            return None
        kind = act[0]
        self.dirty = True
        if kind == "key":
            return act[1]
        if kind == "list":
            lv, idx = act[1], act[2]
            if lv.sel == idx and not right:
                return 10
            lv.sel = idx
            return None
        if kind == "tile":
            idx = act[1]
            if right:
                self.hsel = idx
                self.toggle_favorite(self.apps_in(self.cat)[idx])
            elif self.hsel == idx:
                self.open_app(self.apps_in(self.cat)[idx])
            else:
                self.hsel = idx
            return None
        if kind == "cat":
            self.cat, self.hsel, self.htop = act[1], 0, 0
            return None
        if kind == "task":
            self.focus(act[1])
            return None
        if kind == "call":
            act[1](right) if len(act) > 2 and act[2] else act[1]()
            return None
        return None

    # ------------------------------------------------------------- drawing
    def topbar(self, c):
        A = self.theme
        c.fill(A("bar"))
        logo = " %s PHOTON " % GL.diamond
        c.put(0, 0, logo, A("sel"))
        c.hit(0, 0, 1, len(logo), ("key", KEY_ESC) if self.current else ("call", self.help))
        x = len(logo)
        title = self.current.title() if self.current else "Home"
        c.put(0, x + 1, "%s %s" % (GL.arrow, title), A("barhi"))
        s = self.sys
        segs = [
            ("CPU", "%3.0f%%" % s.cpu, "barhi" if s.cpu < 80 else "err"),
            ("MEM", "%3.0f%%" % (s.mem_frac * 100), "barhi"),
            ("", self.fmt_temp(s.temp), "barhi" if (s.temp or 0) < 70 else "err"),
            ("", s.ip, "bar"),
            ("", self.clock_str(), "barhi"),
        ]
        avail = c.w - x - len(title) - 6
        parts = []
        total = 0
        for label, val, role in reversed(segs):
            txt = ("%s %s" % (label, val)).strip()
            if total + len(txt) + 3 > avail:
                break
            parts.insert(0, (label, val, role))
            total += len(txt) + 3
        xx = c.w - total - 1
        xx += 3
        for i, (label, val, role) in enumerate(parts):
            if i:
                c.put(0, xx, " %s " % GL.sep, A("bar"))
                xx += 3
            if label:
                c.put(0, xx, label + " ", A("bar"))
                xx += len(label) + 1
            c.put(0, xx, val, A(role))
            xx += len(val)

    def bottombar(self, c, hints):
        A = self.theme
        c.fill(A("bar"))
        x = 1
        for key, label in hints:
            need = len(key) + len(label) + 4
            if x + need > c.w - 1:
                break
            c.put(0, x, key, A("barhi"))
            c.put(0, x + len(key) + 1, label, A("bar"))
            hk = self.hint_key(key)
            if hk is not None:
                c.hit(0, x, 1, need - 2, ("key", hk))
            x += need
        n = len(self.tasks)
        if n:
            s = " %s %d running " % (GL.bullet, n)
            if x + len(s) < c.w:
                c.right(0, s, A("barhi"))
                c.hit(0, c.w - len(s), 1, len(s), ("key", curses.KEY_F3))

    def draw_toasts(self, c):
        A = self.theme
        now = time.monotonic()
        self.toasts = [t for t in self.toasts if t[2] > now]
        y = 1
        for msg, kind, _ in self.toasts:
            w = min(len(msg) + 6, c.w - 2)
            x = c.w - w - 1
            role = {"err": "err", "ok": "ok", "warn": "warn"}.get(kind, "acc")
            icon = {"err": GL.cross, "ok": GL.check, "warn": "!"}.get(kind, GL.diamond)
            c.box(y, x, 3, w, A(role), fill=A("norm"))
            c.put(y + 1, x + 2, (icon + " " + msg)[: w - 4], A(role))
            y += 3

    def draw_frame(self):
        scr = self.scr
        if os.environ.get("TERM") == "linux" and time.monotonic() - getattr(self, "_full_paint", float("-inf")) > 3:
            # On the Pi's own screen the kernel and boot services print messages (e.g. "Undervoltage
            # detected") straight onto the console, scrolling it behind curses' back. Repainting every
            # cell now and then puts the screen right again within a few seconds, without flicker.
            self._full_paint = time.monotonic()
            self.check_size()
            if self.theme.vt:
                try:
                    sys.__stdout__.write(core.console_palette(core.THEMES[self.theme.name]) + "\033[?25l")
                    sys.__stdout__.flush()
                except (OSError, ValueError, KeyError):
                    pass
            try:
                scr.redrawwin()
            except curses.error:
                pass
        scr.erase()
        del HITS[:]
        H, W = scr.getmaxyx()
        full = Canvas(scr, 0, 0, H, W)
        if H < 12 or W < 44:
            full.put(0, 0, "This window is too small", self.theme("warn"))
            full.put(1, 0, "for PhotonOS (%dx%d)." % (W, H), self.theme("warn"))
            full.put(3, 0, "Make it bigger, or use", self.theme("dim"))
            full.put(4, 0, "a smaller font.", self.theme("dim"))
            return
        self.safe(self.topbar, full.sub(0, 0, 1, W))
        content = full.sub(1, 0, H - 2, W)
        target = self.current
        if target is None:
            self.safe(self.draw_home, content)
            hints = [("Enter", "Open"), ("F1", "Help"), ("/", "Search"), ("Tab", "Category"),
                     ("*", "Favorite"), ("F3", "Tasks"), ("^L", "Lock"), ("^Q", "Exit")]
        else:
            self.safe(target.draw, content)
            hints = [("Esc", "Home"), ("F1", "Help")] + list(target.hints) + [("^Q", "Close")]
        self.safe(self.bottombar, full.sub(H - 1, 0, 1, W), hints)
        self.safe(self.draw_toasts, full)

    # ------------------------------------------------------------- home screen
    def draw_home(self, c):
        A = self.theme
        s = self.sys
        sw = 34 if (c.w >= 104 and self.cfg["show_sidebar"]) else 0
        main = c.sub(0, 0, c.h, c.w - sw)
        y = 1
        # header
        if main.h >= 24 and main.w >= 60:
            clk = self.clock_str().split(" ")[0]
            draw_big(main, 1, 3, clk, A("acc"), 2)
            bx = 3 + big_width(clk, 2) + 4
            ampm = "" if self.cfg["clock24"] else ("AM" if datetime.datetime.now().hour < 12 else "PM")
            if ampm:
                main.put(5, bx - 3, ampm, A("acc2"))
            main.put(1, bx, self.greeting(), A("hi"))
            main.put(2, bx, datetime.datetime.now().strftime("%A, %d %B %Y"), A("acc2"))
            main.put(4, bx, "%s  %s" % (s.hostname, GL.dot), A("dim"))
            main.put(4, bx + len(s.hostname) + 4, s.model[:max(0, main.w - bx - len(s.hostname) - 6)], A("dim"))
            main.put(5, bx, "up %s   load %.2f   %d apps" % (fmt_dur(s.uptime), s.load[0], len(self.registry)), A("dim"))
            y = 7
        else:
            main.put(0, 2, self.greeting(), A("hi"))
            main.right(0, datetime.datetime.now().strftime("%a %d %b"), A("acc2"), 2)
            y = 2
        # category tabs
        x = 2
        roomy = sum(len(n) + 3 for n in CATS) <= main.w - 4
        for i, name in enumerate(CATS):
            label = " %s " % name if roomy else name
            if i == self.cat:
                main.put(y, x, label, A("sel"))
            else:
                main.put(y, x, label, A("dim"))
            main.hit(y, x, 1, len(label), ("cat", i))
            x += len(label) + (1 if roomy else 2)
        main.hline(y + 1, 2, main.w - 4, A("box"))
        apps = self.apps_in(self.cat)
        self.hsel = max(0, min(self.hsel, len(apps) - 1))
        gy = y + 3
        if CATS[self.cat] == "GUI" and self.gui_remote:
            where = {"ssh": "over SSH", "pi-connect": "in the Pi Connect remote shell"}.get(self.gui_remote, "remotely")
            main.put(y + 2, 2, ("! You're connected %s: GUI apps only open on the Pi's own monitor."
                                % where)[: main.w - 4], A("warn"))
        gh = main.h - gy - 2
        gw = main.w - 4
        running = {type(t) for t in self.tasks}
        tw, th = (18, 6) if (gh >= 12 and gw >= 40) else (14, 5)
        if not apps:
            if CATS[self.cat] == "GUI":
                main.center(gy + 2, "No graphical apps yet.", A("hi"))
                main.center(gy + 4, "Open GUI Setup (search for it with /) to add graphics support", A("dim"))
                main.center(gy + 5, "and install apps like Thonny, Mousepad or Chromium.", A("dim"))
            elif CATS[self.cat] == "Installed":
                main.center(gy + 2, "No terminal programs found yet.", A("hi"))
                main.center(gy + 4, "Install some with the Packages app (try the Recommended list),", A("dim"))
                main.center(gy + 5, "or press + to add any command as a Home app.", A("dim"))
            else:
                main.center(gy + 2, "No favorites yet.", A("hi"))
                main.center(gy + 4, "Go to the All tab, select an app and press * to pin it here.", A("dim"))
            if sw:
                self._sidebar(c.sub(0, c.w - sw, c.h, sw))
            return
        if gh < th or gw < tw:
            self._home_list(main, gy, apps, running)
            return
        cols = max(1, (gw + 1) // (tw + 1))
        rows = max(1, gh // th)
        self._grid_cols, self._grid_rows = cols, rows
        srow = self.hsel // cols
        if srow < self.htop:
            self.htop = srow
        if srow >= self.htop + rows:
            self.htop = srow - rows + 1
        total_rows = (len(apps) + cols - 1) // cols
        self.htop = max(0, min(self.htop, total_rows - rows))   # no empty rows after a resize
        pad = (gw - (cols * (tw + 1) - 1)) // 2
        for i, app in enumerate(apps):
            r = i // cols - self.htop
            if r < 0 or r >= rows:
                continue
            tx = 2 + pad + (i % cols) * (tw + 1)
            ty = gy + r * th
            sel = i == self.hsel
            main.box(ty, tx, th, tw, A("acc") if sel else A("box"))
            ic = app.icon
            for j, line in enumerate(ic[:2]):
                main.put(ty + 1 + j, tx + (tw - len(line)) // 2, line, A("acc2") if sel else A("acc"))
            nm = app.name[: tw - 2]
            if sel:
                main.put(ty + th - 2, tx + 1, nm.center(tw - 2), A("sel"))
            else:
                main.put(ty + th - 2, tx + (tw - len(nm)) // 2, nm, A("norm"))
            if app in running:
                main.put(ty, tx + tw - 3, GL.bullet, A("ok"))
            if CATS[self.cat] != "Favorites" and app.name in self.cfg["favorites"]:
                main.put(ty, tx + 2, GL.star, A("warn"))
            if app.name == "Updater" and self.update_available:
                main.put(ty, tx + tw - 7, " NEW ", A("inv2"))
            main.hit(ty, tx, th, tw, ("tile", i))
        if total_rows > rows:
            main.right(gy - 1, " %s%s more: %d/%d " % (GL.up, GL.down, srow + 1, total_rows), A("dim"), 2)
        if apps:
            a = apps[self.hsel]
            main.put(main.h - 1, 3, "%s %s" % (GL.arrow, a.name), A("acc"))
            main.put(main.h - 1, 5 + len(a.name), (" " + GL.dot + " " + a.desc)[: main.w - len(a.name) - 8], A("dim"))
        if sw:
            self._sidebar(c.sub(0, c.w - sw, c.h, sw))

    def _home_list(self, c, y, apps, running):
        A = self.theme
        h = c.h - y - 1
        self._grid_cols, self._grid_rows = 1, max(1, h)
        lv = ListView(apps)
        lv.sel, lv.top = self.hsel, self.htop

        def row(cc, yy, xx, w, app, sel):
            mark = GL.bullet if app in running else " "
            txt = " %s %-12s %s" % (mark, app.name, app.desc)
            cc.put(yy, xx, txt[:w].ljust(w), A("sel") if sel else A("norm"))
        del lv  # rows are registered as tiles so clicks behave like the grid
        top = max(0, min(self.htop, max(0, len(apps) - h)))
        if self.hsel < top:
            top = self.hsel
        if self.hsel >= top + h:
            top = self.hsel - h + 1
        for i in range(h):
            idx = top + i
            if idx >= len(apps):
                break
            row(c, y + i, 2, c.w - 4, apps[idx], idx == self.hsel)
            c.hit(y + i, 2, 1, c.w - 4, ("tile", idx))
        self.htop = top

    def _sidebar(self, c):
        A = self.theme
        s = self.sys
        w = c.w - 1
        h2 = max(4, min(len(self.tasks) + 2, 9))
        extra = max(0, min(5, c.h - 15 - h2 - 5))      # some spare rows go to a taller CPU graph
        h1 = 15 + extra
        inner = c.sub(1, 2, h1 - 2, w - 4)
        c.box(0, 0, h1, w, A("box"), "System", A("title"))
        bw = inner.w - 9
        rows = [
            ("CPU", s.cpu / 100, "%3.0f%%" % s.cpu),
            ("MEM", s.mem_frac, "%3.0f%%" % (s.mem_frac * 100)),
        ]
        total, used = s.disk("/")
        rows.append(("DSK", used / total if total else 0, "%3.0f%%" % (100.0 * used / total if total else 0)))
        tf = ((s.temp or 0) - 30) / 55.0
        rows.append(("TMP", tf, self.fmt_temp(s.temp).rjust(4)))
        yy = 0
        for label, frac, val in rows:
            role = "ok" if frac < 0.6 else "warn" if frac < 0.85 else "err"
            inner.put(yy, 0, label, A("dim"))
            inner.bar(yy, 4, bw, frac, A(role), A("box"))
            inner.put(yy, 5 + bw, val, A("norm"))
            yy += 1
        yy += 1
        inner.put(yy, 0, "CPU history", A("dim"))
        inner.graph(yy + 1, 0, 3 + extra, inner.w, s.cpu_hist, A("acc"), maxv=100)
        yy += 5 + extra
        inner.put(yy, 0, "%s %s/s" % (GL.down, fmt_bytes(s.rx_rate)), A("ok"))
        inner.put(yy, inner.w // 2, "%s %s/s" % (GL.up, fmt_bytes(s.tx_rate)), A("acc2"))
        yy += 1
        inner.put(yy, 0, (s.freq and "%d MHz" % s.freq or "") + "  up " + fmt_dur(s.uptime), A("dim"))
        # running: takes whatever height is left above the tip
        h3 = 5
        if h1 + h2 + h3 <= c.h:
            h2 = max(h2, c.h - h1 - h3)
        if h1 + h2 <= c.h:
            c.box(h1, 0, h2, w, A("box"), "Running", A("title"))
            if not self.tasks:
                c.put(h1 + 1, 2, "nothing yet", A("dim"))
                if h2 >= 7:
                    c.put(h1 + 3, 2, "Open apps stay running here."[: w - 4], A("dim"))
                    c.put(h1 + 4, 2, "F3 switches between them."[: w - 4], A("dim"))
            for i, t in enumerate(self.tasks[: h2 - 2]):
                c.put(h1 + 1 + i, 2, ("%s %s" % (GL.bullet, t.title()))[: w - 4], A("ok"))
                c.hit(h1 + 1 + i, 1, 1, w - 2, ("task", t))
        h3 = 5
        if h1 + h2 + h3 <= c.h:
            yt = c.h - h3
            c.box(yt, 0, h3, w, A("box"), "Tip", A("title"))
            words, line, lines = self.tip.split(), "", []
            for wd in words:
                if len(line) + len(wd) + 1 > w - 4:
                    lines.append(line)
                    line = wd
                else:
                    line = (line + " " + wd).strip()
            lines.append(line)
            for i, l in enumerate(lines[:3]):
                c.put(yt + 1 + i, 2, l, A("norm"))

    def home_key(self, k):
        apps = self.apps_in(self.cat)
        n = len(apps)
        cols = self._grid_cols
        if k == curses.KEY_RIGHT or k == "l":
            self.hsel = min(n - 1, self.hsel + 1)
        elif k == curses.KEY_LEFT or k == "h":
            self.hsel = max(0, self.hsel - 1)
        elif k == curses.KEY_DOWN or k == "j":
            if self.hsel + cols < n:
                self.hsel += cols
        elif k == curses.KEY_UP or k == "k":
            if self.hsel - cols >= 0:
                self.hsel -= cols
        elif k == curses.KEY_NPAGE:
            self.hsel = min(n - 1, self.hsel + cols * self._grid_rows)
        elif k == curses.KEY_PPAGE:
            self.hsel = max(0, self.hsel - cols * self._grid_rows)
        elif k == curses.KEY_HOME:
            self.hsel = 0
        elif k == curses.KEY_END:
            self.hsel = n - 1
        elif k == 9:
            self.cat = (self.cat + 1) % len(CATS)
            self.hsel = self.htop = 0
        elif k == curses.KEY_BTAB:
            self.cat = (self.cat - 1) % len(CATS)
            self.hsel = self.htop = 0
        elif is_enter(k) or k == " ":
            if apps:
                self.open_app(apps[self.hsel])
        elif k == "?":
            self.help()
        elif k == "/":
            self.palette()
        elif is_char(k) and k in "123456789":
            self.cat = int(k) - 1
            self.hsel = self.htop = 0
        elif k == "*":
            if apps:
                self.toggle_favorite(apps[self.hsel])
        elif k == "+":
            self.add_program()
        elif k == "-":
            if apps and getattr(apps[self.hsel], "external", False):
                self.remove_program(apps[self.hsel])
            elif apps:
                self.toast("Only Installed programs can be removed from Home", "warn")
        elif is_char(k) and k.isalpha():
            self.palette(k)
        elif k == KEY_ESC:
            self.tip = random.choice(TIPS)

    # ------------------------------------------------------------- modal framework
    def modal(self, draw, key, interval=1.0):
        """Run a blocking overlay. key(k) returns None to continue, anything else to finish."""
        while True:
            self.sys.update()
            self.draw_frame()
            since = len(HITS)
            H, W = self.scr.getmaxyx()
            draw(Canvas(self.scr, 0, 0, H, W))
            self.scr.refresh()
            self.set_timeout(int(interval * 1000))
            k = self.getkey()
            if isinstance(k, tuple):
                k = self.resolve_mouse(k, since)
            if k is None or k == curses.KEY_RESIZE:
                continue
            self.last_input = time.monotonic()
            r = key(k)
            if r is not None:
                self.dirty = True
                return r

    def _dialog_box(self, c, h, w, title, role="acc"):
        A = self.theme
        w = min(w, c.w - 4)
        h = min(h, c.h - 2)
        y = (c.h - h) // 2
        x = (c.w - w) // 2
        c.clear_rect(y + 1, x + 2, h, w, A("shadow"))  # drop shadow
        c.box(y, x, h, w, A(role), title, A("title"), fill=A("norm"))
        return c.sub(y + 1, x + 2, h - 2, w - 4)

    def prompt(self, title, default="", password=False, hint=None):
        ed = LineEdit(default, password, select=True)
        A = self.theme

        def draw(c):
            inner = self._dialog_box(c, 7 if hint else 6, max(50, len(title) + 8), title)
            if hint:
                inner.put(0, 0, hint, A("dim"))
            yy = 1 if hint else 0
            ed.draw(inner, yy + 1, 0, inner.w, A("input"), A("sel"))
            inner.put(yy + 2, 0, "Enter = OK   Esc = Cancel", A("dim"))
            inner.hit(yy + 2, 0, 1, 10, ("key", 10))
            inner.hit(yy + 2, 13, 1, 12, ("key", KEY_ESC))

        def key(k):
            if is_enter(k):
                return ("ok", ed.text)
            if k == KEY_ESC:
                return ("cancel", None)
            ed.key(k)
            return None
        return self.modal(draw, key)[1]

    def confirm(self, msg, danger=False):
        A = self.theme
        state = {"yes": False}

        def draw(c):
            inner = self._dialog_box(c, 7, max(44, len(msg) + 8), "Confirm", "err" if danger else "acc")
            inner.center(1, msg, A("hi"))
            yes = "  Yes  "
            no = "  No  "
            bx = (inner.w - len(yes) - len(no) - 4) // 2
            inner.put(3, bx, yes, A("sel") if state["yes"] else A("dim"))
            inner.put(3, bx + len(yes) + 4, no, A("sel") if not state["yes"] else A("dim"))
            inner.hit(3, bx, 1, len(yes), ("key", "y"))
            inner.hit(3, bx + len(yes) + 4, 1, len(no), ("key", "n"))

        def key(k):
            if k in (curses.KEY_LEFT, curses.KEY_RIGHT, 9, "h", "l"):
                state["yes"] = not state["yes"]
            elif k in ("y", "Y"):
                return True
            elif k in ("n", "N", KEY_ESC):
                return False
            elif is_enter(k):
                return state["yes"]
            return None
        return self.modal(draw, key)

    def choose(self, title, options, sel=0):
        A = self.theme
        lv = ListView(list(options))
        lv.sel = sel

        def draw(c):
            w = max([len(str(o)) for o in options] + [len(title)]) + 10
            h = min(len(options) + 4, c.h - 4)
            inner = self._dialog_box(c, h, w, title)

            def row(cc, y, x, ww, item, s):
                cc.put(y, x, (" %s %s" % (GL.arrow if s else " ", item)).ljust(ww)[:ww], A("sel") if s else A("norm"))
            lv.draw(inner, 0, 0, inner.h, inner.w, row, attr_sb=A("box"))

        def key(k):
            if is_enter(k):
                return lv.sel
            if k == KEY_ESC:
                return -1
            lv.key(k)
            return None
        r = self.modal(draw, key)
        return None if r == -1 else r

    def message(self, title, lines, role="acc"):
        A = self.theme
        lines = lines if isinstance(lines, list) else str(lines).splitlines()
        lv = ListView(lines)

        def draw(c):
            w = max([len(l) for l in lines] + [len(title) + 4, 30]) + 6
            inner = self._dialog_box(c, min(len(lines) + 4, c.h - 4), w, title, role)

            def row(cc, y, x, ww, item, s):
                cc.put(y, x, item[:ww], A("norm"))
            lv.draw(inner, 0, 0, inner.h - 1, inner.w, row, attr_sb=A("box"), clickable=False)
            inner.put(inner.h - 1, 0, "[ OK ]  press Enter", A("dim"))
            inner.hit(inner.h - 1, 0, 1, 6, ("key", 10))

        def key(k):
            if is_enter(k) or k == KEY_ESC or k == "q":
                return True
            if k in (curses.KEY_UP, curses.KEY_DOWN):  # scroll the text
                lv.top = max(0, lv.top + (1 if k == curses.KEY_DOWN else -1))
                lv.sel = lv.top
            else:
                lv.key(k)
            return None
        self.modal(draw, key)

    # ------------------------------------------------------------- palette
    def palette_items(self):
        items = []
        for a in self.registry:
            items.append((a.name, a.cat, ("app", a)))
        for t in core.THEMES:
            items.append(("Theme: " + t, "Look", ("theme", t)))
        items += [
            ("Lock screen", "Power", ("power", "lock")),
            ("Reboot", "Power", ("power", "reboot")),
            ("Shut down", "Power", ("power", "poweroff")),
            ("Exit PhotonOS", "Power", ("power", "exit")),
            ("Toggle sidebar", "Look", ("toggle", "show_sidebar")),
            ("Toggle 12/24h clock", "Look", ("toggle", "clock24")),
            ("Glyphs: fancy", "Look", ("glyphs", "fancy")),
            ("Glyphs: safe (console)", "Look", ("glyphs", "safe")),
            ("Screensaver now", "Fun", ("saver", None)),
            ("Help / keyboard shortcuts", "Help", ("help", None)),
            ("Welcome tour", "Help", ("tour", None)),
            ("What's new", "Help", ("whatsnew", None)),
            ("Add a program to Home", "Installed", ("addprog", None)),
            ("Rescan installed programs", "Installed", ("rescan", None)),
            ("Restart PhotonOS", "Power", ("restart", None)),
            ("Toggle mouse", "Look", ("mouse", None)),
        ]
        for t in self.tasks:
            items.append(("Switch to " + t.title(), "Task", ("task", t)))
        return items

    @staticmethod
    def fuzzy(q, s):
        q, s = q.lower(), s.lower()
        if not q:
            return 1
        if s.startswith(q):
            return 1000 - len(s)
        if q in s:
            return 500 - s.index(q)
        i = 0
        score = 0
        for ch in s:
            if i < len(q) and ch == q[i]:
                i += 1
                score += 1
        return score if i == len(q) else 0

    def palette(self, initial=""):
        A = self.theme
        ed = LineEdit(initial)
        allitems = self.palette_items()
        lv = ListView([])

        def refilter():
            scored = [(self.fuzzy(ed.text, it[0]), it) for it in allitems]
            lv.set([it for sc, it in sorted(scored, key=lambda t: -t[0]) if sc > 0], keep=False)
        refilter()

        def matched(label):
            """Positions of the letters the search text matched in label."""
            q, low = ed.text.lower(), label.lower()
            if not q:
                return ()
            at = low.find(q)
            if at >= 0:
                return range(at, at + len(q))
            out, i = [], 0
            for pos, ch in enumerate(low):
                if i < len(q) and ch == q[i]:
                    out.append(pos)
                    i += 1
            return out

        def draw(c):
            w = min(70, c.w - 4)
            h = min(19, c.h - 4)
            y = max(1, (c.h - h) // 3)
            x = (c.w - w) // 2
            c.clear_rect(y + 1, x + 2, h, w, A("shadow"))
            c.box(y, x, h, w, A("acc"), "Search", A("title"), fill=A("norm"))
            inner = c.sub(y + 1, x + 2, h - 2, w - 4)
            inner.put(0, 0, GL.arrow + " ", A("acc"))
            ed.draw(inner, 0, 2, inner.w - 2, A("input"), A("sel"))
            inner.hline(1, 0, inner.w, A("box"))

            def row(cc, yy, xx, ww, it, sel):
                label, tag, _ = it
                cc.put(yy, xx, (" " + label).ljust(ww), A("sel") if sel else A("norm"))
                for pos in matched(label):
                    if pos + 1 < ww:
                        cc.put(yy, xx + 1 + pos, label[pos], A("sel") | curses.A_UNDERLINE if sel else A("acc"))
                cc.put(yy, xx + ww - len(tag) - 1, tag, A("sel") if sel else A("dim"))
            body = inner.h - 5
            if lv.items:
                lv.draw(inner, 2, 0, body, inner.w, row, attr_sb=A("box"))
            else:
                inner.put(3, 1, "No matches. Try fewer letters.", A("dim"))
            inner.hline(inner.h - 3, 0, inner.w, A("box"))
            cur = lv.current
            if cur:
                kind, val = cur[2]
                info = getattr(val, "desc", "") if kind == "app" else cur[1]
                inner.put(inner.h - 2, 1, (info or "")[: inner.w - 2], A("dim"))
            n = len(lv.items)
            inner.put(inner.h - 1, 1, "%d result%s" % (n, "" if n == 1 else "s"), A("dim"))
            keys = [("Enter", "open"), ("%s%s" % (GL.up, GL.down), "move"), ("Esc", "close")]
            xx = inner.w - sum(len(k) + len(l) + 3 for k, l in keys)
            for k, l in keys:
                inner.put(inner.h - 1, xx, k, A("acc"))
                inner.put(inner.h - 1, xx + len(k) + 1, l, A("dim"))
                xx += len(k) + len(l) + 3

        def key(k):
            if k == KEY_ESC:
                return ("cancel",)
            if is_enter(k):
                return ("go", lv.current)
            if k in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE, curses.KEY_NPAGE):
                lv.key(k)
                return None
            if ed.key(k):
                refilter()
            return None
        r = self.modal(draw, key)
        if r[0] == "go" and r[1]:
            self.run_action(r[1][2])

    def run_action(self, act):
        kind, val = act
        if kind == "app":
            self.open_app(val)
        elif kind == "theme":
            self.cfg["theme"] = val
            self.apply_look()
            self.toast("Theme: " + val, "ok")
        elif kind == "power":
            self.power(val)
        elif kind == "toggle":
            self.cfg[val] = not self.cfg[val]
            self.toast("%s: %s" % (val, "on" if self.cfg[val] else "off"))
        elif kind == "glyphs":
            self.cfg["glyphs"] = val
            self.apply_look()
        elif kind == "saver":
            self.screensaver()
        elif kind == "help":
            self.help()
        elif kind == "tour":
            self.welcome()
        elif kind == "whatsnew":
            from . import whatsnew
            whatsnew.show(self, everything=True)
        elif kind == "addprog":
            self.add_program()
        elif kind == "rescan":
            new = self.rescan_programs(wait=True)
            self.toast("Found %d programs%s" % (len(self.programs), (" (%d new)" % len(new)) if new else ""), "ok")
        elif kind == "restart":
            self.restart()
        elif kind == "mouse":
            self.cfg["mouse"] = not self.cfg["mouse"]
            self.set_mouse()
            self.toast("Mouse " + ("on" if self.cfg["mouse"] else "off"))
        elif kind == "task":
            self.focus(val)

    # ------------------------------------------------------------- task switcher & help
    def switcher(self):
        A = self.theme
        items = [None] + list(self.tasks)
        lv = ListView(items)
        if self.current in items:
            lv.sel = items.index(self.current)

        def draw(c):
            inner = self._dialog_box(c, min(len(items) + 5, c.h - 2), 46, "Tasks")

            def row(cc, y, x, w, t, sel):
                label = "Home" if t is None else t.title()
                mark = GL.diamond if t is None else GL.bullet
                cc.put(y, x, (" %s %s" % (mark, label)).ljust(w), A("sel") if sel else A("norm"))
            lv.draw(inner, 0, 0, inner.h - 1, inner.w, row, attr_sb=A("box"))
            inner.put(inner.h - 1, 0, "Enter switch  x close  Esc back", A("dim"))

        def key(k):
            if k == KEY_ESC:
                return "x"
            if is_enter(k) or k == 9:
                return ("go", lv.current)
            if k in ("x", "d", curses.KEY_DC) and lv.current is not None:
                self.close_app(lv.current)
                items.remove(lv.current)
                lv.set(items)
                return None
            lv.key(k)
            return None
        r = self.modal(draw, key)
        if isinstance(r, tuple):
            self.focus(r[1])

    def help(self):
        t = self.current
        lines = []
        if t is not None:
            lines += [t.name.upper(), "  " + t.desc, ""]
            if t.hints:
                lines.append("KEYS IN THIS APP")
                lines += ["  %-14s %s" % (k, l) for k, l in t.hints]
                lines.append("")
        else:
            lines += [
                "HOME SCREEN",
                "  Arrow keys     move between apps",
                "  Enter          open the selected app",
                "  Tab / 1-9      switch category (Favorites, All, ...)",
                "  *              pin / unpin the app in Favorites",
                "  +              add any command as a Home app",
                "  -              remove an Installed program from Home",
                "  Start typing   search for an app by name",
                "",
            ]
        lines += [
            "EVERYWHERE",
            "  Esc            back to Home (the app keeps running)",
            "  F1             this help",
            "  / or Ctrl+P    search apps, themes and actions",
            "  F3 or Ctrl+T   switch between open apps",
            "  Ctrl+Q         close the app you're in",
            "  Ctrl+L         lock the screen",
            "",
            "MOUSE",
            "  Click to select, click again to open",
            "  Scroll wheel moves lists, bottom-bar keys are clickable",
            "  Right-click a Home tile to pin it to Favorites",
            "",
            "Settings: theme, mouse, welcome tour, reset",
        ]
        self.message("Help" + (" - " + t.name if t else ""), lines)

    # ------------------------------------------------------------- welcome tour
    def welcome(self):
        A = self.theme
        names = list(core.THEMES)
        st = {"i": 0, "theme": names.index(self.cfg["theme"]) if self.cfg["theme"] in names else 0,
              "auto": False}
        ed = LineEdit(self.cfg["username"] or os.environ.get("USER", ""), select=True, maxlen=30)
        steps = ["hello", "name", "theme", "keys", "auto", "done"]
        orig_theme = self.cfg["theme"]

        def draw(c):
            w, h = min(74, c.w - 2), min(22, c.h - 2)
            y0, x0 = (c.h - h) // 2, (c.w - w) // 2
            c.clear_rect(y0 + 1, x0 + 2, h, w, A("shadow"))
            c.box(y0, x0, h, w, A("acc"), "Welcome to PhotonOS", A("title"), fill=A("norm"))
            p = c.sub(y0 + 1, x0 + 3, h - 2, w - 6)
            step = steps[st["i"]]
            dots = " ".join(GL.bullet if j <= st["i"] else GL.empty for j in range(len(steps)))
            p.right(0, dots, A("acc"))
            p.put(0, 0, "Step %d of %d" % (st["i"] + 1, len(steps)), A("dim"))
            y = 2
            if step == "hello":
                for r, l in enumerate(LOGO):
                    p.center(y + r, l, A("acc"))
                p.center(y + 4, "the light-speed shell for Raspberry Pi", A("acc2"))
                for r, l in enumerate([
                        "Hi! PhotonOS turns your Pi into a friendly desktop",
                        "with %d apps: system tools, Wi-Fi, files, games and more." % len(self.registry),
                        "", "Let's set a few things up. It takes about 30 seconds."]):
                    p.center(y + 6 + r, l, A("norm"))
            elif step == "name":
                p.put(y, 0, "What should PhotonOS call you?", A("hi"))
                p.put(y + 1, 0, "It's used for the greeting on the Home screen.", A("dim"))
                ed.draw(p, y + 3, 0, min(40, p.w), A("input"), A("sel"))
                p.put(y + 5, 0, "Just type, then press Enter.", A("dim"))
            elif step == "theme":
                p.put(y, 0, "Pick a look. Up/Down to try them, Enter to keep one.", A("hi"))
                for j, n in enumerate(names):
                    sel = j == st["theme"]
                    p.put(y + 2 + j, 0, (" %s %s " % (GL.arrow if sel else " ", n)).ljust(16), A("sel") if sel else A("norm"))
                    p.hit(y + 2 + j, 0, 1, 16, ("call", lambda j=j: pick(j)))
                px = 20
                for j, role in enumerate(["acc", "acc2", "ok", "warn", "err"]):
                    p.put(y + 2 + j, px, GL.full * 6, A(role))
                p.put(y + 8, px, " selected ", A("sel"))
                p.put(y + 8, px + 11, " bar ", A("bar"))
                draw_big(p, y + 2, px + 9, "12:34", A("acc"), 1)
            elif step == "keys":
                p.put(y, 0, "You only need a handful of keys:", A("hi"))
                rows = [("Arrows + Enter", "move around and open things"),
                        ("Esc", "go back to Home (apps keep running)"),
                        ("/", "search for any app or setting"),
                        ("F1", "help for whatever you're looking at"),
                        ("Ctrl+Q", "close the app you're in"),
                        ("Mouse", "click to select, click again to open")]
                for j, (k, d) in enumerate(rows):
                    p.put(y + 2 + j * 2, 2, " %s " % k, A("selbar"))
                    p.put(y + 2 + j * 2, 20, d, A("norm"))
                p.put(y + 14, 0, "The bottom bar always shows the keys for the current screen.", A("dim"))
            elif step == "auto":
                p.put(y, 0, "Start PhotonOS automatically?", A("hi"))
                p.put(y + 1, 0, "When the Pi boots to its own screen, PhotonOS opens by itself.", A("dim"))
                p.put(y + 2, 0, "(Never over SSH. You can change this later in Settings.)", A("dim"))
                for j, (lab, val) in enumerate([("  Yes, start it  ", True), ("  No thanks  ", False)]):
                    xx = 2 + j * 22
                    p.put(y + 5, xx, lab, A("sel") if st["auto"] == val else A("dim"))
                    p.hit(y + 5, xx, 1, len(lab), ("key", "y" if val else "n"))
            else:
                p.center(y + 2, "You're all set!", A("ok"))
                for r, l in enumerate([
                        "Your Favorites are on the first tab of the Home screen.",
                        "Press * on any app to pin it there.",
                        "", "Lost? Press F1 any time.", "", "Enjoy PhotonOS " + GL.diamond]):
                    p.center(y + 4 + r, l, A("norm"))
            # footer buttons
            fy = p.h - 1
            back = " %s Back " % GL.larrow
            nxt = (" Finish %s " if step == "done" else " Next %s ") % GL.arrow
            skip = " Skip setup "
            if st["i"] > 0:
                p.put(fy, 0, back, A("dim"))
                p.hit(fy, 0, 1, len(back), ("key", curses.KEY_BTAB))
            if step != "done":
                p.put(fy, (p.w - len(skip)) // 2, skip, A("dim"))
                p.hit(fy, (p.w - len(skip)) // 2, 1, len(skip), ("key", KEY_ESC))
            p.put(fy, p.w - len(nxt), nxt, A("sel"))
            p.hit(fy, p.w - len(nxt), 1, len(nxt), ("key", 10))

        def pick(j):
            st["theme"] = j
            self.cfg.data["theme"] = names[j]
            self.apply_look()

        def finish(apply_all):
            if apply_all:
                if ed.text.strip():
                    self.cfg.data["username"] = ed.text.strip()
                self.cfg.data["theme"] = names[st["theme"]]
                try:
                    from .apps.settings import autostart_enabled, set_autostart
                    if st["auto"] != autostart_enabled():
                        set_autostart(st["auto"])
                except Exception as e:
                    self.report(e, "autostart")
            else:
                self.cfg.data["theme"] = orig_theme
            self.cfg["welcomed"] = True
            self.apply_look()
            return True

        def key(k):
            step = steps[st["i"]]
            if k == KEY_ESC:
                return finish(False)
            if is_enter(k):
                if step == "done":
                    return finish(True)
                st["i"] += 1
                return None
            if k == curses.KEY_BTAB or (k == curses.KEY_LEFT and step not in ("name", "auto")):
                st["i"] = max(0, st["i"] - 1)
                return None
            if step == "name":
                ed.key(k)
            elif step == "theme" and k in (curses.KEY_UP, curses.KEY_DOWN):
                pick((st["theme"] + (1 if k == curses.KEY_DOWN else -1)) % len(names))
            elif step == "auto":
                if k in ("y", "Y"):
                    st["auto"] = True
                elif k in ("n", "N"):
                    st["auto"] = False
                elif k in (curses.KEY_LEFT, curses.KEY_RIGHT, 9):
                    st["auto"] = not st["auto"]
            elif k == curses.KEY_RIGHT:
                st["i"] = min(len(steps) - 1, st["i"] + 1)
            return None
        self.modal(draw, key)
        self.toast("Welcome! Press F1 any time for help.", "ok", 5)

    # ------------------------------------------------------------- splash & screensaver
    def splash(self, goodbye=False):
        A = self.theme
        H, W = self.scr.getmaxyx()
        lw = len(LOGO[0])
        frames = 22
        self.set_timeout(28)
        msgs = ["photon core", "telemetry", "theme engine", "app registry (%d apps)" % len(self.registry), "ready"]
        for f in range(frames + 1):
            self.scr.erase()
            c = Canvas(self.scr, 0, 0, H, W)
            y = H // 2 - 4
            x = (W - lw) // 2
            beam = int((f / frames) * (lw + 8)) - 4
            for r, line in enumerate(LOGO):
                for i, ch in enumerate(line):
                    if ch == " ":
                        continue
                    if goodbye:
                        role = "dim" if i > lw - beam else "acc"
                    else:
                        role = "hi" if abs(i - beam) <= 1 else ("acc" if i < beam else "dim")
                    c.put(y + r, x + i, ch, A(role))
            c.center(y + 4, ("shutting down" if goodbye else "the light-speed shell for Raspberry Pi"), A("acc2"))
            if not goodbye:
                pw = min(lw, W - 4)
                c.bar(y + 6, (W - pw) // 2, pw, f / frames, A("acc"), A("box"))
                c.center(y + 7, msgs[min(len(msgs) - 1, f * len(msgs) // (frames + 1))], A("dim"))
            c.center(H - 2, "PhotonOS " + core.VERSION, A("dim"))
            self.scr.refresh()
            if self.getkey() is not None and not goodbye:
                break
        self.dirty = True

    def screensaver(self, name=None):
        name = name or self.cfg["screensaver"]
        if name in (None, "Off"):
            name = "Clock"
        from .apps import fun
        savers = {"Starfield": fun.Starfield, "Matrix": fun.Matrix, "Clock": fun.LockClock, "Pipes": fun.Pipes}
        try:
            from .apps import more_fun
            savers.update(Fire=more_fun.Fire, Aquarium=more_fun.Aquarium)
        except Exception:
            pass
        cls = savers.get(name, fun.LockClock)
        saver = cls(self)
        saver.saver_mode = True
        while True:
            H, W = self.scr.getmaxyx()
            self.scr.erase()
            self.sys.update()
            self.safe(saver.tick)
            self.safe(saver.draw, Canvas(self.scr, 0, 0, H, W))
            self.scr.refresh()
            self.set_timeout(int(saver.interval * 1000))
            k = self.getkey()
            if k is not None and k != curses.KEY_RESIZE:
                break
        self.last_input = time.monotonic()
        self.repaint()                  # also a handy way to fix a garbled screen: Ctrl+L, any key

    # ------------------------------------------------------------- main loop
    def handle_global(self, k):
        if k in (ctrl("p"), curses.KEY_F2):
            self.palette()
        elif k in (ctrl("t"), curses.KEY_F3):
            self.switcher()
        elif k == curses.KEY_F1:
            self.help()
        elif k == ctrl("l"):
            self.screensaver("Clock")
        elif k in (ctrl("q"), curses.KEY_F10):
            if self.current:
                self.close_app()
            else:
                self.power("exit")
        else:
            return False
        return True

    def run(self):
        if self.cfg["splash"] and not getattr(self, "no_splash", False):
            self.splash()
        from . import whatsnew
        if not self.cfg["welcomed"]:
            self.draw_frame()
            self.welcome()
            self.cfg["last_version"] = core.VERSION
        else:
            self.draw_frame()
            self.safe(whatsnew.check_after_update, self)
        last_sec = -1
        while True:
            target = self.current
            interval = target.interval if target else 1.0
            if self.toasts:
                interval = min(interval, max(0.05, min(t[2] for t in self.toasts) - time.monotonic()))
            interval = max(0.016, min(interval, 1.0))
            if self.sys.update():
                self.dirty = True
            if target is not None:
                if self.safe(target.tick):
                    self.dirty = True
                if target.interval < 1.0:
                    self.dirty = True
            if getattr(self, "_restore_again", 0) and time.monotonic() >= self._restore_again:
                self._restore_again = 0
                self.restore_console()
                self.repaint()
            sec = int(time.time())
            if sec != last_sec:
                last_sec = sec
                self.dirty = True
                if self.check_size():
                    self.repaint()
            if self.dirty:
                self.draw_frame()
                self.scr.refresh()
                self.dirty = False
            self.set_timeout(int(interval * 1000))
            k = self.getkey()
            if k is None:
                mins = self.cfg["saver_minutes"] or 0
                if (mins > 0 and self.cfg["screensaver"] != "Off"
                        and time.monotonic() - self.last_input > mins * 60):
                    self.screensaver()
                continue
            self.last_input = time.monotonic()
            self.dirty = True
            if isinstance(k, tuple):
                k = self.safe(self.resolve_mouse, k)
                if k is None:
                    continue
            self.dispatch(k)

    def dispatch(self, k):
        if k == curses.KEY_RESIZE:
            self.repaint()
            return
        if self.handle_global(k):
            return
        target = self.current
        if target is None:
            self.home_key(k)
            return
        if k == KEY_ESC and not target.capture_esc:
            self.focus(None)
            return
        handled = self.safe(target.key, k)
        if handled == "close":
            self.close_app(target)
        elif handled == "home" or (not handled and k == KEY_ESC):
            self.focus(None)


def main(scr, opts=None):
    opts = opts or {}
    sh = Shell(scr)
    if opts.get("no_splash"):
        sh.no_splash = True          # this run only: never saved to the config
    if opts.get("app"):
        cls = sh.find_app(opts["app"])
        if cls is None:
            sh.toast("No app named %r" % opts["app"], "err", 5)
        else:
            sh.open_app(cls)
    sh.run()


USAGE = """usage: photon [--app NAME] [--no-splash] [--list] [--version]

  --app NAME    open an app straight away (e.g. --app Monitor)
  --no-splash   skip the boot animation
  --list        list all apps
  --mouse-test  check the mouse on the Pi's own screen
  --version     print version
"""


def start():
    import sys
    args = sys.argv[1:]
    opts = {}
    while args:
        a = args.pop(0)
        if a in ("-h", "--help"):
            print(USAGE)
            return
        if a in ("-v", "--version"):
            print("PhotonOS " + core.VERSION)
            return
        if a == "--list":
            from . import apps
            for cls in apps.REGISTRY:
                print("%-12s %-9s %s" % (cls.name, cls.cat, cls.desc))
            return
        if a == "--mouse-test":
            consolemouse.diagnose()
            return
        if a == "--no-splash":
            opts["no_splash"] = True
        elif a == "--app" and args:
            opts["app"] = args.pop(0)
        else:
            print(USAGE)
            return
    os.environ.setdefault("ESCDELAY", "25")
    import locale
    try:
        locale.setlocale(locale.LC_ALL, "")
    except Exception:
        pass
    if "utf" not in (locale.nl_langinfo(locale.CODESET) or "").lower():
        # ncurses needs a UTF-8 locale for box-drawing glyphs; fall back to C.UTF-8
        for loc in ("C.UTF-8", "C.utf8", "en_US.UTF-8", "en_GB.UTF-8"):
            try:
                locale.setlocale(locale.LC_ALL, loc)
                os.environ["LC_ALL"] = loc
                break
            except locale.Error:
                continue
    if core.on_vt():
        # PhotonOS reads gpm itself; ncurses' gpm link would steal clicks and let gpm select text
        os.environ["NCURSES_GPM_TERMS"] = consolemouse.NO_NCURSES_GPM
    if consolefont.on_console():
        consolefont.load_saved_font()          # in case boot didn't apply the chosen font
        core.CONSOLE_MAP = consolefont.build_map(consolefont.font_chars())
    try:
        curses.wrapper(main, opts)
    except Exit:
        pass
    except KeyboardInterrupt:
        pass
    finally:
        core.reset_console_palette()     # leave the console with its normal colours
    print("\033[36m◆ PhotonOS\033[0m session ended. Type 'photon' to return.")
