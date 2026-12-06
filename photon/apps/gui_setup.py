"""GUI Setup: installs graphics support (cage + Xwayland) and a few light graphical apps."""
import grp
import os
import pwd

from .. import gui
from ..core import GL, App, ListView, is_enter
from ..sysinfo import run
from .system import bg

# (package, display name, what it is, heavy?)
SUGGESTED = [
    ("thonny", "Thonny", "Python editor made for beginners", False),
    ("mousepad", "Mousepad", "Simple text editor", False),
    ("geany", "Geany", "Programmer's editor", False),
    ("pcmanfm", "PCManFM", "File manager", False),
    ("imv", "imv", "Image viewer", False),
    ("mpv", "mpv", "Video and music player", False),
    ("galculator", "Galculator", "Calculator", False),
    ("vlc", "VLC", "Media player", True),
    ("chromium", "Chromium", "Web browser (slow on a Pi 3)", True),
    ("firefox", "Firefox", "Web browser (slow on a Pi 3)", True),
]


def installed_packages(names):
    rc, out = run(["dpkg-query", "-W", "-f", "${Package} ${Status}\\n"] + list(names), timeout=10)
    have = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[-1] == "installed":
            have.add(parts[0])
    return have


class GuiSetup(App):
    name = "GUI Setup"
    icon = ("█▀▀▀▀█", "█ ++ █")
    cat = "GUI"
    desc = "Run graphical apps full-screen on the Pi's monitor"
    hints = (("Enter", "Install / remove"), ("g", "Graphics support"), ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView(SUGGESTED)
        self.have = set()
        self.loading = True
        self._new = False
        self.refresh()

    def refresh(self):
        self.loading = True

        def work():
            self.have = installed_packages(["cage", "sway", "foot", "xwayland"] + [p[0] for p in SUGGESTED])
            self.loading = False
            self._new = True
        bg(work)

    def tick(self):
        if self._new:
            self._new = False
            return True
        return False

    def on_focus(self):
        self.refresh()

    def groups_ok(self):
        try:
            user = pwd.getpwuid(os.getuid()).pw_name
            mine = {g.gr_name for g in grp.getgrall() if user in g.gr_mem}
            mine.add(grp.getgrgid(os.getgid()).gr_name)
        except (KeyError, OSError):
            return True, []
        if os.getuid() == 0:
            return True, []
        missing = [g for g in ("video", "render", "input") if g not in mine and self._group_exists(g)]
        return not missing, missing

    @staticmethod
    def _group_exists(g):
        try:
            grp.getgrnam(g)
            return True
        except KeyError:
            return False

    def install_support(self):
        if not self.os.confirm("Install graphics support and the Web browser (sway, foot, surf, about 120 MB)?"):
            return
        rc = self.os.run_external(self.os.sudo(["apt-get", "install", "-y", "sway", "foot", "xwayland", "cage", "fonts-dejavu-core", "surf", "x11-utils", "xdotool"]))
        ok, missing = self.groups_ok()
        if rc == 0 and missing:
            user = pwd.getpwuid(os.getuid()).pw_name
            self.os.run_external(self.os.sudo(["usermod", "-aG", ",".join(missing), user]))
            self.os.message("Almost there", gui.wrap(
                "You were added to the %s group(s). Log out and back in (or reboot) once, "
                "then GUI apps can use the screen." % ", ".join(missing)))
        elif rc == 0:
            self.toast("Graphics support installed", "ok")
        self.refresh()
        self.os.rescan_programs(wait=True)

    def key(self, k):
        if k == "g":
            self.install_support()
        elif k == "r":
            self.refresh()
        elif is_enter(k) and self.lv.current:
            pkg, name, what, heavy = self.lv.current
            if pkg in self.have:
                if self.os.confirm("Remove %s?" % name, danger=True):
                    self.os.run_external(self.os.sudo(["apt-get", "remove", "-y", pkg]))
            else:
                if heavy and not self.os.confirm("%s is heavy for a Pi 3 (1 GB RAM). Install anyway?" % name):
                    return True
                if not (gui.has_cage() or gui.has_split()) and self.os.confirm("Also install graphics support (needed to open it)?"):
                    self.os.run_external(self.os.sudo(["apt-get", "install", "-y", "sway", "foot", "xwayland", "cage", "fonts-dejavu-core", "surf", "x11-utils", "xdotool"]))
                rc = self.os.run_external(self.os.sudo(["apt-get", "install", "-y", pkg]))
                if rc == 0:
                    self.os.rescan_programs(wait=True)
                    self.os.toast("%s is on the GUI tab" % name, "ok", 5)
            self.refresh()
            self.os.rescan_programs()
        elif self.lv.key(k):
            pass
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        ok_mark, bad_mark = GL.check, "x"
        p = self.panel(c, 0, 0, 9, c.w, "Graphical apps", True)
        kind = gui.remote_kind()
        local = kind is None
        cage = gui.has_cage() or gui.has_split()
        split = gui.has_split()
        xw = "xwayland" in self.have or gui.has_xwayland()
        gok, missing = self.groups_ok()
        checks = [
            (cage, "Graphics support", "installed" if cage else "press g to install"),
            (split, "Stats panel layout (sway)", ("on" if self.cfg["gui_layout"] != "full" else "off (Settings > GUI layout)")
             if split else "press g to install"),
            (xw, "Xwayland, for older X11 apps", "installed" if xw else "press g to install"),
            (gok, "Permission to use the screen", "ok" if gok else "needs groups: " + ", ".join(missing)),
            (local, "Where you are", {"ssh": "SSH (GUI apps won't open)",
                                      "pi-connect": "Pi Connect remote shell (GUI apps won't open)",
                                      "remote": "not the Pi's screen (GUI apps won't open)"}.get(
                kind, "inside a desktop" if gui.in_desktop() else "the Pi's own screen")),
        ]
        for i, (good, label, detail) in enumerate(checks):
            p.put(i, 1, ok_mark if good else bad_mark, A("ok") if good else A("warn"))
            p.put(i, 3, label, A("norm"))
            p.put(i, 34, detail[: max(0, p.w - 35)], A("dim") if good else A("warn"))
        if not cage:
            msg = "Press g to add graphics support, then install an app below."
        elif not local:
            msg = "Ready. Open GUI apps from the Pi's own screen; they can't appear over a remote shell."
        else:
            msg = "Ready! Open apps from the GUI tab on Home. Close the app to come back here."
        p.put(5, 1, msg[: p.w - 2], A("acc"))
        how = ("next to a live stats panel. Ctrl+Alt+Q or Close app returns here."
               if split and self.cfg["gui_layout"] != "full" else "full-screen. Close the app to return here.")
        p.put(6, 1, ("Apps open one at a time, " + how)[: p.w - 2], A("dim"))
        label = " Install graphics support " if not cage else " Reinstall graphics "
        bx = p.w - len(label) - 1
        if bx > len(msg) + 3:
            p.put(5, bx, label, A("selbar"))
            p.hit(5, bx, 1, len(label), ("key", "g"))
        q = self.panel(c, 9, 0, c.h - 9, c.w, "Suggested apps  (Enter installs or removes)")
        if self.loading and not self.have:
            q.put(0, 1, "Checking what's installed...", A("dim"))
            return

        def row(cc, y, x, w, item, sel):
            pkg, name, what, heavy = item
            inst = pkg in self.have
            mark = GL.check if inst else " "
            state = "installed" if inst else ("heavy" if heavy else "")
            txt = " %s %-12s %s" % (mark, name, what)
            cc.put(y, x, txt[:w].ljust(w), A("sel") if sel else A("ok") if inst else A("norm"))
            if w > len(txt) + 12:
                cc.put(y, x + w - 11, state.rjust(10), A("sel") if sel else A("dim"))
        self.lv.draw(q, 0, 0, q.h, q.w, row, attr_sb=A("box"))


APPS = [GuiSetup]
