"""Network apps: Network, Wi-Fi, Net Tools, Weather, Speed Test."""
import curses
import json
import os
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request

from ..core import GL, KEY_ESC, App, ListView, fmt_bytes, is_enter
from ..sysinfo import have, read, run
from .system import bg

UA = {"User-Agent": "curl/8.0 PhotonOS"}


def nm_split(line):
    """Split one line of `nmcli -t` output: ':' separates fields, '\\' escapes ':' and '\\'."""
    parts, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def nm_denied(out):
    o = out.lower()
    return "not authorized" in o or "insufficient privileges" in o or "permission" in o


def nm_run(args, timeout):
    """Run an nmcli command, retrying with sudo -n if polkit refuses it."""
    rc, out = run(args, timeout=timeout)
    if rc != 0 and nm_denied(out):
        rc, out = run(["sudo", "-n"] + args, timeout=timeout)
    return rc, out


def http_get(url, timeout=10):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# =========================================================================== Network
class Network(App):
    name = "Network"
    icon = ("((o))", " /|\\ ")
    cat = "Network"
    desc = "Interfaces, addresses, routes, DNS and traffic"
    interval = 1.0
    hints = (("p", "Public IP"), ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        self.public = None
        self.ifaces = []
        self._t = 0

    def refresh(self):
        ifs = []
        addrs = {}
        rc, out = run(["ip", "-o", "addr", "show"], timeout=3)
        for line in out.splitlines():
            f = line.split()
            if len(f) >= 4:
                addrs.setdefault(f[1], []).append("%s %s" % (f[2].replace("inet6", "v6").replace("inet", "v4"), f[3]))
        try:
            names = sorted(os.listdir("/sys/class/net"))
        except OSError:
            names = []
        for n in names:
            base = "/sys/class/net/%s/" % n
            ifs.append(dict(
                name=n, state=read(base + "operstate").strip(), mac=read(base + "address").strip(),
                speed=read(base + "speed").strip(), rx=int(read(base + "statistics/rx_bytes", "0") or 0),
                tx=int(read(base + "statistics/tx_bytes", "0") or 0), addrs=addrs.get(n, []),
                wireless=os.path.isdir(base + "wireless")))
        self.ifaces = ifs
        gw = "-"
        for line in read("/proc/net/route").splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                g = bytes.fromhex(f[2])[::-1]
                gw = "%s via %s" % (socket.inet_ntoa(g), f[0])
                break
        self.gateway = gw
        self.dns = [l.split()[1] for l in read("/etc/resolv.conf").splitlines() if l.startswith("nameserver")]

    def tick(self):
        if time.time() - self._t > 3:
            self._t = time.time()
            self.refresh()
            return True

    def fetch_public(self):
        self.public = "..."
        try:
            self.public = http_get("https://api.ipify.org", 6).decode().strip()
        except Exception as e:
            self.public = "error: %s" % type(e).__name__

    def key(self, k):
        if k == "p":
            bg(self.fetch_public)
            return True
        if k == "r":
            self._t = 0
            return True
        return False

    def draw(self, c):
        A, s = self.A, self.sys
        p = self.panel(c, 0, 0, 6, c.w, "Overview", True)
        self.kv(p, 0, 0, "Hostname", s.hostname)
        self.kv(p, 1, 0, "Local IP", s.ip, vattr=A("acc"))
        self.kv(p, 2, 0, "Gateway", getattr(self, "gateway", "-"))
        self.kv(p, 3, 0, "DNS", ", ".join(getattr(self, "dns", [])) or "-")
        half = p.w // 2
        self.kv(p, 0, half, "Public IP", self.public or "press p", vattr=A("acc2"))
        self.kv(p, 1, half, "Download", "%s/s" % fmt_bytes(s.rx_rate), vattr=A("ok"))
        self.kv(p, 2, half, "Upload", "%s/s" % fmt_bytes(s.tx_rate), vattr=A("acc2"))
        self.kv(p, 3, half, "Total", "%s %s / %s %s" % (GL.down, fmt_bytes(s.rx_total), GL.up, fmt_bytes(s.tx_total)))
        y = 6
        gh = 6 if c.h > 24 else 0
        for it in self.ifaces:
            h = 3 + len(it["addrs"][:3])
            if y + h > c.h - gh:
                break
            up = it["state"] == "up"
            kind = "wifi" if it["wireless"] else ("loopback" if it["name"] == "lo" else "ethernet")
            title = "%s  %s %s" % (it["name"], GL.bullet, it["state"])
            q = self.panel(c, y, 0, h, c.w, title)
            c.put(y, 5 + len(it["name"]), GL.bullet, A("ok") if up else A("err"))
            q.put(0, 0, "%-9s mac %s" % (kind, it["mac"]), A("dim"))
            spd = it["speed"] if it["speed"] and not it["speed"].startswith("-") else ""
            q.right(0, ("%s Mb/s  " % spd if spd else "") + "rx %s  tx %s" % (fmt_bytes(it["rx"]), fmt_bytes(it["tx"])), A("dim"))
            for i, a in enumerate(it["addrs"][:3]):
                q.put(1 + i, 0, a, A("acc") if a.startswith("v4") else A("norm"))
            y += h
        if gh and c.h - y >= 4:
            q = self.panel(c, c.h - gh, 0, gh, c.w, "Traffic")
            mx = max(max(s.rx_hist), max(s.tx_hist), 1024)
            q.graph(0, 0, q.h, q.w // 2 - 1, s.rx_hist, A("ok"), maxv=mx)
            q.graph(0, q.w // 2 + 1, q.h, q.w - q.w // 2 - 1, s.tx_hist, A("acc2"), maxv=mx)


# =========================================================================== Wi-Fi
class WiFi(App):
    name = "Wi-Fi"
    icon = (" .-. ", "( ) )")
    cat = "Network"
    desc = "Scan, connect, disconnect and hotspot via nmcli"
    interval = 1.0
    hints = (("Enter", "Connect"), ("r", "Rescan"), ("d", "Disconnect"), ("h", "Hotspot"), ("o", "Radio on/off"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.busy = False
        self.msg = ""
        self._new = False
        self.nm = have("nmcli")
        if self.nm:
            bg(self.scan, False)

    def scan(self, rescan=True):
        self.busy = True
        rc, out = run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,CHAN,BARS", "dev", "wifi", "list",
                       "--rescan", "yes" if rescan else "auto"], timeout=20)
        nets, seen = [], set()
        for line in out.splitlines():
            parts = nm_split(line)
            if len(parts) < 5 or not parts[1] or parts[1] in seen:
                continue
            seen.add(parts[1])
            try:
                sig = int(parts[2])
            except ValueError:
                sig = 0
            nets.append(dict(active=parts[0] == "*", ssid=parts[1], signal=sig, sec=parts[3] or "open", chan=parts[4]))
        nets.sort(key=lambda n: (not n["active"], -n["signal"]))
        self.lv.set(nets)
        self.msg = "" if rc == 0 else out.strip()[:100]
        self.busy = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def connect(self, net):
        args = ["nmcli", "dev", "wifi", "connect", net["ssid"]]
        if net["sec"] not in ("open", "--", ""):
            pw = self.os.prompt("Password for %s" % net["ssid"], password=True,
                                hint="Leave empty to use a saved profile")
            if pw is None:
                return
            if pw:
                args += ["password", pw]
        self.busy = True
        self.msg = "Connecting to %s..." % net["ssid"]

        def go():
            rc, out = nm_run(args, 45)
            self.toast(("Connected to %s" % net["ssid"]) if rc == 0 else out.strip()[:70], "ok" if rc == 0 else "err")
            self.scan(False)
        bg(go)

    def disconnect(self):
        rc, out = run(["nmcli", "-t", "-f", "DEVICE,TYPE", "dev"], timeout=5)
        errs = []
        for line in out.splitlines():
            f = nm_split(line)
            if len(f) >= 2 and f[1] == "wifi":
                rc, o = nm_run(["nmcli", "dev", "disconnect", f[0]], 10)
                if rc != 0:
                    errs.append(o.strip())
        self.toast(errs[0][:70] if errs else "Wi-Fi disconnected", "err" if errs else "warn")
        self.scan(False)

    def toggle_radio(self):
        rc, out = run(["nmcli", "radio", "wifi"], timeout=5)
        new = "off" if out.strip() == "enabled" else "on"
        rc, out = nm_run(["nmcli", "radio", "wifi", new], 10)
        self.toast(("Wi-Fi radio " + new) if rc == 0 else out.strip()[:70], "ok" if rc == 0 else "err")

    def key(self, k):
        if not self.nm:
            return False
        n = self.lv.current
        if k == "r":
            bg(self.scan, True)
        elif is_enter(k) and n:
            self.connect(n)
        elif k == "d":
            bg(self.disconnect)
        elif k == "o":
            bg(self.toggle_radio)
        elif k == "h":
            ssid = self.os.prompt("Hotspot name", "PhotonOS-" + self.sys.hostname)
            if ssid:
                pw = self.os.prompt("Hotspot password (8+ chars)", password=True)
                if pw and len(pw) >= 8:
                    def go():
                        rc, out = nm_run(["nmcli", "dev", "wifi", "hotspot", "ssid", ssid, "password", pw], 30)
                        self.toast("Hotspot up" if rc == 0 else out.strip()[:70], "ok" if rc == 0 else "err")
                    self.toast("Starting hotspot...")
                    bg(go)
                elif pw is not None:
                    self.toast("Password too short", "err")
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        if not self.nm:
            c.put(1, 2, "nmcli not found.", A("err"))
            c.put(3, 2, "Raspberry Pi OS Bookworm and newer use NetworkManager.", A("norm"))
            c.put(4, 2, "On older releases run:  sudo raspi-config  ->  System Options -> Wireless LAN", A("dim"))
            return
        c.put(0, 0, (" %-32s %-8s %-6s %s" % ("SSID", "SIGNAL", "CHAN", "SECURITY")).ljust(c.w), A("bar"))
        if self.busy:
            c.right(0, " scanning... ", A("barhi"))
        if self.msg:
            c.put(c.h - 1, 1, self.msg[: c.w - 2], A("warn"))

        def row(cc, y, x, w, n, sel):
            bars = int(n["signal"] / 25 + 0.5)
            meter = "".join(GL.spark[min(len(GL.spark) - 1, 2 + i * 2)] if i < bars else GL.dot for i in range(4))
            line = " %s %-30s %s %3d%% %-6s %s" % (GL.bullet if n["active"] else " ", n["ssid"][:30], meter,
                                                  n["signal"], n["chan"], n["sec"])
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
            else:
                cc.put(y, x, line[:w], A("acc") if n["active"] else A("norm"))
                role = "ok" if n["signal"] > 60 else "warn" if n["signal"] > 35 else "err"
                cc.put(y, x + 34, meter, A(role))
        if not self.lv.items and not self.busy:
            c.put(2, 2, "No networks found. Press r to rescan.", A("dim"))
        self.lv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))


# =========================================================================== Net Tools
COMMON_PORTS = [21, 22, 23, 25, 53, 80, 110, 139, 143, 443, 445, 554, 631, 1883, 3000, 3306,
                5000, 5432, 5900, 6379, 8000, 8080, 8443, 8888, 9000, 32400]


class NetTools(App):
    name = "Net Tools"
    icon = ("<-->", "ping")
    cat = "Network"
    desc = "Ping, DNS lookup, port scan, LAN neighbours"
    interval = 0.25
    hints = (("1", "Ping"), ("2", "DNS"), ("3", "Ports"), ("4", "LAN"), ("5", "Trace"), ("x", "Stop"))

    def __init__(self, os_):
        super().__init__(os_)
        self.out = ListView([])
        self.proc = None
        self.title_ = "Pick a tool"
        self.lat = []
        self.lock = threading.Lock()

    def emit(self, line):
        with self.lock:
            self.out.items.append(line)
            self.out.sel = len(self.out.items) - 1

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None

    def reset(self):
        """Stop any running ping/trace and clear the output for a new tool."""
        self.stop()
        with self.lock:
            self.out.set([], keep=False)
        self.lat = []

    def stream(self, cmd):
        self.reset()
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         universal_newlines=True, bufsize=1)
        except FileNotFoundError:
            self.emit("%s is not installed" % cmd[0])
            return
        proc = self.proc
        lat = self.lat

        def reader():
            for line in proc.stdout:
                if self.proc is not proc:
                    break  # stopped / replaced by another tool
                line = line.rstrip()
                self.emit(line)
                if "time=" in line:
                    try:
                        lat.append(float(line.split("time=")[1].split()[0]))
                    except (ValueError, IndexError):
                        pass
            if self.proc is proc:
                self.emit("-- done --")
        bg(reader)

    def dns(self, host):
        t = time.time()
        try:
            res = socket.getaddrinfo(host, None)
            seen = []
            for r in res:
                a = r[4][0]
                if a not in seen:
                    seen.append(a)
                    self.emit("%s  %s" % ("AAAA" if ":" in a else "A   ", a))
            self.emit("resolved in %.0f ms" % ((time.time() - t) * 1000))
            try:
                self.emit("reverse: %s" % socket.gethostbyaddr(seen[0])[0])
            except Exception:
                pass
        except Exception as e:
            self.emit("lookup failed: %s" % e)

    def ports(self, host):
        try:
            fam, _, _, _, sa = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)[0]
        except Exception as e:
            self.emit("lookup failed: %s" % e)
            return
        self.emit("scanning %d common ports on %s (%s) ..." % (len(COMMON_PORTS), host, sa[0]))
        found = []

        try:
            socket.socket(fam, socket.SOCK_STREAM).close()
        except OSError as e:
            self.emit("cannot scan %s: %s" % (sa[0], e))
            return

        def probe(p):
            s = socket.socket(fam, socket.SOCK_STREAM)
            s.settimeout(0.6)
            try:
                if s.connect_ex((sa[0], p) + tuple(sa[2:])) == 0:
                    try:
                        name = socket.getservbyport(p)
                    except OSError:
                        name = "?"
                    found.append(p)
                    self.emit("  %s %5d/tcp open   %s" % (GL.check, p, name))
            except Exception:
                pass
            finally:
                s.close()
        threads = [threading.Thread(target=probe, args=(p,), daemon=True) for p in COMMON_PORTS]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.emit("done: %d open" % len(found))

    def lan(self):
        lines = read("/proc/net/arp").splitlines()[1:]
        self.emit("%-16s %-18s %s" % ("IP", "MAC", "DEVICE"))
        for l in lines:
            f = l.split()
            if len(f) >= 6 and f[3] != "00:00:00:00:00:00":
                try:
                    name = socket.gethostbyaddr(f[0])[0]
                except Exception:
                    name = ""
                self.emit("%-16s %-18s %s %s" % (f[0], f[3], f[5], name))
        self.emit("(neighbours your Pi has talked to recently)")

    def key(self, k):
        if k == "1":
            h = self.os.prompt("Ping host", "1.1.1.1")
            if h:
                self.title_ = "ping " + h
                self.stream(["ping", "-c", "20", h])
        elif k == "2":
            h = self.os.prompt("DNS lookup", "raspberrypi.com")
            if h:
                self.title_ = "dns " + h
                self.reset()
                bg(self.dns, h)
        elif k == "3":
            h = self.os.prompt("Port scan host", "127.0.0.1")
            if h:
                self.title_ = "ports " + h
                self.reset()
                bg(self.ports, h)
        elif k == "4":
            self.title_ = "LAN neighbours"
            self.reset()
            bg(self.lan)
        elif k == "5":
            h = self.os.prompt("Traceroute host", "1.1.1.1")
            if h:
                self.title_ = "trace " + h
                self.stream(["traceroute", "-n", h] if have("traceroute") else ["tracepath", "-n", h])
        elif k == "x":
            self.stop()
        else:
            return self.out.key(k)
        return True

    def on_close(self):
        self.stop()

    def draw(self, c):
        A = self.A
        tools = ["1 Ping", "2 DNS", "3 Ports", "4 LAN", "5 Trace"]
        x = 1
        for t in tools:
            c.put(0, x, " %s " % t, A("bar"))
            c.hit(0, x, 1, len(t) + 2, ("key", t[0]))
            c.put(0, x + 1, t[0], A("barhi"))
            x += len(t) + 3
        gh = 5 if self.lat else 0
        p = self.panel(c, 1, 0, c.h - 1 - gh, c.w, self.title_, True)
        with self.lock:
            self.out.draw(p, 0, 0, p.h, p.w, lambda cc, y, xx, w, l, s: cc.put(
                y, xx, l[:w], A("ok") if GL.check in l or "bytes from" in l else A("norm")), attr_sb=A("box"))
        if gh:
            q = self.panel(c, c.h - gh, 0, gh, c.w, "latency  min %.1f  avg %.1f  max %.1f ms" % (
                min(self.lat), sum(self.lat) / len(self.lat), max(self.lat)))
            q.graph(0, 0, q.h, q.w, self.lat, A("acc2"))


