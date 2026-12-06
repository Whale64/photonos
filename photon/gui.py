"""Graphical (GUI) apps: found from .desktop files, launched full-screen with the cage kiosk compositor.

cage takes over the Pi's screen for one app and hands it back when the app closes, so PhotonOS
keeps running underneath and nothing graphical uses memory while you're in the text desktop.
"""
import os
import re
import shlex
import shutil
import subprocess
import textwrap

from .core import App, data_path

DESKTOP_DIRS = ["/usr/share/applications", "/usr/local/share/applications",
                os.path.expanduser("~/.local/share/applications")]
# launchers that make no sense full-screen on their own
SKIP_EXEC = {"lxterminal", "xterm", "uxterm", "x-terminal-emulator", "lxsession-logout", "lxpanelctl",
             "pcmanfm-qt", "xdg-open", "lxappearance", "obconf", "openbox", "wayfire", "labwc",
             "squeekboard", "wf-panel-pi", "nm-connection-editor", "debian-uxterm", "rp-prefapps"}
SKIP_CATEGORIES = {"TerminalEmulator", "Screensaver", "DesktopSettings", "X-XFCE-SettingsDialog"}


def has_cage():
    return bool(shutil.which("cage"))


def has_xwayland():
    return bool(shutil.which("Xwayland"))


def _ancestors(limit=40):
    """Names of the processes above this one (parent, grandparent, ...)."""
    names, pid = [], os.getpid()
    for _ in range(limit):
        try:
            with open("/proc/%d/stat" % pid) as f:
                st = f.read()
            ppid = int(st[st.rindex(")") + 2:].split()[1])
            with open("/proc/%d/comm" % ppid) as f:
                names.append(f.read().strip())
        except (OSError, ValueError, IndexError):
            break
        if ppid <= 1:
            break
        pid = ppid
    return names


def remote_kind():
    """'ssh', 'pi-connect', 'remote' (some other pseudo-terminal) or None on the Pi's own screen."""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_CLIENT") or os.environ.get("SSH_TTY"):
        return "ssh"
    anc = _ancestors()
    if any(n.startswith("rpi-connect") for n in anc):
        return "pi-connect"
    if any(n in ("sshd", "dropbear") or n.startswith("sshd") for n in anc):
        return "ssh"
    if on_local_screen_tty() or in_desktop():
        return None          # the Pi's console, or a terminal window in a desktop on the Pi itself
    return "remote"


def in_desktop():
    """Inside a graphical session on the Pi (e.g. PhotonOS in a desktop terminal window)."""
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def on_local_screen_tty():
    for fd in (0, 1, 2):
        try:
            return bool(re.match(r"/dev/tty\d+$", os.ttyname(fd)))
        except OSError:
            continue
    return False


def on_local_screen():
    """True on the Pi's own console (tty1..tty12), false over SSH, Raspberry Pi Connect, etc."""
    return remote_kind() is None and on_local_screen_tty()


REMOTE_MSG = {
    "ssh": "You're connected over SSH. GUI apps only open on a monitor plugged into the Pi, "
           "so this won't open here. Use the Pi's own screen and keyboard to open it.",
    "pi-connect": "You're using the Raspberry Pi Connect remote shell, which can only show text. "
                  "GUI apps only open on a monitor plugged into the Pi. Use the Pi's own screen to open it.",
    "remote": "This terminal isn't the Pi's own screen, so GUI apps can't open here. "
              "Use a monitor and keyboard plugged into the Pi.",
}


def status():
    """(ok, reason) for whether a GUI app can be shown right now. Remote sessions never open GUI apps."""
    kind = remote_kind()
    if kind:
        return False, REMOTE_MSG[kind]
    if in_desktop():
        return True, "desktop"
    if not has_cage():
        return False, "Graphics support isn't installed yet. Open GUI Setup to add it (one step)."
    return True, "cage"


def wrap(text, width=60):
    out = []
    for para in text.split("\n"):
        out.extend(textwrap.wrap(para, width, break_long_words=False, break_on_hyphens=False) or [""])
    return out


def _clean_exec(cmd):
    cmd = re.sub(r"\s%[a-zA-Z]", "", cmd)      # drop %f %U %i ... field codes
    return cmd.replace("%%", "%").strip()


def _binary(cmd):
    try:
        parts = shlex.split(cmd)
    except ValueError:
        return None
    while parts and (parts[0] == "env" or "=" in parts[0]):
        parts = parts[1:]
    return parts[0] if parts else None


