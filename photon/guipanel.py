"""The stats panel shown on the left while a GUI app is open (runs in a small foot terminal under sway)."""
import curses
import os
import subprocess
import sys
import threading
import time

from .core import GL, Canvas, Config, Theme, fmt_bytes
from .sysinfo import SysInfo


class Panel:
    def __init__(self, scr, app_name):
        self.scr = scr
        self.app = app_name
        self.cfg = Config()
        self.theme = Theme()
        self.theme.apply(self.cfg["theme"])
        GL.apply(self.cfg["glyphs"])
        try:
            scr.bkgd(" ", self.theme("norm"))
        except curses.error:
            pass
        self.sys = SysInfo()
        self.gpu = {}
        self.top = []
        self.buttons = []          # (y, x0, x1, action)
        self.started = time.time()
        threading.Thread(target=self.slow_loop, daemon=True).start()

    # slow readings (subprocesses) every few seconds, off the drawing path
    def slow_loop(self):
        procs_warm = False
        while True:
            g = {}
            clk = self.sys.vcgencmd("measure_clock", "v3d")
            if clk and "=" in clk:
                try:
                    g["clock"] = int(clk.split("=")[1]) // 1000000
                except ValueError:
                    pass
            mem = self.sys.vcgencmd("get_mem", "gpu")
            if mem and "=" in mem:
                g["mem"] = mem.split("=")[1]
            thr = self.sys.throttled()
            if thr is not None:
                g["throttled"] = thr
            self.gpu = g
            try:
                procs = self.sys.processes()
                if procs_warm:
                    self.top = sorted(procs, key=lambda p: -p["cpu"])[:4]
                procs_warm = True
            except Exception:
                pass
            time.sleep(3)

    def A(self, role):
        return self.theme(role)

    def close_app(self):
        try:
            from .core import data_path
            with open(data_path("gui-app.status"), "w") as f:
                f.write("quit")                  # closed on purpose, not a crash
        except OSError:
            pass
        subprocess.call(["swaymsg", "exit"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def section(self, c, y, title):
        A = self.A
        c.put(y, 0, (GL.h * 1) + " " + title + " " + GL.h * c.w, A("box"))
        c.put(y, 2, title, A("acc2"))
        return y + 1

    def draw(self):
        from .apps.memory import swaps, zram_stats
        A, s = self.A, self.sys
        H, W = self.scr.getmaxyx()
        self.scr.erase()
        c = Canvas(self.scr, 0, 0, H, W)
        self.buttons = []
        w = W - 2
        p = c.sub(0, 1, H, w)
        # header
        p.put(0, 0, GL.diamond + " PHOTON", A("acc"))
        p.right(0, time.strftime("%H:%M" if self.cfg["clock24"] else "%I:%M %p").lstrip("0"), A("hi"))
        p.put(1, 0, self.app[:w], A("hi"))
        up = int(time.time() - self.started)
        p.put(2, 0, "open %dm %02ds" % (up // 60, up % 60), A("dim"))
        y = 4
        need_bottom = 3
        # CPU
        y = self.section(p, y, "CPU")
        p.put(y, 0, "%3d%%" % s.cpu, A("hi"))
        if s.freq:
            p.right(y, "%.1f GHz" % (s.freq / 1000.0) if s.freq >= 1000 else "%d MHz" % s.freq, A("dim"))
        y += 1
        p.bar(y, 0, w, s.cpu / 100.0, A("acc"), A("dim"))
        y += 1
        gh = 4 if H > 40 else 2
        if y + gh < H - need_bottom:
            p.graph(y, 0, gh, w, list(s.cpu_hist)[-w:], A("acc"), 100)
            y += gh
        if s.cores and y < H - need_bottom:
            per = max(1, (w - 2) // max(1, len(s.cores)))
            for i, v in enumerate(s.cores[: w // 3]):
                p.bar(y, i * per, max(1, per - 1), v / 100.0, A("acc2"), A("dim"))
            y += 1
        if s.temp is not None and y < H - need_bottom:
            unit_f = self.cfg["temp_unit"] == "F"
            t = s.temp * 9 / 5 + 32 if unit_f else s.temp
            role = "err" if s.temp >= 80 else "warn" if s.temp >= 70 else "ok"
            p.put(y, 0, "temp", A("dim"))
            p.right(y, "%.0f%s%s" % (t, GL.deg, "F" if unit_f else "C"), A(role))
            y += 1
        # memory
        if y + 3 < H - need_bottom:
            y += 1
            y = self.section(p, y, "MEMORY")
            for label, used, total, role, dev in [("RAM", s.mem_used, s.mem_total, "acc", None)] + [
                    ("zram" if "zram" in sw["name"] else "swap", sw["used"], sw["size"],
                     "ok" if "zram" in sw["name"] else "warn", sw["name"]) for sw in swaps()]:
                if y + 1 >= H - need_bottom:
                    break
                p.put(y, 0, label, A("hi"))
                extra = ""
                if label == "zram":
                    orig, comp, _alg = zram_stats(dev)
                    extra = " %.1fx" % (orig / comp) if comp else ""
                p.right(y, "%s/%s%s" % (fmt_bytes(used), fmt_bytes(total), extra), A("dim"))
                p.bar(y + 1, 0, w, used / total if total else 0, A(role), A("dim"))
                y += 2
            if not s.swap_total and y < H - need_bottom:
                p.put(y, 0, "no swap (see RAM & Swap)", A("dim"))
                y += 1
        # GPU / power
        g = self.gpu
        if y + 2 < H - need_bottom:
            y += 1
            y = self.section(p, y, "GPU")
            if g.get("clock"):
                p.put(y, 0, "clock", A("dim"))
                p.right(y, "%d MHz" % g["clock"], A("hi"))
                y += 1
            if g.get("mem") and y < H - need_bottom:
                p.put(y, 0, "memory", A("dim"))
                p.right(y, g["mem"], A("hi"))
                y += 1
            if "throttled" in g and y < H - need_bottom:
                t = g["throttled"]
                if t & 0x1:
                    msg, role = "UNDER-VOLTAGE now!", "err"
                elif t & 0x4:
                    msg, role = "throttled now (hot?)", "warn"
                elif t & 0x50000:
                    msg, role = "power dipped earlier", "warn"
                else:
                    msg, role = GL.check + " power ok", "ok"
                p.put(y, 0, msg[:w], A(role))
                y += 1
            if not g and y < H - need_bottom:
                p.put(y, 0, "no readings (vcgencmd)", A("dim"))
                y += 1
        # network + disk
        if y + 3 < H - need_bottom:
            y += 1
            y = self.section(p, y, "NETWORK")
            p.put(y, 0, GL.down, A("ok"))
            p.put(y, 2, fmt_bytes(s.rx_rate) + "/s", A("norm"))
            half = w // 2 + 1
            p.put(y, half, GL.up, A("acc2"))
            p.put(y, half + 2, (fmt_bytes(s.tx_rate) + "/s")[: w - half - 2], A("norm"))
            y += 1
            if y < H - need_bottom:
                p.spark(y, 0, w, list(s.rx_hist)[-w:], A("ok"))
                y += 1
        if y + 2 < H - need_bottom:
            try:
                total, used = s.disk("/")
                p.put(y, 0, "SD", A("hi"))
                p.right(y, "%s/%s" % (fmt_bytes(used), fmt_bytes(total)), A("dim"))
                p.bar(y + 1, 0, w, used / total if total else 0, A("warn"), A("dim"))
                y += 2
            except Exception:
                pass
        # key help for apps without buttons (Web = surf)
        if self.app == "Web" and y + 4 < H - need_bottom:
            from .apps.web import KEYS
            y += 1
            y = self.section(p, y, "KEYS")
            for k, what in KEYS:
                if y >= H - need_bottom:
                    break
                p.put(y, 0, k, A("acc"))
                p.right(y, what[: max(0, w - len(k) - 1)], A("dim"))
                y += 1
        # busiest programs
        if self.top and y + 3 < H - need_bottom:
            y += 1
            y = self.section(p, y, "BUSIEST")
            for pr in self.top:
                if y >= H - need_bottom:
                    break
                p.put(y, 0, pr["name"][: w - 6], A("norm"))
                p.right(y, "%3.0f%%" % pr["cpu"], A("acc2"))
                y += 1
        # close button
        label = " Close app "
        by = H - 2
        bx = max(0, (W - len(label)) // 2)
        c.put(by, bx, label, A("sel"))
        self.buttons.append((by, bx, bx + len(label), self.close_app))
        c.put(H - 1, 1, "Ctrl+Alt+Q: back"[: W - 2], A("dim"))
        self.scr.noutrefresh()
        curses.doupdate()

    def run(self):
        curses.curs_set(0)
        curses.mousemask(curses.BUTTON1_PRESSED | curses.BUTTON1_CLICKED)
        self.scr.timeout(1000)
        while True:
            self.sys.update()
            try:
                self.draw()
            except curses.error:
                pass
            k = self.scr.getch()
            if k == curses.KEY_MOUSE:
                try:
                    _id, x, y, _z, _b = curses.getmouse()
                except curses.error:
                    continue
                for by, x0, x1, fn in self.buttons:
                    if y == by and x0 <= x < x1:
                        fn()
            elif k in (ord("q"), 17):
                self.close_app()


def main(app_name="App"):
    os.environ.setdefault("ESCDELAY", "25")
    try:
        curses.wrapper(lambda scr: Panel(scr, app_name).run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "App")
