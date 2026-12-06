"""Cheap system telemetry read straight from /proc and /sys (no subprocess per frame)."""
import os
import pwd
import shutil
import socket
import subprocess
import time
from collections import deque


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except Exception:
        return default


def run(cmd, timeout=5, shell=False):
    """Run a command, return (rc, output). Never raises."""
    try:
        p = subprocess.run(cmd, shell=shell, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout, universal_newlines=True)
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, "command not found: %s" % (cmd if isinstance(cmd, str) else cmd[0])
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except Exception as e:  # pragma: no cover
        return 1, str(e)


def have(cmd):
    return shutil.which(cmd) is not None


class SysInfo:
    def __init__(self):
        self._cpu_prev = None
        self._net_prev = None
        self._last = None       # time.monotonic() of the last update (wall time can jump)
        self._last_ip = None
        self.cpu = 0.0
        self.cores = []
        self.cpu_hist = deque([0.0] * 120, maxlen=240)
        self.mem_hist = deque([0.0] * 120, maxlen=240)
        self.temp_hist = deque(maxlen=240)
        self.rx_hist = deque([0.0] * 120, maxlen=240)
        self.tx_hist = deque([0.0] * 120, maxlen=240)
        self.mem_total = self.mem_used = self.mem_avail = 0
        self.swap_total = self.swap_used = 0
        self.temp = None
        self.freq = None
        self.rx_rate = self.tx_rate = 0.0
        self.rx_total = self.tx_total = 0
        self.ip = "offline"
        self.hostname = socket.gethostname()
        self.model = (read("/proc/device-tree/model").strip("\x00\n ") or self._cpuinfo_model())
        self.os_name = self._os_release()
        self.kernel = os.uname().release
        self.arch = os.uname().machine
        self.ncpu = os.cpu_count() or 1
        self.is_pi = "raspberry" in self.model.lower()
        self._proc_prev = {}
        self._proc_t = None
        self.update(force=True)

    # ------------------------------------------------------------- static
    def _cpuinfo_model(self):
        for line in read("/proc/cpuinfo").splitlines():
            if line.lower().startswith(("model name", "model", "hardware")):
                return line.split(":", 1)[1].strip()
        return os.uname().machine

    def _os_release(self):
        for line in read("/etc/os-release").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip('"')
        return "Linux"

    # ------------------------------------------------------------- dynamic
    @property
    def uptime(self):
        try:
            return float(read("/proc/uptime").split()[0])
        except Exception:
            return 0.0

    @property
    def load(self):
        try:
            return os.getloadavg()
        except OSError:
            return (0.0, 0.0, 0.0)

    @property
    def mem_frac(self):
        return self.mem_used / self.mem_total if self.mem_total else 0.0

    def disk(self, path="/"):
        try:
            s = os.statvfs(path)
            total = s.f_blocks * s.f_frsize
            free = s.f_bavail * s.f_frsize
            return total, total - free
        except Exception:
            return 0, 0

    def update(self, force=False):
        now = time.monotonic()
        if not force and self._last is not None and now - self._last < 1.0:
            return False
        dt = now - self._last if self._last is not None else 1.0
        self._last = now
        self._read_cpu()
        self._read_mem()
        t = read("/sys/class/thermal/thermal_zone0/temp").strip()
        self.temp = int(t) / 1000.0 if t.isdigit() else None
        if self.temp is not None:
            self.temp_hist.append(self.temp)
        f = read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq").strip()
        self.freq = int(f) // 1000 if f.isdigit() else None
        self._read_net(dt)
        if self._last_ip is None or now - self._last_ip > 15:
            self._last_ip = now
            self.ip = self._ip()
        return True

    def _read_cpu(self):
        rows = []
        for line in read("/proc/stat").splitlines():
            if not line.startswith("cpu"):
                break
            parts = line.split()
            vals = [int(v) for v in parts[1:9]]
            idle = vals[3] + vals[4]
            rows.append((sum(vals), idle))
        if self._cpu_prev and len(self._cpu_prev) == len(rows):
            usage = []
            for (t1, i1), (t0, i0) in zip(rows, self._cpu_prev):
                dt = t1 - t0
                usage.append(100.0 * (1 - (i1 - i0) / dt) if dt > 0 else 0.0)
            self.cpu = usage[0]
            self.cores = usage[1:]
            self.cpu_hist.append(self.cpu)
        self._cpu_prev = rows

    def _read_mem(self):
        m = {}
        for line in read("/proc/meminfo").splitlines():
            k, _, v = line.partition(":")
            try:
                m[k] = int(v.split()[0]) * 1024
            except (ValueError, IndexError):
                pass
        self.mem_total = m.get("MemTotal", 0)
        self.mem_avail = m.get("MemAvailable", m.get("MemFree", 0))
        self.mem_used = self.mem_total - self.mem_avail
        self.swap_total = m.get("SwapTotal", 0)
        self.swap_used = self.swap_total - m.get("SwapFree", 0)
        self.mem_cached = m.get("Cached", 0)
        self.mem_hist.append(self.mem_frac * 100)

    def _read_net(self, dt):
        rx = tx = 0
        for line in read("/proc/net/dev").splitlines()[2:]:
            name, _, data = line.partition(":")
            if name.strip() == "lo":
                continue
            f = data.split()
            if len(f) >= 9:
                rx += int(f[0])
                tx += int(f[8])
        if self._net_prev:
            self.rx_rate = max(0, rx - self._net_prev[0]) / max(dt, 0.001)
            self.tx_rate = max(0, tx - self._net_prev[1]) / max(dt, 0.001)
            self.rx_hist.append(self.rx_rate)
            self.tx_hist.append(self.tx_rate)
        self._net_prev = (rx, tx)
        self.rx_total, self.tx_total = rx, tx

    def _ip(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.2)
            s.connect(("10.255.255.255", 1))  # no packet is sent for UDP connect
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "offline"

    # ------------------------------------------------------------- processes
    def processes(self):
        """Return list of dicts with pid, user, name, cpu, mem, state, cmd."""
        now = time.monotonic()
        dt = now - self._proc_t if self._proc_t is not None else 0
        self._proc_t = now
        hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
        out, cur = [], {}
        users = {}
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            st = read("/proc/%s/stat" % pid)
            if not st:
                continue
            try:
                lp, rp = st.index("("), st.rindex(")")
                name = st[lp + 1: rp]
                f = st[rp + 2:].split()
                state = f[0]
                ticks = int(f[11]) + int(f[12])
                rss = int(f[21]) * page
                threads = int(f[17])
            except (ValueError, IndexError):
                continue
            cur[pid] = ticks
            prev = self._proc_prev.get(pid)
            cpu = ((ticks - prev) / hz / dt * 100.0) if (prev is not None and dt > 0) else 0.0
            try:
                uid = os.stat("/proc/" + pid).st_uid
                if uid not in users:
                    try:
                        users[uid] = pwd.getpwuid(uid).pw_name
                    except KeyError:
                        users[uid] = str(uid)
                user = users[uid]
            except OSError:
                user = "?"
            cmd = read("/proc/%s/cmdline" % pid).replace("\x00", " ").strip() or "[%s]" % name
            out.append(dict(pid=int(pid), name=name, state=state, cpu=cpu, rss=rss,
                            mem=100.0 * rss / self.mem_total if self.mem_total else 0,
                            user=user, cmd=cmd, threads=threads))
        self._proc_prev = cur
        return out

    # ------------------------------------------------------------- Pi specific
    def vcgencmd(self, *args):
        rc, out = run(["vcgencmd"] + list(args), timeout=2)
        return out.strip() if rc == 0 else None

    def throttled(self):
        v = self.vcgencmd("get_throttled")
        if not v or "=" not in v:
            return None
        try:
            return int(v.split("=")[1], 16)
        except ValueError:
            return None


THROTTLE_BITS = [
    (0, "Under-voltage detected"), (1, "ARM frequency capped"), (2, "Currently throttled"),
    (3, "Soft temperature limit active"), (16, "Under-voltage has occurred"),
    (17, "Frequency capping has occurred"), (18, "Throttling has occurred"),
    (19, "Soft temperature limit has occurred"),
]
