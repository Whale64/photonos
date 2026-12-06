"""System apps: Monitor, Processes, Pi Info, Services, Logs, Disks, Packages, Power."""
import curses
import os
import re
import shlex
import signal
import threading
import time

from ..core import (GL, KEY_ESC, App, LineEdit, ListView, ctrl, fmt_bytes, fmt_dur, is_char,
                    is_enter)
from ..sysinfo import THROTTLE_BITS, have, read, run


def bg(fn, *a):
    t = threading.Thread(target=fn, args=a, daemon=True)
    t.start()
    return t


class FilterMixin:
    """Adds a '/' live filter line to list apps."""
    filtering = False
    filt = None

    def filter_key(self, k):
        if self.filt is None:
            self.filt = LineEdit()
        if self.filtering:
            if is_enter(k) or k == KEY_ESC:
                self.filtering = False
                if k == KEY_ESC:
                    self.filt = LineEdit()
                self.refilter()
                return True
            self.filt.key(k)
            self.refilter()
            return True
        if k == "/":
            self.filtering = True
            return True
        return False

    def filter_text(self):
        return (self.filt.text if self.filt else "").lower()

    def draw_filter(self, c, y):
        A = self.A
        if self.filtering or self.filter_text():
            c.put(y, 0, " / ", A("sel"))
            self.filt.draw(c, y, 4, min(40, c.w - 5), A("input"), A("sel"), self.filtering)

    def refilter(self):
        pass


