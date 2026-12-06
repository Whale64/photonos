"""Installed programs: finds terminal programs on the Pi and turns them into Home-screen apps.

Sources (merged, de-duplicated by command):
  1. A catalogue of well-known terminal programs (htop, vim, mc, ...) that are present on PATH
  2. .desktop files with Terminal=true (what Debian packages register for text-mode apps)
  3. Packages installed through the PhotonOS Packages app (their /usr/bin binaries)
  4. Custom programs the user added by hand
"""
import os
import shlex
import shutil

from .core import App, load_json, save_json
from .sysinfo import run

# (display name, command, description, pause-after-exit)
CATALOG = [
    ("htop", "htop", "Interactive process viewer", False),
    ("btop", "btop", "Beautiful resource monitor", False),
    ("bpytop", "bpytop", "Resource monitor", False),
    ("glances", "glances", "All-in-one system monitor", False),
    ("Midnight Cmdr", "mc", "Two-pane file manager", False),
    ("ranger", "ranger", "Vim-style file manager", False),
    ("nnn", "nnn", "Tiny fast file manager", False),
    ("ncdu", "ncdu ~", "Disk usage explorer", False),
    ("vim", "vim", "The classic modal editor", False),
    ("nano", "nano", "Simple text editor", False),
    ("micro", "micro", "Modern, friendly text editor", False),
    ("emacs", "emacs -nw", "Extensible editor", False),
    ("tmux", "tmux", "Terminal multiplexer", False),
    ("screen", "screen", "Terminal multiplexer", False),
    ("w3m", "w3m https://lite.duckduckgo.com/lite/", "Text web browser", False),
    ("lynx", "lynx https://lite.duckduckgo.com/lite/", "Text web browser", False),
    ("cmus", "cmus", "Console music player", False),
    ("mocp", "mocp", "Music on Console player", False),
    ("cava", "cava", "Audio visualizer", False),
    ("irssi", "irssi", "IRC chat client", False),
    ("weechat", "weechat", "Chat client", False),
    ("neomutt", "neomutt", "Email client", False),
    ("mutt", "mutt", "Email client", False),
    ("newsboat", "newsboat", "RSS feed reader", False),
    ("calcurse", "calcurse", "Calendar and planner", False),
    ("bc", "bc -l", "Arbitrary precision calculator", False),
    ("Python", "python3", "Interactive Python shell", False),
    ("nmtui", "nmtui", "Network setup (official text UI)", False),
    ("raspi-config", "sudo raspi-config", "Official Raspberry Pi setup tool", False),
    ("alsamixer", "alsamixer", "Sound mixer", False),
    ("nload", "nload", "Network traffic monitor", False),
    ("iftop", "sudo iftop", "Bandwidth by connection", False),
    ("speedtest-cli", "speedtest-cli", "Internet speed test", True),
    ("neofetch", "neofetch", "System info with logo", True),
    ("fastfetch", "fastfetch", "System info with logo", True),
    ("tty-clock", "tty-clock -c -s", "Big terminal clock", False),
    ("cmatrix", "cmatrix", "Matrix rain", False),
    ("sl", "sl", "Steam locomotive", False),
    ("bastet", "bastet", "Falling blocks game", False),
    ("ninvaders", "ninvaders", "Space shooter game", False),
    ("moon-buggy", "moon-buggy", "Lunar driving game", False),
    ("nethack", "nethack", "Dungeon adventure", False),
    ("lazygit", "lazygit", "Git in a friendly UI", False),
    ("tig", "tig", "Git history browser", False),
    ("aptitude", "sudo aptitude", "Package manager UI", False),
]

SKIP_BINARIES = {"bash", "sh", "dash", "photon", "sudo", "su", "login", "env"}


class ExternalApp(App):
    """A Home-screen tile that runs a program on the real terminal."""
    cat = "Installed"
    singleton = False
    external = True
    command = ""
    pause = False

    def on_focus(self):
        rc = self.os.run_external(self.command, pause=self.pause, shell=True, title=self.name)
        self.os.close_app(self)
        if rc not in (0, None, 130) and not self.pause:
            self.os.toast("%s exited with code %s" % (self.name, rc), "warn", 4)


def _icon(name):
    label = "".join(ch for ch in name if ch.isalnum())[:4].lower() or "app"
    return ("┌────┐", "│%s│" % label.center(4))