# =========================================================================== Weather
WEATHER_ART = {
    "sun": ["   \\ | /  ", "  - ( ) - ", "   / | \\  "],
    "cloud": ["   .--.   ", " (      ).", "(___.__)_)"],
    "part": [" \\ /      ", "-( ).--.  ", " (___.__) "],
    "rain": ["  .--.    ", " (    ).  ", "  ' ' ' ' "],
    "snow": ["  .--.    ", " (    ).  ", "  * * * * "],
    "storm": ["  .--.    ", " (    ).  ", "  /_ /_   "],
    "fog": [" _ - _ -  ", "  _ - _ - ", " _ - _ -  "],
}


def wkind(desc):
    d = desc.lower()
    if "thunder" in d:
        return "storm"
    if "snow" in d or "sleet" in d or "blizzard" in d or "ice" in d:
        return "snow"
    if "rain" in d or "drizzle" in d or "shower" in d:
        return "rain"
    if "fog" in d or "mist" in d or "haze" in d:
        return "fog"
    if "partly" in d:
        return "part"
    if "cloud" in d or "overcast" in d:
        return "cloud"
    return "sun"


class Weather(App):
    name = "Weather"
    icon = (" \\|/ ", "-( )-")
    cat = "Network"
    desc = "Current conditions and 3-day forecast (wttr.in)"
    interval = 1.0
    hints = (("c", "Change city"), ("r", "Refresh"), ("u", "C/F"))

    def __init__(self, os_):
        super().__init__(os_)
        self.data = None
        self.err = None
        self.loading = False
        self._new = False
        bg(self.fetch)

    def fetch(self):
        self.loading = True
        city = self.cfg["weather_city"] or ""
        try:
            raw = http_get("https://wttr.in/%s?format=j1" % urllib.parse.quote(city), 15)
            self.data = json.loads(raw.decode())
            self.err = None
        except Exception as e:
            self.err = "Could not fetch weather (%s). Check your connection." % type(e).__name__
        self.loading = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def key(self, k):
        if k == "c":
            v = self.os.prompt("City (empty = auto by IP)", self.cfg["weather_city"])
            if v is not None:
                self.cfg["weather_city"] = v
                bg(self.fetch)
        elif k == "r":
            bg(self.fetch)
        elif k == "u":
            self.cfg["temp_unit"] = "F" if self.cfg["temp_unit"] == "C" else "C"
        else:
            return False
        return True

    def t(self, obj, key="temp"):
        f = self.cfg["temp_unit"] == "F"
        return "%s%s%s" % (obj.get(key + ("F" if f else "C"), "?"), GL.deg, "F" if f else "C")

    def draw(self, c):
        A = self.A
        if self.loading and not self.data:
            c.center(c.h // 2, "Fetching weather...", A("acc"))
            return
        if self.err and not self.data:
            c.center(c.h // 2, self.err, A("err"))
            return
        d = self.data
        try:
            cur = d["current_condition"][0]
            area = d.get("nearest_area", [{}])[0]
            place = "%s, %s" % (area.get("areaName", [{}])[0].get("value", "?"), area.get("country", [{}])[0].get("value", ""))
            desc = cur["weatherDesc"][0]["value"]
        except (KeyError, IndexError, TypeError):
            c.put(1, 2, "Unexpected weather data.", A("err"))
            return
        # a failed refresh keeps the old data on screen, so say so instead of hiding the error
        note = "  (updating)" if self.loading else ("  (update failed - old data; r to retry)" if self.err else "")
        p = self.panel(c, 0, 0, 9, c.w, place + note, True)
        art = WEATHER_ART[wkind(desc)]
        for i, l in enumerate(art):
            p.put(1 + i, 1, l, A("warn") if wkind(desc) == "sun" else A("acc"))
        x = 16
        temp = "%s%s" % (cur.get("temp_" + self.cfg["temp_unit"], "?"), self.cfg["temp_unit"])
        p.put(0, x, desc, A("hi"))
        from ..core import draw_big
        nums = cur.get("temp_" + self.cfg["temp_unit"], "?")
        if all(ch in "0123456789-" for ch in nums):
            draw_big(p, 1, x, nums, A("acc2"), 1)
            p.put(1, x + len(nums) * 4, GL.deg + self.cfg["temp_unit"], A("acc2"))
        else:
            p.put(2, x, temp, A("acc2"))
        x2 = x + 22
        f = self.cfg["temp_unit"] == "F"
        rows = [("Feels like", "%s%s" % (cur.get("FeelsLike" + ("F" if f else "C")), GL.deg)),
                ("Humidity", cur.get("humidity", "?") + "%"),
                ("Wind", "%s km/h %s" % (cur.get("windspeedKmph"), cur.get("winddir16Point", ""))),
                ("Pressure", cur.get("pressure", "?") + " hPa"), ("UV", cur.get("uvIndex", "?")),
                ("Visibility", cur.get("visibility", "?") + " km")]
        for i, (k, v) in enumerate(rows):
            if x2 + 24 < p.w:
                self.kv(p, i, x2, k, v, 12)
        days = d.get("weather", [])[:3]
        if not days:
            return
        dw = c.w // len(days)
        for i, day in enumerate(days):
            q = self.panel(c, 9, i * dw, min(9, c.h - 9), dw if i < len(days) - 1 else c.w - i * dw, day.get("date", ""))
            hourly = day.get("hourly", [])
            ddesc = hourly[len(hourly) // 2]["weatherDesc"][0]["value"] if hourly else ""
            for j, l in enumerate(WEATHER_ART[wkind(ddesc)]):
                q.put(j, 0, l, A("acc"))
            q.put(0, 12, "%s %s" % (GL.up, self.t(day, "maxtemp")), A("warn"))
            q.put(1, 12, "%s %s" % (GL.down, self.t(day, "mintemp")), A("acc"))
            q.put(2, 12, ("sun %s" % day.get("astronomy", [{}])[0].get("sunrise", "")), A("dim"))
            q.put(4, 0, ddesc[: q.w], A("norm"))
            if hourly and q.h > 6:
                temps = [float(h.get("temp" + self.cfg["temp_unit"], 0)) for h in hourly]
                lo = min(temps)
                q.spark(6, 0, q.w, [t - lo + 1 for t in temps] * 1, A("acc2"))
        if c.h > 20 and days:
            q = self.panel(c, 18, 0, c.h - 18, c.w, "Today hour by hour")
            hourly = days[0].get("hourly", [])
            cw = max(8, q.w // max(1, len(hourly)))
            for j, h in enumerate(hourly):
                xx = j * cw
                if xx + cw > q.w:
                    break
                tm = "%02d:00" % (int(h.get("time", "0")) // 100)
                q.put(0, xx, tm, A("dim"))
                q.put(1, xx, self.t(h), A("acc2"))
                q.put(2, xx, "%s%%" % h.get("chanceofrain", "0"), A("acc"))


# =========================================================================== Speed test
class SpeedTest(App):
    name = "Speed Test"
    icon = (" .-. ", "( > )")
    cat = "Network"
    desc = "Measure ping, download and upload speed"
    interval = 0.15
    hints = (("Enter", "Start test"),)

    def __init__(self, os_):
        super().__init__(os_)
        self.state = "idle"
        self.ping = None
        self.down = None
        self.up = None
        self.live = 0.0
        self.hist = []
        self.err = None

    def run_test(self):
        self.err = None
        self.ping = self.down = self.up = None
        self.hist = []
        try:
            self.state = "ping"
            times = []
            addr = socket.getaddrinfo("speed.cloudflare.com", 443, type=socket.SOCK_STREAM)[0][4]
            for _ in range(5):  # TCP connect time = one round trip (no DNS/TLS in the measurement)
                t = time.time()
                socket.create_connection(addr[:2], 5).close()
                times.append((time.time() - t) * 1000)
            self.ping = min(times)
            self.state = "download"
            req = urllib.request.Request("https://speed.cloudflare.com/__down?bytes=25000000", headers=UA)
            t0 = time.time()
            got = 0
            with urllib.request.urlopen(req, timeout=20) as r:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    got += len(chunk)
                    el = time.time() - t0
                    self.live = got * 8 / el / 1e6 if el > 0 else 0
                    self.hist.append(self.live)
                    if el > 12:
                        break
            self.down = got * 8 / (time.time() - t0) / 1e6
            self.state = "upload"
            payload = os.urandom(4 * 1024 * 1024)
            t0 = time.time()
            req = urllib.request.Request("https://speed.cloudflare.com/__up", data=payload, headers=UA, method="POST")
            urllib.request.urlopen(req, timeout=30).read()
            self.up = len(payload) * 8 / (time.time() - t0) / 1e6
            self.state = "done"
        except Exception as e:
            self.err = "%s: %s" % (type(e).__name__, str(e)[:60])
            self.state = "idle"

    def key(self, k):
        if is_enter(k) and self.state in ("idle", "done"):
            bg(self.run_test)
            return True
        return False

    def draw(self, c):
        A = self.A
        from ..core import draw_big
        cy = max(1, c.h // 2 - 7)
        val = self.live if self.state == "download" else (self.down or 0)
        txt = "%.1f" % val
        bw = len(txt) * 8
        draw_big(c, cy, (c.w - bw) // 2, txt, A("acc"), 2)
        c.center(cy + 6, "Mbps", A("acc2"))
        gw = min(60, c.w - 4)
        frac = min(1.0, val / 100.0)
        c.bar(cy + 8, (c.w - gw) // 2, gw, frac, A("acc"), A("box"))
        c.put(cy + 9, (c.w - gw) // 2, "0", A("dim"))
        c.put(cy + 9, (c.w + gw) // 2 - 3, "100", A("dim"))
        stats = "PING %s    DOWN %s    UP %s" % (
            "%.0f ms" % self.ping if self.ping else "--", "%.1f" % self.down if self.down else "--",
            "%.1f" % self.up if self.up else "--")
        c.center(cy + 11, stats, A("hi"))
        msg = {"idle": "Press Enter to start", "ping": "Measuring latency...", "download": "Downloading...",
               "upload": "Uploading...", "done": "Done! Enter to run again"}[self.state]
        c.center(cy + 13, msg, A("warn") if self.state not in ("idle", "done") else A("dim"))
        if self.err:
            c.center(cy + 14, self.err, A("err"))
        if self.hist and c.h > cy + 20:
            c.graph(cy + 16, 2, c.h - cy - 17, c.w - 4, self.hist[-(c.w - 4):], A("acc2"))
