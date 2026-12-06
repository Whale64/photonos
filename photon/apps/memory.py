"""Memory: RAM, zram and swap at a glance, plus one-key zram setup, swappiness and swap file size."""
import os
import shutil
import time

from ..core import GL, App, ListView, fmt_bytes, is_enter
from ..sysinfo import read
from .system import bg

ZRAM_CONF = "/etc/default/zramswap"
DPHYS_CONF = "/etc/dphys-swapfile"
SYSCTL_CONF = "/etc/sysctl.d/99-photonos-swap.conf"

ZRAM_SETUP = r"""
set -e
echo "Installing zram-tools..."
apt-get install -y zram-tools
printf 'ALGO=zstd\nPERCENT=50\nPRIORITY=100\n' > /etc/default/zramswap
systemctl enable zramswap >/dev/null 2>&1 || true
systemctl restart zramswap || true
sleep 1
if ! grep -q zram /proc/swaps; then
    echo "zstd isn't available on this kernel, using lz4 instead"
    sed -i 's/^ALGO=.*/ALGO=lz4/' /etc/default/zramswap
    systemctl restart zramswap || true
    sleep 1
fi
if grep -q zram /proc/swaps; then echo; echo "zram is on:"; grep zram /proc/swaps; else echo "zram could not be started"; exit 1; fi
"""

ZRAM_OFF = r"""
systemctl disable --now zramswap && echo "zram is off"
"""


def swaps():
    """List of dicts from /proc/swaps: name, kind, size, used, prio (bytes)."""
    out = []
    for line in read("/proc/swaps").splitlines()[1:]:
        p = line.split()
        if len(p) >= 5:
            try:
                out.append(dict(name=p[0], kind=p[1], size=int(p[2]) * 1024, used=int(p[3]) * 1024, prio=int(p[4])))
            except ValueError:
                pass
    return out


def zram_stats(dev):
    """(original bytes, compressed bytes, algorithm) for /dev/zramN."""
    base = "/sys/block/%s" % os.path.basename(dev)
    mm = read(base + "/mm_stat").split()
    orig = comp = 0
    if len(mm) >= 2:
        try:
            orig, comp = int(mm[0]), int(mm[1])
        except ValueError:
            pass
    alg = read(base + "/comp_algorithm")
    sel = next((w.strip("[]") for w in alg.split() if w.startswith("[")), alg.strip() or "?")
    return orig, comp, sel


def conf_value(path, key, default=None):
    for line in read(path).splitlines():
        line = line.strip()
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"')
    return default


def top_memory(n=10):
    page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    agg = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        statm = read("/proc/%s/statm" % pid).split()
        name = read("/proc/%s/comm" % pid).strip()
        if len(statm) < 2 or not name:
            continue
        try:
            rss = int(statm[1]) * page
        except ValueError:
            continue
        if rss:
            cnt, tot = agg.get(name, (0, 0))
            agg[name] = (cnt + 1, tot + rss)   # group e.g. all chromium processes together
    return sorted(((tot, name, cnt) for name, (cnt, tot) in agg.items()), reverse=True)[:n]