# =========================================================================== Monitor
class Monitor(App):
    name = "Monitor"
    icon = (" ▄ █ ", "▄█▄██")
    cat = "System"
    desc = "Live CPU, memory, thermal and network dashboard"
    interval = 1.0
    hints = (("p", "Processes"),)

    def __init__(self, os_):
        super().__init__(os_)
        self.thr = None
        self._thr_t = 0

    def tick(self):
        if time.time() - self._thr_t > 5:
            self._thr_t = time.time()
            if have("vcgencmd"):
                bg(self._load_thr)

    def _load_thr(self):
        self.thr = self.sys.throttled()

    def key(self, k):
        if k == "p":
            self.os.open_app("Processes")
            return True
        return False

    def draw(self, c):
        A, s = self.A, self.sys
        if c.w < 70 or c.h < 18:
            return self.draw_compact(c)
        hw = c.w // 2
        hh = c.h // 2
        # CPU
        p = self.panel(c, 0, 0, hh, hw, "CPU  %.0f%%" % s.cpu, True)
        y = 0
        for i, v in enumerate(s.cores):
            role = "ok" if v < 60 else "warn" if v < 85 else "err"
            p.put(y, 0, "core%d" % i, A("dim"))
            p.bar(y, 6, p.w - 13, v / 100, A(role), A("box"))
            p.put(y, p.w - 6, "%5.1f%%" % v, A("norm"))
            y += 1
        l1, l5, l15 = s.load
        p.put(y, 0, "load %.2f %.2f %.2f" % (l1, l5, l15), A("dim"))
        if s.freq:
            p.right(y, "%d MHz" % s.freq, A("acc2"))
        y += 1
        pct = lambda v: "%d%%" % v
        p.chart(y, 0, p.h - y, p.w, s.cpu_hist, A("acc"), 100, pct, A("box"), A("dim"))
        # Memory
        p = self.panel(c, 0, hw, hh, c.w - hw, "Memory  %s / %s" % (fmt_bytes(s.mem_used), fmt_bytes(s.mem_total)))
        p.put(0, 0, "RAM ", A("dim"))
        p.bar(0, 5, p.w - 12, s.mem_frac, A("acc2"), A("box"))
        p.put(0, p.w - 6, "%5.1f%%" % (s.mem_frac * 100), A("norm"))
        sf = s.swap_used / s.swap_total if s.swap_total else 0
        p.put(1, 0, "SWP ", A("dim"))
        p.bar(1, 5, p.w - 12, sf, A("warn"), A("box"))
        p.put(1, p.w - 6, "%5.1f%%" % (sf * 100), A("norm"))
        p.put(2, 0, "avail %s   cached %s   swap %s" % (fmt_bytes(s.mem_avail), fmt_bytes(getattr(s, "mem_cached", 0)), fmt_bytes(s.swap_total)), A("dim"))
        p.chart(3, 0, p.h - 3, p.w, s.mem_hist, A("acc2"), 100, pct, A("box"), A("dim"))
        # Thermal
        p = self.panel(c, hh, 0, c.h - hh, hw, "Thermal  " + self.os.fmt_temp(s.temp))
        if s.temp is None:
            p.put(0, 0, "No thermal sensor found", A("dim"))
        else:
            role = "ok" if s.temp < 60 else "warn" if s.temp < 75 else "err"
            p.put(0, 0, "SoC ", A("dim"))
            p.bar(0, 5, p.w - 12, (s.temp - 30) / 55, A(role), A("box"))
            p.put(0, p.w - 6, self.os.fmt_temp(s.temp).rjust(6), A(role))
        if self.thr is not None:
            if self.thr == 0:
                p.put(1, 0, "%s Power & throttling OK" % GL.check, A("ok"))
            else:
                bad = [n for b, n in THROTTLE_BITS if self.thr & (1 << b)]
                p.put(1, 0, "! " + bad[0], A("err"))
        else:
            p.put(1, 0, "throttle status n/a", A("dim"))
        p.chart(2, 0, p.h - 2, p.w, s.temp_hist, A("warn"), 90, lambda v: self.os.fmt_temp(v), A("box"), A("dim"))
        # Network & disk
        p = self.panel(c, hh, hw, c.h - hh, c.w - hw, "Network  " + s.ip)
        p.put(0, 0, "%s %9s/s" % (GL.down, fmt_bytes(s.rx_rate)), A("ok"))
        p.put(0, 16, "%s %9s/s" % (GL.up, fmt_bytes(s.tx_rate)), A("acc2"))
        if p.w >= 52:
            p.right(0, "total %s/%s" % (fmt_bytes(s.rx_total), fmt_bytes(s.tx_total)), A("dim"))
        total, used = s.disk("/")
        p.put(1, 0, "SD  ", A("dim"))
        p.bar(1, 5, p.w - 22, used / total if total else 0, A("acc"), A("box"))
        p.put(1, p.w - 16, "%s/%s" % (fmt_bytes(used), fmt_bytes(total)), A("norm"))
        gh = p.h - 2
        mx = max(max(s.rx_hist), max(s.tx_hist), 1024)
        rate = lambda v: fmt_bytes(v) + "/s"
        p.chart(2, 0, gh, p.w // 2 - 1, s.rx_hist, A("ok"), mx, rate, A("box"), A("dim"))
        p.chart(2, p.w // 2 + 1, gh, p.w - p.w // 2 - 1, s.tx_hist, A("acc2"), mx, rate, A("box"), A("dim"))

    def draw_compact(self, c):
        A, s = self.A, self.sys
        rows = [("CPU", s.cpu / 100, "%.0f%%" % s.cpu), ("MEM", s.mem_frac, "%.0f%%" % (s.mem_frac * 100)),
                ("TMP", ((s.temp or 30) - 30) / 55, self.os.fmt_temp(s.temp))]
        for i, (l, f, v) in enumerate(rows):
            c.put(1 + i, 2, l, A("dim"))
            c.bar(1 + i, 6, c.w - 16, f, A("acc"), A("box"))
            c.put(1 + i, c.w - 8, v, A("norm"))
        c.graph(5, 2, c.h - 6, c.w - 4, s.cpu_hist, A("acc"), maxv=100)


# =========================================================================== Processes
class Processes(App, FilterMixin):
    name = "Processes"
    icon = ("▀▀▀▀▀", "▀▀▀  ")
    cat = "System"
    desc = "Sortable process list, kill and inspect"
    interval = 2.0
    hints = (("s", "Sort"), ("/", "Filter"), ("k", "Kill"), ("K", "Force kill"), ("Enter", "Info"))
    SORTS = ["cpu", "mem", "pid", "name"]

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.sort = 0
        self.all = []
        self._t = 0
        self.sys.processes()
        self.refresh()

    def refresh(self):
        self.all = self.sys.processes()
        self._t = time.time()
        self.refilter()

    def refilter(self):
        key = self.SORTS[self.sort]
        f = self.filter_text()
        items = [p for p in self.all if not f or f in p["cmd"].lower() or f in p["user"]]
        rev = key in ("cpu", "mem")
        items.sort(key=lambda p: p["rss"] if key == "mem" else p[key], reverse=rev)
        cur = self.lv.current
        self.lv.set(items)
        if cur:
            for i, p in enumerate(items):
                if p["pid"] == cur["pid"]:
                    self.lv.sel = i
                    break

    def tick(self):
        if time.time() - self._t >= 2:
            self.refresh()
            return True

    def key(self, k):
        if self.filter_key(k):
            return True
        p = self.lv.current
        if k == "s":
            self.sort = (self.sort + 1) % len(self.SORTS)
            self.refilter()
        elif k in ("k", "K") and p:
            sig = signal.SIGKILL if k == "K" else signal.SIGTERM
            if self.os.confirm("Send %s to %d (%s)?" % (sig.name, p["pid"], p["name"]), danger=True):
                try:
                    os.kill(p["pid"], sig)
                    self.toast("Sent %s to %d" % (sig.name, p["pid"]), "ok")
                except PermissionError:
                    if self.os.confirm("Permission denied. Retry with sudo?"):
                        rc, _ = run(["sudo", "-n", "kill", "-%d" % sig.value, str(p["pid"])])
                        self.toast("sudo kill rc=%d" % rc, "ok" if rc == 0 else "err")
                except ProcessLookupError:
                    self.toast("Process already gone", "warn")
                self.refresh()
        elif is_enter(k) and p:
            self.os.message("Process %d" % p["pid"], [
                "Name     %s" % p["name"], "User     %s" % p["user"], "State    %s" % p["state"],
                "CPU      %.1f%%" % p["cpu"], "Memory   %s (%.1f%%)" % (fmt_bytes(p["rss"]), p["mem"]),
                "Threads  %d" % p["threads"], "", "Command:", p["cmd"][:200]])
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        key = self.SORTS[self.sort]
        head = " %6s %-9s %6s %6s %7s %s %s" % ("PID", "USER", "CPU%", "MEM%", "RSS", "S", "COMMAND")
        c.put(0, 0, head.ljust(c.w), A("bar"))
        col = {"pid": 1, "cpu": 18, "mem": 25, "name": 43}[key]
        lbl = {"pid": "   PID", "cpu": "  CPU%", "mem": "  MEM%", "name": "COMMAND"}[key]
        c.put(0, col, lbl, A("barhi"))
        c.right(0, "%d procs  sort:%s " % (len(self.lv.items), key), A("bar"))

        def row(cc, y, x, w, p, sel):
            cpu_role = "err" if p["cpu"] > 50 else "warn" if p["cpu"] > 15 else "norm"
            line = " %6d %-9s %6.1f %6.1f %7s %s %s" % (p["pid"], p["user"][:9], p["cpu"], p["mem"],
                                                        fmt_bytes(p["rss"]), p["state"], p["cmd"])
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
            else:
                cc.put(y, x, line[:w], A("norm"))
                cc.put(y, x + 18, "%6.1f" % p["cpu"], A(cpu_role))
                cc.put(y, x + 8, "%-9s" % p["user"][:9], A("dim") if p["user"] == "root" else A("acc2"))
        self.lv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))
        self.draw_filter(c, c.h - 1)


