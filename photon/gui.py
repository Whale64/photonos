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
             "squeekboard", "wf-panel-pi", "surf", "nm-connection-editor", "debian-uxterm", "rp-prefapps"}
SKIP_CATEGORIES = {"TerminalEmulator", "Screensaver", "DesktopSettings", "X-XFCE-SettingsDialog"}


def has_cage():
    return bool(shutil.which("cage"))


def has_split():
    """sway + foot: needed for the split layout (stats panel on the left, app on the right)."""
    return bool(shutil.which("sway") and shutil.which("foot"))


def screen_size():
    """(width, height) of the connected monitor, from the kernel's display info."""
    env = os.environ.get("PHOTON_GUI_RES", "")
    m = re.match(r"(\d+)x(\d+)", env)
    if m:
        return int(m.group(1)), int(m.group(2))
    try:
        for d in sorted(os.listdir("/sys/class/drm")):
            base = os.path.join("/sys/class/drm", d)
            try:
                with open(os.path.join(base, "status")) as f:
                    if f.read().strip() != "connected":
                        continue
                with open(os.path.join(base, "modes")) as f:
                    m = re.match(r"(\d+)x(\d+)", f.readline())
                if m:
                    return int(m.group(1)), int(m.group(2))
            except OSError:
                continue
    except OSError:
        pass
    return 1920, 1080