def desktop_entries():
    out, seen = [], set()
    for d in DESKTOP_DIRS:
        try:
            files = sorted(f for f in os.listdir(d) if f.endswith(".desktop"))
        except OSError:
            continue
        for f in files:
            info, in_entry = {}, False
            try:
                with open(os.path.join(d, f), errors="replace") as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith("["):
                            in_entry = line == "[Desktop Entry]"
                            continue
                        if in_entry and "=" in line and not line.startswith("#"):
                            k, v = line.split("=", 1)
                            info.setdefault(k.strip(), v.strip())
            except OSError:
                continue
            if info.get("Type", "Application") != "Application" or not info.get("Exec"):
                continue
            if any(info.get(k, "").lower() == "true" for k in ("Terminal", "NoDisplay", "Hidden")):
                continue
            if info.get("OnlyShowIn"):
                continue
            cats = set(filter(None, info.get("Categories", "").split(";")))
            if cats & SKIP_CATEGORIES:
                continue
            cmd = _clean_exec(info["Exec"])
            b = _binary(cmd)
            if not b or os.path.basename(b) in SKIP_EXEC:
                continue
            try_exec = info.get("TryExec")
            if (try_exec and not shutil.which(try_exec)) or not shutil.which(b):
                continue
            name = re.sub(r"\s*\(.*?\)", "", info.get("Name", f[:-8])).strip() or f[:-8]
            if name.lower() in seen:
                continue
            seen.add(name.lower())
            out.append((name, cmd, info.get("Comment") or info.get("GenericName") or "Graphical app", f))
    return out


def launch(shell, name, cmd):
    """Run a GUI app. Returns (rc, message-or-None)."""
    ok, how = status()
    if not ok:
        shell.message("Can't open %s here" % name, wrap(how), "warn")
        return None, how
    if how == "desktop":
        subprocess.Popen(cmd, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        shell.toast("Opening %s..." % name, "ok", 3)
        return 0, None
    log = data_path("gui.log")
    env = ""
    if not os.environ.get("XDG_RUNTIME_DIR") and os.path.isdir("/run/user/%d" % os.getuid()):
        env = "XDG_RUNTIME_DIR=/run/user/%d " % os.getuid()
    full = "%sexec cage -s -- sh -c %s 2>>%s" % (env, shlex.quote(cmd), shlex.quote(log))
    try:
        with open(log, "a") as fh:
            fh.write("\n--- %s: %s\n" % (name, cmd))
    except OSError:
        pass
    rc = shell.run_external(full, pause=False, shell=True, title="Opening %s (close it to come back)" % name)
    try:
        shell.scr.clear()        # the screen was in graphics mode: repaint everything
    except Exception:
        pass
    if rc not in (0, None, 130, 143):
        tail = ""
        try:
            with open(log, errors="replace") as fh:
                lines = [l.strip() for l in fh.readlines()[-40:] if l.strip() and not l.startswith("---")]
            hint = [l for l in lines if "permission" in l.lower() or "seat" in l.lower() or "failed" in l.lower()]
            tail = (hint or lines or [""])[-1][:160]
        except OSError:
            pass
        shell.message("%s closed with an error (%s)" % (name, rc),
                      wrap((tail + "\n\n" if tail else "") + "Details are in:\n" + log.replace(os.path.expanduser("~"), "~", 1)), "err")
    return rc, None


class GuiApp(App):
    """A Home-screen tile that opens a graphical app on the Pi's screen."""
    cat = "GUI"
    singleton = False
    external = True
    gui = True
    command = ""

    def on_focus(self):
        launch(self.os, self.name, self.command)
        self.os.close_app(self)


def _icon(name):
    label = "".join(ch for ch in name if ch.isalnum())[:4].lower() or "app"
    return ("█▀▀▀▀█", "█%s█" % label.center(4))


def make_app(name, command, desc, source="gui"):
    return type("Gui_" + "".join(ch for ch in name if ch.isalnum()), (GuiApp,), dict(
        name=name, command=command, desc=(desc or "Graphical app")[:54], icon=_icon(name),
        source=source, hints=()))


def scan(cfg, taken_names=()):
    hidden = set(cfg.get("hidden_programs", []) or [])
    taken = {n.lower() for n in taken_names}
    apps = []
    for name, cmd, desc, _f in desktop_entries():
        if name in hidden or name.lower() in taken:
            continue
        taken.add(name.lower())
        apps.append(make_app(name, cmd, desc))
    apps.sort(key=lambda a: a.name.lower())
    return apps