# =========================================================================== Pi Info
class PiInfo(App):
    name = "Pi Info"
    icon = ("┌┬┬┐", "└┴┴┘")
    cat = "System"
    desc = "Hardware, clocks, voltages, throttling and firmware"
    interval = 1.0
    hints = (("r", "Refresh"), ("c", "Edit config.txt"))

    def __init__(self, os_):
        super().__init__(os_)
        self.data = {}
        self.loading = True
        self._t = 0
        self.static = self._static()

    def _static(self):
        info = {}
        for line in read("/proc/cpuinfo").splitlines():
            if ":" in line:
                k, v = [x.strip() for x in line.split(":", 1)]
                if k in ("Revision", "Serial", "Model", "Hardware"):
                    info[k] = v
        info["cores"] = os.cpu_count()
        for f in ("/boot/firmware/config.txt", "/boot/config.txt"):
            if os.path.exists(f):
                info["config"] = f
                break
        return info

    def tick(self):
        if time.time() - self._t > 4:
            self._t = time.time()
            bg(self._load)
        if not self.loading and self.data.get("_new"):
            self.data["_new"] = False
            return True

    def _load(self):
        d = {}
        s = self.sys
        if have("vcgencmd"):
            for name, args in (("arm", ("measure_clock", "arm")), ("core", ("measure_clock", "core")),
                               ("v_core", ("measure_volts", "core")), ("v_sdram", ("measure_volts", "sdram_c")),
                               ("mem_arm", ("get_mem", "arm")), ("mem_gpu", ("get_mem", "gpu")),
                               ("fw", ("version",)), ("codec", ("codec_enabled", "H264"))):
                v = s.vcgencmd(*args)
                if v:
                    d[name] = v.splitlines()[0].split("=")[-1] if name != "fw" else v.splitlines()[0]
            d["thr"] = s.throttled()
        d["_new"] = True
        self.data = d
        self.loading = False

    def key(self, k):
        if k == "r":
            self._t = 0
            return True
        if k == "c":
            cfgf = self.static.get("config")
            if cfgf:
                self.os.open_app("Editor", path=cfgf)
            else:
                self.toast("config.txt not found", "warn")
            return True
        return False

    def draw(self, c):
        A, s, st, d = self.A, self.sys, self.static, self.data
        lw = min(c.w // 2, 56)
        p = self.panel(c, 0, 0, c.h, lw, "Board", True)
        rows = [
            ("Model", s.model), ("Revision", st.get("Revision", "-")), ("Serial", st.get("Serial", "-")[-8:]),
            ("Arch", s.arch), ("Cores", st.get("cores")), ("RAM", fmt_bytes(s.mem_total)),
            ("OS", s.os_name), ("Kernel", s.kernel), ("Hostname", s.hostname), ("IP", s.ip),
            ("Uptime", fmt_dur(s.uptime)), ("Firmware", d.get("fw", "-")),
            ("config.txt", st.get("config", "-")),
        ]
        for i, (k, v) in enumerate(rows):
            self.kv(p, i, 0, k, str(v)[: p.w - 12], 12)
        if s.is_pi and p.h > len(rows) + 8:
            art = ["┌──────────────────────┐", "│ ▪▪▪▪▪▪▪▪▪▪▪▪▪▪▪▪▪▪▪▪ │", "│ ┌────┐  RASPBERRY ┌──┤",
                   "│ │SoC │   PI       │▒▒│", "│ └────┘            └──┤", "└─┬──┬──┬─────────┬──┬─┘"]
            if GL.mode != "fancy":
                art = [a.replace("▪", ":") for a in art]
            for i, line in enumerate(art):
                p.put(p.h - len(art) + i, max(0, (p.w - len(line)) // 2), line, A("ok"))
        q = self.panel(c, 0, lw, c.h, c.w - lw, "Live")
        if self.loading:
            q.put(0, 0, "querying firmware...", A("dim"))
        elif not have("vcgencmd"):
            q.put(0, 0, "vcgencmd not found - not running on Raspberry Pi OS?", A("warn"))
        y = 0 if self.loading else 1
        live = [("ARM clock", self._mhz(d.get("arm")) or ("%s MHz" % s.freq if s.freq else "-")),
                ("Core clock", self._mhz(d.get("core")) or "-"), ("Core volts", d.get("v_core", "-")),
                ("SDRAM volts", d.get("v_sdram", "-")), ("ARM memory", d.get("mem_arm", "-")),
                ("GPU memory", d.get("mem_gpu", "-")), ("Temperature", self.os.fmt_temp(s.temp)),
                ("CPU load", "%.0f%%" % s.cpu)]
        for k, v in live:
            self.kv(q, y, 0, k, v, 13, A("acc"))
            y += 1
        y += 1
        q.put(y, 0, "Power / throttling", A("title"))
        y += 1
        thr = d.get("thr")
        if thr is None:
            q.put(y, 0, "unavailable", A("dim"))
        else:
            q.put(y, 0, "get_throttled = 0x%x" % thr, A("dim"))
            y += 1
            for bit, label in THROTTLE_BITS:
                on = bool(thr & (1 << bit))
                q.put(y, 0, ("%s %s" % (GL.cross if on else GL.check, label)), A("err") if on else A("ok"))
                y += 1
            if thr & 1:
                q.put(y + 1, 0, "Tip: use the official 5.1V 2.5A supply.", A("warn"))

    @staticmethod
    def _mhz(v):
        try:
            return "%d MHz" % (int(v) // 1000000)
        except (TypeError, ValueError):
            return None


# =========================================================================== Services
class Services(App, FilterMixin):
    name = "Services"
    icon = ("[==]", "[==]")
    cat = "System"
    desc = "systemd units: start, stop, restart, enable"
    interval = 1.0
    hints = (("Enter", "Status"), ("s", "Start"), ("x", "Stop"), ("r", "Restart"), ("e/d", "Enable/Disable"), ("a", "All"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.units = []
        self.show_all = False
        self.loading = True
        self._new = False
        bg(self.load)

    def load(self):
        rc, out = run(["systemctl", "list-units", "--type=service", "--all", "--no-legend",
                       "--no-pager", "--plain"], timeout=8)
        units = []
        if rc == 0:
            for line in out.splitlines():
                parts = line.split(None, 4)
                if len(parts) >= 4:
                    units.append(dict(unit=parts[0], load=parts[1], active=parts[2], sub=parts[3],
                                      desc=parts[4] if len(parts) > 4 else ""))
            # list-units only shows loaded units: add installed-but-unloaded ones (e.g. a disabled
            # ssh.service) so they can be found under "All" and enabled
            known = {u["unit"] for u in units}
            rc2, out2 = run(["systemctl", "list-unit-files", "--type=service", "--no-legend",
                             "--no-pager", "--plain"], timeout=8)
            if rc2 == 0:
                for line in out2.splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[0] not in known and not parts[0].endswith("@.service") \
                            and parts[1] != "alias":
                        known.add(parts[0])
                        units.append(dict(unit=parts[0], load="not-loaded", active="inactive", sub="dead",
                                          desc="(%s)" % parts[1]))
        self.units = units
        self.err = None if rc == 0 else out.strip()[:80]
        self.loading = False
        self._new = True

    def refilter(self):
        f = self.filter_text()
        items = [u for u in self.units if (self.show_all or u["active"] == "active")
                 and (not f or f in u["unit"].lower() or f in u["desc"].lower())]
        self.lv.set(items)

    def tick(self):
        if self._new:
            self._new = False
            self.refilter()
            return True

    def act(self, verb):
        u = self.lv.current
        if not u:
            return
        self.os.run_external(self.os.sudo(["systemctl", verb, u["unit"]]), pause=False)
        rc, out = run(["systemctl", "is-active", u["unit"]])
        self.toast("%s %s: %s" % (verb, u["unit"], out.strip()), "ok")
        bg(self.load)

    def key(self, k):
        if self.filter_key(k):
            return True
        u = self.lv.current
        if k == "a":
            self.show_all = not self.show_all
            self.refilter()
        elif k == "s":
            self.act("start")
        elif k == "x":
            if u and self.os.confirm("Stop %s?" % u["unit"], danger=True):
                self.act("stop")
        elif k == "r":
            self.act("restart")
        elif k == "e":
            self.act("enable")
        elif k == "d":
            self.act("disable")
        elif k == "R":
            self.loading = True
            bg(self.load)
        elif is_enter(k) and u:
            rc, out = run(["systemctl", "status", "--no-pager", "-n", "15", u["unit"]], timeout=5)
            self.os.message(u["unit"], [l[:120] for l in out.splitlines()][:40])
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        c.put(0, 0, (" %-36s %-9s %-10s %s" % ("UNIT", "ACTIVE", "SUB", "DESCRIPTION")).ljust(c.w), A("bar"))
        c.right(0, "%d shown (%s) " % (len(self.lv.items), "all" if self.show_all else "active"), A("bar"))
        if self.loading:
            c.put(2, 2, "Loading units...", A("dim"))
            return
        if getattr(self, "err", None):
            c.put(2, 2, self.err, A("warn"))

        def row(cc, y, x, w, u, sel):
            line = " %-36s %-9s %-10s %s" % (u["unit"][:36], u["active"], u["sub"], u["desc"])
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
                return
            cc.put(y, x, line[:w], A("norm"))
            role = {"active": "ok", "failed": "err", "inactive": "dim"}.get(u["active"], "warn")
            cc.put(y, x + 38, "%-9s" % u["active"], A(role))
        self.lv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))
        self.draw_filter(c, c.h - 1)


# =========================================================================== Logs
class Logs(App, FilterMixin):
    name = "Logs"
    icon = ("=== ", "==  ")
    cat = "System"
    desc = "journalctl viewer with filters and follow mode"
    interval = 1.0
    hints = (("f", "Follow"), ("p", "Priority"), ("k", "Kernel"), ("/", "Filter"), ("r", "Reload"))
    PRIOS = [None, "warning", "err"]

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.lines = []
        self.follow = False
        self.prio = 0
        self.kernel = False
        self._t = 0
        self._new = False
        bg(self.load)

    def load(self):
        if have("journalctl"):
            cmd = ["journalctl", "--no-pager", "-n", "500", "-o", "short", "-b"]
            if self.PRIOS[self.prio]:
                cmd += ["-p", self.PRIOS[self.prio]]
            if self.kernel:
                cmd.append("-k")
            rc, out = run(cmd, timeout=10)
        else:
            rc, out = run(["dmesg"], timeout=5)
        self.lines = out.splitlines()
        self._new = True

    def refilter(self):
        f = self.filter_text()
        at_end = self.lv.sel >= len(self.lv.items) - 1
        self.lv.set([l for l in self.lines if not f or f in l.lower()])
        if at_end or self.follow:
            self.lv.sel = max(0, len(self.lv.items) - 1)

    def tick(self):
        if self.follow and time.time() - self._t > 2:
            self._t = time.time()
            bg(self.load)
        if self._new:
            self._new = False
            self.refilter()
            return True

    def key(self, k):
        if self.filter_key(k):
            return True
        if k == "f":
            self.follow = not self.follow
        elif k == "p":
            self.prio = (self.prio + 1) % len(self.PRIOS)
            bg(self.load)
        elif k == "k":
            self.kernel = not self.kernel
            bg(self.load)
        elif k == "r":
            bg(self.load)
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        title = " journal  %s  prio:%s  %s" % ("kernel" if self.kernel else "boot",
                                                self.PRIOS[self.prio] or "all",
                                                "[FOLLOW]" if self.follow else "")
        c.put(0, 0, title.ljust(c.w), A("bar"))
        c.right(0, "%d lines " % len(self.lv.items), A("bar"))

        def row(cc, y, x, w, line, sel):
            low = line.lower()
            role = "err" if ("error" in low or "fail" in low) else "warn" if "warn" in low else "norm"
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
            else:
                cc.put(y, x, line[:15], A("dim"))
                cc.put(y, x + 15, line[15:w], A(role))
        self.lv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))
        self.draw_filter(c, c.h - 1)


# =========================================================================== Disks
def unescape_mount(path):
    """/proc/mounts writes space, tab, newline and backslash as octal escapes (\\040 ...)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), path)


class Disks(App):
    name = "Disks"
    icon = ("(===)", "(___)")
    cat = "System"
    desc = "Mounted filesystems and folder size analyzer"
    interval = 1.0
    hints = (("a", "Analyze folder"), ("Enter", "Drill in"), ("Bksp", "Up"))
    REAL = ("ext2", "ext3", "ext4", "vfat", "exfat", "ntfs", "ntfs3", "btrfs", "xfs", "f2fs", "fuseblk")

    def __init__(self, os_):
        super().__init__(os_)
        self.mounts = self.load()
        self.lv = ListView()
        self.scan_path = None
        self.scanning = False
        self._new = False

    def load(self):
        out = []
        seen = set()
        for line in read("/proc/mounts").splitlines():
            f = line.split()
            if len(f) < 3 or f[2] not in self.REAL or f[1] in seen:
                continue
            seen.add(f[1])
            mnt = unescape_mount(f[1])
            total, used = self.sys.disk(mnt)
            out.append(dict(dev=unescape_mount(f[0]), mnt=mnt, fs=f[2], total=total, used=used))
        return out

    def scan(self, path):
        self.scanning = True
        self.scan_path = path
        res = []
        try:
            entries = list(os.scandir(path))
        except OSError as e:
            self.toast(str(e), "err")
            entries = []
        for e in entries:
            size = 0
            try:
                if e.is_symlink():
                    continue
                if e.is_file():
                    size = e.stat().st_size
                elif e.is_dir():
                    for root, dirs, files in os.walk(e.path, onerror=lambda err: None):
                        for fn in files:
                            try:
                                size += os.lstat(os.path.join(root, fn)).st_size
                            except OSError:
                                pass
            except OSError:
                pass
            res.append((size, e.name, e.is_dir(follow_symlinks=False)))
        res.sort(reverse=True)
        self.lv.set(res, keep=False)
        self.scanning = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def key(self, k):
        if k == "a":
            p = self.os.prompt("Analyze folder", self.scan_path or os.path.expanduser("~"))
            if p:
                bg(self.scan, os.path.expanduser(p))
            return True
        if self.scan_path and not self.scanning:
            if is_enter(k) and self.lv.current and self.lv.current[2]:
                bg(self.scan, os.path.join(self.scan_path, self.lv.current[1]))
                return True
            if k in (curses.KEY_BACKSPACE, 127, 8):
                bg(self.scan, os.path.dirname(self.scan_path.rstrip("/")) or "/")
                return True
            return self.lv.key(k)
        return False

    def draw(self, c):
        A = self.A
        h1 = min(len(self.mounts) * 2 + 3, c.h // 2)
        p = self.panel(c, 0, 0, h1, c.w, "Filesystems", True)
        for i, m in enumerate(self.mounts):
            y = i * 2
            if y >= p.h:
                break
            frac = m["used"] / m["total"] if m["total"] else 0
            role = "ok" if frac < 0.7 else "warn" if frac < 0.9 else "err"
            p.put(y, 0, "%-18s %-6s %s" % (m["mnt"][:18], m["fs"], m["dev"]), A("norm"))
            p.right(y, "%s free of %s" % (fmt_bytes(m["total"] - m["used"]), fmt_bytes(m["total"])), A("dim"))
            p.bar(y + 1, 0, p.w - 7, frac, A(role), A("box"))
            p.put(y + 1, p.w - 6, "%5.1f%%" % (frac * 100), A(role))
        q = self.panel(c, h1, 0, c.h - h1, c.w, "Analyzer  " + (self.scan_path or "press 'a'"))
        if self.scanning:
            q.put(0, 0, "Scanning %s ..." % self.scan_path, A("acc"))
            return
        if not self.lv.items:
            q.put(0, 0, "Find what is eating your SD card. Press 'a' to pick a folder.", A("dim"))
            return
        top = self.lv.items[0][0] or 1

        def row(cc, y, x, w, it, sel):
            size, name, isdir = it
            bw = max(4, w // 3)
            label = ("%s %s" % (GL.folder if isdir else GL.file, name))[: w - bw - 12]
            cc.put(y, x, label.ljust(w - bw - 11), A("sel") if sel else (A("acc") if isdir else A("norm")))
            cc.put(y, x + w - bw - 10, "%8s " % fmt_bytes(size), A("dim"))
            cc.bar(y, x + w - bw - 1, bw, size / top, A("acc2"), A("box"))
        self.lv.draw(q, 0, 0, q.h, q.w, row, attr_sb=A("box"))


# =========================================================================== Packages
RECOMMENDED = [
    ("htop", "Interactive process viewer"), ("btop", "Gorgeous resource monitor"),
    ("mc", "Midnight Commander file manager"), ("ncdu", "Disk usage analyzer"),
    ("tmux", "Terminal multiplexer"), ("vim", "The editor"), ("micro", "Modern friendly editor"),
    ("git", "Version control"), ("w3m", "Terminal web browser"), ("lynx", "Classic text web browser"),
    ("mpg123", "MP3 player (used by Music)"), ("cmus", "Console music player"),
    ("irssi", "IRC client"), ("neomutt", "Email client"), ("ranger", "Vim-like file manager"),
    ("python3-pip", "Python package manager"), ("cmatrix", "Matrix effect"),
    ("speedtest-cli", "Internet speed test"), ("nmap", "Network scanner"), ("tree", "Directory tree"),
    ("bastet", "Falling blocks game"), ("ninvaders", "Space shooter"), ("moon-buggy", "Lunar driving game"),
    ("fbi", "Framebuffer image viewer"), ("figlet", "Big ASCII text"), ("cowsay", "Talking cow"),
]


class Packages(App, FilterMixin):
    name = "Packages"
    icon = ("┌─┬─┐", "└─┴─┘")
    cat = "System"
    desc = "apt: search, install, remove, update and upgrade"
    interval = 1.0
    hints = (("Tab", "View"), ("Enter", "Install/Remove"), ("S", "Search"), ("u", "Refresh lists"), ("U", "Upgrade all"))
    VIEWS = ["Recommended", "Search", "Installed"]

    def __init__(self, os_):
        super().__init__(os_)
        self.view = 0
        self.lv = ListView()
        self.installed = set()
        self.results = []
        self.query = ""
        self._new = False
        self.busy = True
        bg(self.load_installed)

    def load_installed(self):
        rc, out = run(["dpkg-query", "-W", "-f=${Package}\t${Status}\t${Installed-Size}\t${Version}\n"], timeout=20)
        inst = {}
        for line in out.splitlines():
            f = line.split("\t")
            if len(f) >= 4 and "installed" in f[1] and "not-installed" not in f[1]:
                inst[f[0]] = (f[2], f[3])
        self.installed_info = inst
        self.installed = set(inst)
        self.busy = False
        self._new = True

    def refilter(self):
        f = self.filter_text()
        if self.view == 0:
            items = [(n, d) for n, d in RECOMMENDED]
        elif self.view == 1:
            items = self.results
        else:
            items = [(n, "v%s  %sK" % (v[1], v[0])) for n, v in sorted(getattr(self, "installed_info", {}).items())]
        self.lv.set([it for it in items if not f or f in it[0].lower() or f in it[1].lower()], keep=False)

    def tick(self):
        if self._new:
            self._new = False
            self.refilter()
            return True

    def search(self, q):
        self.busy = True
        rc, out = run(["apt-cache", "search", "--names-only", q], timeout=20)
        res = []
        for line in out.splitlines():
            if " - " in line:
                n, d = line.split(" - ", 1)
                res.append((n.strip(), d.strip()))
        self.results = res[:500]
        self.busy = False
        self._new = True

    def key(self, k):
        if self.filter_key(k):
            return True
        if k == 9:
            self.view = (self.view + 1) % 3
            self.refilter()
        elif k == "S":
            q = self.os.prompt("apt search", self.query)
            if q:
                self.query = q
                self.view = 1
                self.results = []
                self.refilter()
                bg(self.search, q)
        elif k == "u":
            self.os.run_external(self.os.sudo(["apt", "update"]))
        elif k == "U":
            self.os.run_external(self.os.sudo(["apt", "full-upgrade"]))
            bg(self.load_installed)
        elif k == "A":
            self.os.run_external(self.os.sudo(["apt", "autoremove"]))
            bg(self.load_installed)
        elif is_enter(k) and self.lv.current:
            from .. import programs
            name = self.lv.current[0]
            if name in self.installed:
                if self.os.confirm("Remove %s?" % name, danger=True):
                    self.os.run_external(self.os.sudo(["apt", "remove", name]))
                    programs.forget_package(name)
                    self.os.rescan_programs(wait=True)
            else:
                self.os.run_external(self.os.sudo(["sh", "-c", "apt install %s || { echo; echo '>> Refreshing the package lists and trying again...'; apt update && apt install %s; }" % (shlex.quote(name), shlex.quote(name))]), title="Installing " + name)
                if programs.note_installed(name):
                    self.os.rescan_programs(wait=True)
                    self.os.toast("%s is on your Home screen (Installed tab)" % name, "ok", 5)
            bg(self.load_installed)
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        x = 1
        for i, v in enumerate(self.VIEWS):
            c.put(0, x, " %s " % v, A("sel") if i == self.view else A("dim"))
            c.hit(0, x, 1, len(v) + 2, ("call", lambda i=i: (setattr(self, "view", i), self.refilter())))
            x += len(v) + 3
        c.right(0, "%d installed " % len(self.installed), A("dim"))
        c.hline(1, 0, c.w, A("box"))
        if self.busy:
            c.put(2, 2, "Working...", A("acc"))
        if self.view == 1 and not self.results and not self.busy:
            c.put(3, 2, "Press S to search the apt archive.", A("dim"))

        def row(cc, y, x, w, it, sel):
            name, d = it
            inst = name in self.installed
            mark = GL.check if inst else " "
            line = " %s %-24s %s" % (mark, name[:24], d)
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
            else:
                cc.put(y, x, line[:w], A("norm"))
                cc.put(y, x + 1, mark, A("ok"))
                cc.put(y, x + 3, name[:24], A("acc") if inst else A("hi"))
        self.lv.draw(c, 2, 0, c.h - 3, c.w, row, attr_sb=A("box"))
        self.draw_filter(c, c.h - 1)


# =========================================================================== Power
class Power(App):
    name = "Power"
    icon = (" | ", "(_)")
    cat = "System"
    desc = "Lock, reboot, shut down or exit to shell"
    interval = 1.0
    hints = (("Enter", "Select"),)
    OPTS = [("Lock", "lock", "Big clock lock screen"), ("Reboot", "reboot", "Restart the Pi"),
            ("Shut down", "poweroff", "Power off safely"), ("Exit", "exit", "Return to the Linux shell")]

    def __init__(self, os_):
        super().__init__(os_)
        self.sel = 0

    def click(self, i):
        if self.sel == i:
            self.os.power(self.OPTS[i][1])
        self.sel = i

    def key(self, k):
        if k in (curses.KEY_LEFT, curses.KEY_UP, "h", "k"):
            self.sel = (self.sel - 1) % len(self.OPTS)
        elif k in (curses.KEY_RIGHT, curses.KEY_DOWN, "l", "j", 9):
            self.sel = (self.sel + 1) % len(self.OPTS)
        elif is_enter(k):
            self.os.power(self.OPTS[self.sel][1])
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        bw, bh = 18, 7
        n = len(self.OPTS)
        total = n * bw + (n - 1) * 2
        if total > c.w:
            bw = max(10, (c.w - (n - 1) * 2) // n)
            total = n * bw + (n - 1) * 2
        x0 = (c.w - total) // 2
        y0 = max(0, (c.h - bh) // 2 - 2)
        c.center(y0 - 2, "Uptime " + fmt_dur(self.sys.uptime), A("dim"))
        icons = {"lock": ["┌─┐", "│▄│"], "reboot": ["╭─>", "╰─╯"] if GL.mode == "fancy" else ["/-\\", "\\_/"],
                 "poweroff": [" | ", "(_)"], "exit": ["[->", "[  "]}
        for i, (label, act, desc) in enumerate(self.OPTS):
            x = x0 + i * (bw + 2)
            sel = i == self.sel
            role = "err" if act == "poweroff" and sel else ("acc" if sel else "box")
            c.box(y0, x, bh, bw, A(role))
            c.hit(y0, x, bh, bw, ("call", lambda i=i: self.click(i)))
            for j, line in enumerate(icons[act]):
                c.put(y0 + 2 + j, x + (bw - len(line)) // 2, line, A("acc2") if sel else A("acc"))
            c.put(y0 + bh - 2, x + 1, label.center(bw - 2), A("sel") if sel else A("norm"))
        c.center(y0 + bh + 1, self.OPTS[self.sel][2], A("dim"))