def _xterm_hex(n):
    base16 = ["000000", "800000", "008000", "808000", "000080", "800080", "008080", "c0c0c0",
              "808080", "ff0000", "00ff00", "ffff00", "0000ff", "ff00ff", "00ffff", "ffffff"]
    if n < 16:
        return base16[n]
    if n < 232:
        n -= 16
        lv = [0, 95, 135, 175, 215, 255]
        return "%02x%02x%02x" % (lv[n // 36], lv[(n // 6) % 6], lv[n % 6])
    g = 8 + (n - 232) * 10
    return "%02x%02x%02x" % (g, g, g)


def _keyboard_layout():
    layout = variant = ""
    try:
        with open("/etc/default/keyboard") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "XKBLAYOUT":
                    layout = v.strip('"')
                elif k == "XKBVARIANT":
                    variant = v.strip('"')
    except OSError:
        pass
    return layout, variant


PANEL_SHARE = 0.17   # the stats panel takes ~17% of the screen width, the app gets the rest


def split_command(cfg, name, cmd, log, urlbar=None):
    """Write a sway config + scripts for 'stats panel on the left, app on the right'; return the shell command."""
    from . import core
    w, h = screen_size()
    pw = max(180, int(w * PANEL_SHARE))
    font_px = max(10, min(22, int(pw / 26 / 0.6)))     # about 26 columns of text in the panel
    bg = _xterm_hex(core.THEMES.get(cfg.get("theme"), core.THEMES["Photon"])["bg"])
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    app_sh, panel_sh, conf = data_path("gui-app.sh"), data_path("gui-panel.sh"), data_path("gui-sway.conf")
    with open(app_sh, "w") as f:
        # the app's exit code tells PhotonOS afterwards whether it crashed
        # (unless the user closed it on purpose, which writes "quit" there first)
        st = shlex.quote(data_path("gui-app.status"))
        f.write("#!/bin/sh\n%s\nrc=$?\n[ -e %s ] || echo $rc > %s\nswaymsg exit\n" % (cmd, st, st))
    boot = "import sys; sys.path.insert(0, %r); from photon.guipanel import main; main(sys.argv[1])" % root
    with open(panel_sh, "w") as f:
        # start at the final size: if foot opens at its default 700x500 and sway then shrinks it, the
        # Pi 3 never redraws the area it uncovered and a dark block stays over the app
        f.write("#!/bin/sh\nexec foot --app-id=photon-panel --window-size-pixels=%dx%d --font=%s -o pad=0x0 "
                "python3 -c %s %s\n" % (pw, h, shlex.quote("monospace:pixelsize=%d" % font_px),
                                        shlex.quote(boot), shlex.quote(name)))
    bar = ""
    if urlbar:   # address bar across the top of the app area (Web); urlbar = file where surf writes its window id
        cell_h = int(font_px * 1.2 + 0.999)
        bh = 2 * cell_h + 6
        bar_sh = data_path("gui-urlbar.sh")
        bboot = "import sys; sys.path.insert(0, %r); from photon.urlbar import main; main(sys.argv[1])" % root
        with open(bar_sh, "w") as f:
            f.write("#!/bin/sh\nexec foot --app-id=photon-urlbar --window-size-pixels=%dx%d --font=%s -o pad=0x2 "
                    "python3 -c %s %s\n" % (w - pw, bh, shlex.quote("monospace:pixelsize=%d" % font_px),
                                            shlex.quote(bboot), shlex.quote(urlbar)))
        bar = """gaps top {bh}
no_focus [app_id="photon-urlbar"]
for_window [app_id="photon-urlbar"] floating enable, sticky enable, resize set width {bw} px height {bh} px, move absolute position {pw} 0
bindsym Ctrl+g [app_id="photon-urlbar"] focus
exec sh {sh}
""".format(bh=bh, bw=w - pw, pw=pw, sh=shlex.quote(bar_sh))
    layout, variant = _keyboard_layout()
    kb = ""
    if layout:
        kb = "input type:keyboard xkb_layout %s\n" % layout + (
            "input type:keyboard xkb_variant %s\n" % variant if variant else "")
    with open(conf, "w") as f:
        f.write("""# written by PhotonOS each time a GUI app opens
xwayland enable
default_border none
default_floating_border none
focus_follows_mouse no
output * bg #{bg} solid_color
gaps left {pw}
{kb}no_focus [app_id="photon-panel"]
for_window [app_id="photon-panel"] floating enable, sticky enable, resize set width {pw} px height {h} px, move absolute position 0 0
bindsym Ctrl+Mod1+q exec sh -c 'echo quit > {status}; swaymsg exit'
bindsym Ctrl+Mod1+BackSpace exec sh -c 'echo quit > {status}; swaymsg exit'
{bar}exec sh {panel}
exec sh {app}
""".format(status=shlex.quote(data_path("gui-app.status")), bg=bg, pw=pw, h=h, kb=kb, bar=bar, panel=shlex.quote(panel_sh), app=shlex.quote(app_sh)))
    return "exec sway -c %s 2>>%s" % (shlex.quote(conf), shlex.quote(log))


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
    if not (has_cage() or has_split()):
        return False, "Graphics support isn't installed yet. Open GUI Setup to add it (one step)."
    return True, "compositor"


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


# WebKit paints pages on the GPU through Skia, which leaves unpainted blocks on the Pi 3's GPU
# (OpenGL ES 2 only). These make it paint on the CPU, and keep any OpenGL it still uses in software.
WEBKIT_ENV = ("WEBKIT_DISABLE_DMABUF_RENDERER=1 WEBKIT_DISABLE_COMPOSITING_MODE=1 "
              "WEBKIT_SKIA_ENABLE_CPU_RENDERING=1 WEBKIT_SKIA_GPU_PAINTING_THREADS=0 LIBGL_ALWAYS_SOFTWARE=1")


def launch(shell, name, cmd, urlbar=None):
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
    # X11 apps (surf and most GUI apps) run through Xwayland, whose GPU paths (glamor, dma-buf) leave
    # stale or blank areas on the Pi 3's vc4 driver. Plain shared-memory buffers are reliable.
    # WebKit's own GPU paths misbehave there too.
    env = WEBKIT_ENV + " XWAYLAND_NO_GLAMOR=1 "
    xw = shutil.which("Xwayland")
    if xw:
        wrapper = data_path("xwayland-shm.sh")
        try:
            with open(wrapper, "w") as f:
                f.write('#!/bin/sh\nexec %s "$@" -shm\n' % shlex.quote(xw))
            os.chmod(wrapper, 0o755)
            env += "WLR_XWAYLAND=%s " % shlex.quote(wrapper)
        except OSError:
            pass
    if not os.environ.get("XDG_RUNTIME_DIR") and os.path.isdir("/run/user/%d" % os.getuid()):
        env += "XDG_RUNTIME_DIR=/run/user/%d " % os.getuid()
    split = has_split() and (shell.cfg["gui_layout"] != "full" or not has_cage())
    if split:
        full = env + split_command(shell.cfg.data, name, cmd, log, urlbar)
    else:
        full = "%sexec cage -s -- sh -c %s 2>>%s" % (env, shlex.quote(cmd), shlex.quote(log))
    try:
        with open(log, "a") as fh:
            fh.write("\n--- %s: %s\n" % (name, cmd))
    except OSError:
        pass
    status_file = data_path("gui-app.status")
    try:
        os.remove(status_file)
    except OSError:
        pass
    ooms = _oom_kills()
    rc = shell.run_external(full, pause=False, shell=True, title="Opening %s (close it or press Ctrl+Alt+Q to come back)" % name)
    try:
        shell.scr.clear()        # the screen was in graphics mode: repaint everything
    except Exception:
        pass
    if split and rc in (0, None):
        try:
            with open(status_file) as f:
                st = f.read().strip()
            if st != "quit":
                rc = int(st or 0)                  # the app's own exit code, not sway's
        except (OSError, ValueError):
            pass
    if ooms is not None and (_oom_kills() or 0) > ooms:
        shell.message("%s ran out of memory" % name, wrap(
            "The Pi ran out of memory, so Linux closed a program to save itself. Web pages are the "
            "biggest users: close other apps first, use simpler sites, or give the Pi more swap "
            "(the RAM & Swap app)."), "err")
        return rc, None
    if rc not in (0, None, 130, 143):
        tail = ""
        try:
            with open(log, errors="replace") as fh:
                lines = [l.strip() for l in fh.readlines()[-40:] if l.strip() and not l.startswith("---")]
            hint = [l for l in lines if "permission" in l.lower() or "seat" in l.lower() or "failed" in l.lower()]
            tail = (hint or lines or [""])[-1][:160]
        except OSError:
            pass
        why = {134: "it crashed (abort)", 135: "it crashed (bus error)", 136: "it crashed (maths error)",
               137: "it was killed", 139: "it crashed (segmentation fault)"}.get(rc, "error %s" % rc)
        shell.message("%s closed unexpectedly: %s" % (name, why),
                      wrap((tail + "\n\n" if tail else "") + "Details are in:\n" + log.replace(os.path.expanduser("~"), "~", 1)), "err")
    return rc, None


def _oom_kills():
    """How many programs the kernel has closed for lack of memory since boot."""
    try:
        with open("/proc/vmstat") as f:
            for line in f:
                if line.startswith("oom_kill "):
                    return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return None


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