class Memory(App):
    name = "RAM & Swap"
    icon = ("┌┬┬┬┐ ", "└┴┴┴┘ ")
    cat = "Settings"
    desc = "RAM, zram and swap: see usage and speed up your Pi"
    interval = 2.0
    hints = (("Enter", "Change"), ("z", "zram on/off"), ("s", "Swappiness"), ("f", "Swap file"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView(["zram", "swappiness", "swapfile"])
        self.top = []
        self._new = False
        self.refresh_top()

    def refresh_top(self):
        def work():
            self.top = top_memory()
            self._new = True
        bg(work)

    def tick(self):
        self._last = getattr(self, "_last", 0)
        if time.time() - self._last > 4:
            self._last = time.time()
            self.refresh_top()
        return True

    # ------------------------------------------------------------- state
    def zram_devs(self):
        return [s for s in swaps() if "zram" in s["name"]]

    def other_swaps(self):
        return [s for s in swaps() if "zram" not in s["name"]]

    @staticmethod
    def zram_tools():
        return os.path.exists(ZRAM_CONF) and bool(shutil.which("zramswap") or os.path.exists("/usr/sbin/zramswap"))

    @staticmethod
    def swappiness():
        try:
            return int(read("/proc/sys/vm/swappiness").strip())
        except ValueError:
            return None

    @staticmethod
    def dphys():
        return os.path.exists(DPHYS_CONF) and bool(shutil.which("dphys-swapfile") or os.path.exists("/sbin/dphys-swapfile"))

    # ------------------------------------------------------------- actions
    def root(self, script, title):
        rc = self.os.run_external(self.os.sudo(["bash", "-c", script]), pause=True, title=title)
        self.os.sys.update(force=True)
        return rc

    def toggle_zram(self):
        if self.zram_devs():
            if not self.zram_tools():
                self.os.message("zram is managed by Raspberry Pi OS", [
                    "zram is already on and was set up by the system (rpi-swap or",
                    "zram-generator), so PhotonOS leaves it alone. Nothing to do!"])
                return
            if self.os.confirm("Turn zram off?", danger=True):
                self.root(ZRAM_OFF, "Turning zram off")
            return
        if self.os.confirm("Turn on zram? (compressed swap in RAM, about 1.5-2x usable memory)"):
            if self.root(ZRAM_SETUP, "Setting up zram") == 0:
                self.toast("zram is on. Apps can now use more memory", "ok")

    def set_swappiness(self):
        opts = [(10, "10   swap only when really needed (no zram)"),
                (60, "60   Linux default"),
                (100, "100  recommended with zram"),
                (150, "150  swap early to zram, keeps more RAM free")]
        cur = self.swappiness()
        sel = next((i for i, (v, _) in enumerate(opts) if v == cur), 2)
        i = self.os.choose("Swappiness (now %s)" % cur, [t for _, t in opts], sel)
        if i is None:
            return
        v = opts[i][0]
        script = ("echo 'vm.swappiness=%d' > %s && sysctl -q -w vm.swappiness=%d && echo 'Swappiness is now %d'"
                  % (v, SYSCTL_CONF, v, v))
        if self.root(script, "Setting swappiness") == 0:
            self.toast("Swappiness set to %d (kept after reboot)" % v, "ok")

    def set_swapfile(self):
        if not self.dphys():
            files = ", ".join(s["name"] for s in self.other_swaps()) or "none"
            self.os.message("Swap file", [
                "Your swap isn't managed by dphys-swapfile, so PhotonOS can't",
                "resize it here. Current swap: " + files,
                "", "zram works fine alongside it: press z to add it."])
            return
        cur = conf_value(DPHYS_CONF, "CONF_SWAPSIZE", "100")
        sizes = [0, 512, 1024, 2048, 4096]
        labels = ["Off", "512 MB", "1 GB", "2 GB (good with zram)", "4 GB (only for heavy apps)"]
        sel = sizes.index(int(cur)) if cur.isdigit() and int(cur) in sizes else 3
        i = self.os.choose("Swap file size (now %s MB)" % cur, labels, sel)
        if i is None:
            return
        mb = sizes[i]
        if mb:
            st = os.statvfs("/var")
            free_mb = st.f_bavail * st.f_frsize // (1024 * 1024)
            have = int(cur) if cur.isdigit() else 0
            if mb - have > free_mb - 500:
                self.os.message("Not enough space", ["A %d MB swap file needs more free space on the SD card." % mb,
                                                     "Free: %d MB. Try the Cleaner app, or pick a smaller size." % free_mb])
                return
            script = r"""
set -e
dphys-swapfile swapoff || true
sed -i '/^#\?CONF_SWAPSIZE=/d;/^#\?CONF_MAXSWAP=/d' /etc/dphys-swapfile
echo 'CONF_SWAPSIZE=%d' >> /etc/dphys-swapfile
echo 'CONF_MAXSWAP=%d' >> /etc/dphys-swapfile
echo 'Creating a %d MB swap file (this can take a minute)...'
dphys-swapfile setup
dphys-swapfile swapon
systemctl enable dphys-swapfile >/dev/null 2>&1 || true
echo 'Done'; grep -v zram /proc/swaps
""" % (mb, max(mb, 2048), mb)
        else:
            script = r"""
dphys-swapfile swapoff || true
dphys-swapfile uninstall || true
sed -i '/^#\?CONF_SWAPSIZE=/d' /etc/dphys-swapfile
echo 'CONF_SWAPSIZE=0' >> /etc/dphys-swapfile
systemctl disable dphys-swapfile >/dev/null 2>&1 || true
echo 'Swap file is off'
"""
        if self.root(script, "Changing the swap file") == 0:
            self.toast("Swap file updated", "ok")

    def run_row(self, row):
        {"zram": self.toggle_zram, "swappiness": self.set_swappiness, "swapfile": self.set_swapfile}[row]()

    def key(self, k):
        if k == "z":
            self.toggle_zram()
        elif k == "s":
            self.set_swappiness()
        elif k == "f":
            self.set_swapfile()
        elif is_enter(k) and self.lv.current:
            self.run_row(self.lv.current)
        elif self.lv.key(k):
            pass
        else:
            return False
        return True

    # ------------------------------------------------------------- drawing
    def meter(self, p, y, label, used, total, role, extra=""):
        A = self.A
        w = max(10, p.w - 9 - 21 - 24)
        p.put(y, 0, label.ljust(9), A("hi"))
        p.bar(y, 9, w, used / total if total else 0, A(role), A("dim"))
        txt = "%s / %s" % (fmt_bytes(used), fmt_bytes(total)) if total else "off"
        p.put(y, 10 + w, (" " + txt).ljust(20)[:20], A("norm"))
        if extra:
            p.put(y, 31 + w, extra[: max(0, p.w - 31 - w)], A("dim"))

    def draw(self, c):
        A, s = self.A, self.os.sys
        zr, others = self.zram_devs(), self.other_swaps()
        rows = 1 + max(1, len(zr)) + max(1, len(others)) + 2
        top_h = rows + 2
        p = self.panel(c, 0, 0, top_h, c.w, "Memory", True)
        self.meter(p, 0, "RAM", s.mem_used, s.mem_total, "acc", "+%s cache" % fmt_bytes(s.mem_cached))
        y = 1
        comp_saved = 0
        for z in zr:
            orig, comp, alg = zram_stats(z["name"])
            ratio = ("%.1fx" % (orig / comp)) if comp else "-"
            comp_saved += max(0, orig - comp)
            self.meter(p, y, "zram", z["used"], z["size"], "ok", "%s %s prio %d" % (alg, ratio, z["prio"]))
            y += 1
        if not zr:
            p.put(y, 0, "zram".ljust(9), A("hi"))
            p.put(y, 9, "off - press z to turn on (makes RAM go further)", A("warn"))
            y += 1
        for sw in others:
            self.meter(p, y, "swap", sw["used"], sw["size"], "warn",
                       "%s prio %d" % (os.path.basename(sw["name"]), sw["prio"]))
            y += 1
        if not others:
            p.put(y, 0, "swap".ljust(9), A("hi"))
            p.put(y, 9, "no swap file", A("dim"))
            y += 1
        total_swap_used = sum(x["used"] for x in others)
        if total_swap_used > 256 * 1024 * 1024:
            msg, role = "%s Lots of swapping to the SD card: close some apps%s." % (
                GL.warn if hasattr(GL, "warn") else "!", "" if zr else ", or turn on zram"), "warn"
        elif s.mem_total and s.mem_avail / s.mem_total < 0.1:
            msg, role = "Memory is nearly full.", "warn"
        else:
            msg, role = "%s %s available for apps" % (GL.check, fmt_bytes(s.mem_avail)), "ok"
            if comp_saved:
                msg += "   zram is saving %s" % fmt_bytes(comp_saved)
        p.put(y + 1, 0, msg[: p.w], A(role))

        lh = c.h - top_h
        if lh < 5:
            return
        lw = c.w if c.w < 90 else c.w * 3 // 5
        q = self.panel(c, top_h, 0, lh, lw, "Settings")
        sw_val = self.swappiness()
        dconf = conf_value(DPHYS_CONF, "CONF_SWAPSIZE") if self.dphys() else None
        values = {
            "zram": ("zram (compressed swap)", ("on" + (" (system)" if not self.zram_tools() else "")) if zr else "off"),
            "swappiness": ("Swappiness", str(sw_val)),
            "swapfile": ("Swap file size", (dconf + " MB") if dconf else
                         (fmt_bytes(sum(x["size"] for x in others)) + " (not managed)" if others else "none")),
        }
        info = {
            "zram": ["Keeps swapped memory compressed in RAM instead of on the",
                     "SD card. Much faster than a swap file, and saves SD wear.",
                     "Recommended on a Pi 3."],
            "swappiness": ["How eagerly Linux moves idle memory to swap (0-200).",
                           "With zram, 100 or more is good. Without, 10-60."],
            "swapfile": ["Slow backup swap on the SD card, used after zram fills.",
                         "1-2 GB is plenty. Managed with dphys-swapfile."],
        }

        def row(cc, yy, x, w, item, sel):
            label, val = values[item]
            cc.put(yy, x, (" " + label).ljust(w)[:w], A("sel") if sel else A("norm"))
            cc.put(yy, x + w - len(val) - 1, val, A("sel") if sel else A("acc2"))
        self.lv.draw(q, 0, 0, 3, q.w, row, scrollbar=False)
        for i, line in enumerate(info.get(self.lv.current, [])):
            if 4 + i < q.h:
                q.put(4 + i, 1, line[: q.w - 1], A("dim"))
        if q.h > 8:
            q.put(min(q.h - 1, 8), 1, "Enter changes the selected setting."[: q.w - 1], A("dim"))
        if lw < c.w:
            t = self.panel(c, top_h, lw, lh, c.w - lw, "Biggest memory users")
            for i, (rss, name, cnt) in enumerate(self.top[: t.h]):
                label = name + (" x%d" % cnt if cnt > 1 else "")
                t.put(i, 0, label[: t.w - 10], A("norm"))
                t.right(i, fmt_bytes(rss), A("acc2"))


APPS = [Memory]