def make_app(name, command, desc, pause=False, source="catalog"):
    return type("Prog_" + "".join(ch for ch in name if ch.isalnum()), (ExternalApp,), dict(
        name=name, command=command, desc=desc or ("Run " + command), pause=pause,
        icon=_icon(name), source=source, hints=()))


def _binary(command):
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    if parts and parts[0] == "sudo" and len(parts) > 1:
        parts = parts[1:]
    return parts[0] if parts else None


def _desktop_entries():
    out = []
    dirs = ["/usr/share/applications", "/usr/local/share/applications",
            os.path.expanduser("~/.local/share/applications")]
    for d in dirs:
        try:
            files = [f for f in os.listdir(d) if f.endswith(".desktop")]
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
                        if in_entry and "=" in line:
                            k, v = line.split("=", 1)
                            info.setdefault(k.strip(), v.strip())
            except OSError:
                continue
            if info.get("Terminal", "").lower() != "true" or info.get("NoDisplay", "").lower() == "true":
                continue
            if info.get("Type", "Application") != "Application" or not info.get("Exec"):
                continue
            cmd = " ".join(p for p in info["Exec"].split() if not p.startswith("%"))
            out.append((info.get("Name", f[:-8]), cmd, info.get("Comment", "")))
    return out


def _package_binaries(pkg):
    rc, out = run(["dpkg", "-L", pkg], timeout=5)
    if rc != 0:
        return []
    bins = [l.strip() for l in out.splitlines()
            if l.startswith(("/usr/bin/", "/usr/games/", "/usr/local/bin/", "/bin/")) and os.path.isfile(l.strip())]
    bins.sort(key=lambda b: (os.path.basename(b) != pkg, len(b)))
    return bins


def note_installed(pkg):
    """Remember a package installed from the Packages app so its program gets a Home tile."""
    pk = load_json("programs.json", {})
    pk.setdefault("packages", {})
    bins = _package_binaries(pkg)
    pk["packages"][pkg] = bins[:1]
    save_json("programs.json", pk)
    return bool(bins)


def forget_package(pkg):
    pk = load_json("programs.json", {})
    if pkg in pk.get("packages", {}):
        del pk["packages"][pkg]
        save_json("programs.json", pk)


def scan(cfg, builtin_names=()):
    """Return a list of ExternalApp classes for what is installed right now."""
    found, seen_cmd, seen_name = [], set(), {n.lower() for n in builtin_names}
    hidden = set(cfg.get("hidden_programs", []) or [])

    def add(name, cmd, desc, pause=False, source="catalog", check=True):
        b = _binary(cmd)
        if not b:
            return
        # the user's own programs may run anything ("bash ~/backup.sh") and aren't hidden by name
        if source != "custom" and (b in SKIP_BINARIES or name in hidden):
            return
        if check and not shutil.which(b):
            return
        key = cmd.split()[0] if not cmd.startswith("sudo ") else cmd.split()[1]
        if source == "custom":
            key = cmd.strip()          # two scripts both run with bash are different programs
        if key in seen_cmd or name.lower() in seen_name:
            return
        seen_cmd.add(key)
        seen_name.add(name.lower())
        found.append(make_app(name, cmd, desc, pause, source))

    for c in cfg.get("custom_apps", []) or []:
        if c.get("name") and c.get("cmd"):
            add(c["name"], c["cmd"], c.get("desc", "Custom program"), bool(c.get("pause")), "custom", check=False)
    for pkg, bins in sorted(load_json("programs.json", {}).get("packages", {}).items()):
        if bins and os.path.isfile(bins[0]):
            cat = next((e for e in CATALOG if _binary(e[1]) == os.path.basename(bins[0])), None)
            if cat:
                add(cat[0], cat[1], cat[2], cat[3], "package")
            else:
                add(pkg, bins[0], "Installed with Packages", False, "package")
    for name, cmd, desc, pause in CATALOG:
        add(name, cmd, desc, pause)
    for name, cmd, desc in _desktop_entries():
        add(name, cmd, desc, False, "desktop")
    order = {"custom": 0, "package": 1, "catalog": 2, "desktop": 3}
    found.sort(key=lambda a: (order.get(a.source, 9), a.name.lower()))
    return found
