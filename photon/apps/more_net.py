"""More network apps: Ports, Remote Access, Browser, News, Wiki."""
import curses
import datetime
import email.utils
import getpass
import json
import os
import re
import socket
import textwrap
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from ..core import GL, App, ListView, is_back, is_enter, load_json, save_json
from ..sysinfo import have, read, run
from .system import FilterMixin, bg

BROWSER_UA = "Mozilla/5.0 (X11; Linux aarch64) PhotonOS/1.0 TextBrowser"
PAGE_LIMIT = 2 * 1024 * 1024


# --------------------------------------------------------------------------- helpers
def fetch(url, timeout=15, limit=PAGE_LIMIT, accept=None, ua=None):
    """GET url -> (final_url, content_type, charset, data, truncated). Raises on error."""
    req = urllib.request.Request(url, headers={
        "User-Agent": ua or BROWSER_UA, "Accept-Language": "en",
        "Accept": accept or "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
        return (r.geturl(), r.headers.get_content_type(), r.headers.get_content_charset(),
                data[:limit], len(data) > limit)


def net_error(e):
    """Friendly one-line explanation of a network exception."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 429:
            return "The site says: too many requests - wait a minute and try again"
        return "The server answered: HTTP %d %s" % (e.code, e.reason)
    reason = getattr(e, "reason", e)
    if isinstance(reason, socket.gaierror):
        return "No connection - could not look up the site (are you online?)"
    if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason):
        return "No connection - the site took too long to answer"
    if isinstance(reason, ConnectionRefusedError):
        return "No connection - the connection was refused"
    if isinstance(reason, OSError) and getattr(reason, "errno", None) in (101, 113):
        return "No connection - network is unreachable"
    return "Could not load: %s" % str(reason)[:80]


def decode(data, charset):
    if not charset:
        m = re.search(rb"""<meta[^>]+charset=["']?([\w-]+)""", data[:4096], re.I)
        charset = m.group(1).decode("ascii", "ignore") if m else "utf-8"
    try:
        return data.decode(charset, "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def fix_url(u):
    u = u.strip()
    if not u:
        return ""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", u):
        u = "https://" + u
    return u


def split_links(line):
    """Split text into (segment, is_link_marker) parts for colouring [n] markers."""
    out, pos = [], 0
    for m in re.finditer(r"\[\d+\]", line):
        if m.start() > pos:
            out.append((line[pos:m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], False))
    return out


# --------------------------------------------------------------------------- HTML -> text
class HTMLText(HTMLParser):
    BLOCK = {"p", "div", "section", "article", "header", "footer", "nav", "main", "aside", "form",
             "table", "tr", "dl", "dt", "dd", "figure", "figcaption", "address", "details", "summary",
             "center", "fieldset", "caption", "body", "html"}  # tr/table always flush
    SKIP = {"script", "style", "noscript", "head", "svg", "template", "iframe", "object", "canvas", "nav",
            "select", "button", "textarea", "math", "map"}
    VOID = {"br", "hr", "img", "input", "meta", "link", "base", "area", "col", "wbr", "source", "embed"}

    def __init__(self, base=""):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.blocks = []      # (kind, text, depth)
        self.cur = []
        self.kind = "p"
        self.skip = 0
        self.links = []
        self.title = ""
        self.in_title = False
        self.pre = 0
        self.depth = 0
        self.quote = 0
        self.href = None
        self.ol = []
        self.cell = 0

    def flush(self):
        text = "".join(self.cur)
        self.cur = []
        kind = self.kind
        if kind == "li" or kind.startswith("h"):
            self.kind = "p" if not self.quote else "quote"
        if self.pre:
            text = text.replace("\x00", "\n")
            if text.strip("\n"):
                self.blocks.append(("pre", text.strip("\n"), self.depth))
            return
        for part in text.split("\x00"):
            part = re.sub(r"\s+", " ", part).strip()
            if part and part not in ("|",):
                self.blocks.append((kind, part, self.depth))
                if kind == "li":
                    kind = "lic"  # continuation of the same list item

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.in_title = not self.skip and not self.title.strip()
            return
        if tag in self.SKIP:
            if tag != "head":
                self.skip += 1
            return
        if self.skip:
            return
        if tag == "base" and a.get("href"):
            self.base = urllib.parse.urljoin(self.base, a["href"])
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.flush()
            self.kind = tag
        elif tag in ("ul", "ol", "menu"):
            self.flush()
            self.depth += 1
            self.ol.append(0 if tag == "ol" else None)
        elif tag == "li":
            self.flush()
            self.kind = "li"
            if self.ol and self.ol[-1] is not None:
                self.ol[-1] += 1
                self.cur.append("%d. " % self.ol[-1])
        elif tag == "pre":
            self.flush()
            self.pre += 1
        elif tag == "blockquote":
            self.flush()
            self.quote += 1
            self.kind = "quote"
        elif tag == "hr":
            self.flush()
            self.blocks.append(("hr", "", 0))
        elif tag == "br":
            self.cur.append("\x00")
        elif tag in ("div", "center") and self.cell:
            self.cur.append(" ")  # layout divs inside table cells stay on one line
        elif tag in self.BLOCK:
            self.flush()
        elif tag in ("td", "th"):
            self.cell += 1
            self.cur.append("  ")
        elif tag == "a":
            href = a.get("href") or ""
            self.href = href if href and not href.lower().startswith(("javascript:", "#")) else None
        elif tag == "img":
            alt = (a.get("alt") or "").strip()
            if alt and len(alt) < 80:
                self.cur.append(" [img: %s] " % alt)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
            return
        if tag in self.SKIP:
            if tag != "head" and self.skip:
                self.skip -= 1
            return
        if self.skip:
            return
        if tag in ("td", "th"):
            self.cell = max(0, self.cell - 1)
        elif tag in ("div", "center") and self.cell:
            self.cur.append(" ")
        elif tag in ("tr", "table"):
            self.flush()
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6", "li") or tag in self.BLOCK:
            self.flush()
        elif tag in ("ul", "ol", "menu"):
            self.flush()
            self.depth = max(0, self.depth - 1)
            if self.ol:
                self.ol.pop()
        elif tag == "pre":
            self.flush()
            self.pre = max(0, self.pre - 1)
        elif tag == "blockquote":
            self.flush()
            self.quote = max(0, self.quote - 1)
            self.kind = "quote" if self.quote else "p"
        elif tag == "a" and self.href:
            self.links.append(urllib.parse.urljoin(self.base, self.href))
            self.cur.append("[%d]" % len(self.links))
            self.href = None

    def handle_data(self, data):
        if self.in_title:
            self.title += data
            return
        if self.skip:
            return
        self.cur.append(data)

    def close(self):
        try:
            super().close()
        except Exception:
            pass
        self.flush()


def html_to_blocks(html, base=""):
    p = HTMLText(base)
    try:
        p.feed(html)
    except Exception:
        pass
    p.close()
    return p.blocks, p.links, re.sub(r"\s+", " ", p.title).strip()


def html_to_plain(html):
    blocks, _, _ = html_to_blocks(html)
    return re.sub(r"\[\d+\]", "", "\n".join(b[1] for b in blocks if b[1]))


class TextDoc:
    """Wrapped, scrollable text made of (kind, text, depth) blocks."""

    def __init__(self, blocks):
        self.blocks = blocks
        self._w = None
        self._lines = []
        self.top = 0

    def lines(self, w):
        w = max(12, w)
        if w == self._w:
            return self._lines
        out = []

        def blank():
            if out and out[-1][0] != "":
                out.append(("", "norm"))
        prev = None
        for kind, text, depth in self.blocks:
            if prev in ("li", "lic") and kind not in ("li", "lic"):
                blank()
            if kind in ("h1", "h2"):
                blank()
                for l in textwrap.wrap(text, w) or [""]:
                    out.append((l, "acc"))
                out.append(((GL.hh if kind == "h1" else GL.h) * min(w, len(text)), "acc" if kind == "h1" else "dim"))
            elif kind in ("h3", "h4", "h5", "h6"):
                blank()
                for l in textwrap.wrap(text, w) or [""]:
                    out.append((l, "acc2"))
            elif kind in ("li", "lic"):
                ind = "  " * max(0, depth - 1)
                first = ind + (GL.bullet + " " if kind == "li" and not re.match(r"\d+\. ", text) else "  ")
                for l in textwrap.wrap(text, w, initial_indent=first, subsequent_indent=ind + "  ") or [first]:
                    out.append((l, "norm"))
            elif kind == "pre":
                blank()
                for raw in text.expandtabs(4).split("\n"):
                    for i in range(0, max(1, len(raw)), w):
                        out.append((raw[i:i + w], "ok"))
                blank()
            elif kind == "quote":
                for l in textwrap.wrap(text, w - 2) or [""]:
                    out.append((GL.v + " " + l, "dim"))
            elif kind == "hr":
                blank()
                out.append((GL.h * w, "box"))
                blank()
            elif kind == "dim":
                for l in textwrap.wrap(text, w) or [""]:
                    out.append((l, "dim"))
                blank()
            else:
                for l in textwrap.wrap(text, w) or [""]:
                    out.append((l, "norm"))
                blank()
            prev = kind
        while out and out[0][0] == "":
            out.pop(0)
        self._w, self._lines = w, out
        return out

    def scroll_key(self, k, h):
        n = len(self._lines)
        moves = {curses.KEY_UP: -1, "k": -1, curses.KEY_DOWN: 1, "j": 1, curses.KEY_PPAGE: -(h - 1),
                 curses.KEY_NPAGE: h - 1, " ": h - 1, curses.KEY_HOME: -10 ** 9, curses.KEY_END: 10 ** 9}
        if k not in moves:
            return False
        self.top = max(0, min(max(0, n - h), self.top + moves[k]))
        return True

    def draw(self, app, c, y, x, h, w):
        A = app.A
        lines = self.lines(w - 1)
        self.top = max(0, min(self.top, max(0, len(lines) - h)))
        for i in range(h):
            idx = self.top + i
            if idx >= len(lines):
                break
            text, role = lines[idx]
            if "[" in text and role == "norm":
                cx = x
                for seg, link in split_links(text):
                    c.put(y + i, cx, seg, A("acc") if link else A(role))
                    cx += len(seg)
            else:
                c.put(y + i, x, text, A(role))
        if len(lines) > h and h > 1:
            size = max(1, h * h // len(lines))
            pos = (h - size) * self.top // max(1, len(lines) - h)
            for i in range(h):
                c.put(y + i, x + w - 1, GL.full if pos <= i < pos + size else GL.v, A("box"))


# =========================================================================== Ports
def _hex_addr(h):
    try:
        if len(h) == 8:
            return socket.inet_ntop(socket.AF_INET, bytes.fromhex(h)[::-1])
        raw = b"".join(bytes.fromhex(h[i:i + 8])[::-1] for i in range(0, 32, 8))
        return socket.inet_ntop(socket.AF_INET6, raw)
    except (ValueError, OSError):
        return h


class Ports(App, FilterMixin):
    name = "Ports"
    icon = ("[::]", ":8080")
    cat = "Network"
    desc = "Which programs are listening on network ports"
    interval = 1.0
    hints = (("Enter", "Details"), ("/", "Filter"), ("u", "UDP on/off"), ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.socks = []
        self.show_udp = True
        self.loading = True
        self.source = ""
        self._new = False
        bg(self.load)

    @staticmethod
    def _service(port, proto):
        try:
            return socket.getservbyport(port, proto)
        except (OSError, OverflowError):
            return ""

    def _from_ss(self):
        rc, out = run(["ss", "-tulpnH"], timeout=5)
        if rc != 0:
            return None
        res = []
        for line in out.splitlines():
            f = line.split()
            if len(f) < 5:
                continue
            proto = f[0]
            local = f[4]
            addr, _, port = local.rpartition(":")
            addr = addr.strip("[]").split("%")[0]
            if not port.isdigit():
                continue
            procs = re.findall(r'\("([^"]+)",pid=(\d+)', line)
            res.append(dict(proto=proto, addr=addr, port=int(port),
                            proc=",".join(sorted(set(p[0] for p in procs))),
                            pid=int(procs[0][1]) if procs else None))
        return res

    def _from_proc(self):
        inodes = {}
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                fds = os.listdir("/proc/%s/fd" % pid)
            except OSError:
                continue
            for fd in fds:
                try:
                    t = os.readlink("/proc/%s/fd/%s" % (pid, fd))
                except OSError:
                    continue
                if t.startswith("socket:["):
                    inodes[t[8:-1]] = int(pid)
        res = []
        for fn, proto, state in (("tcp", "tcp", "0A"), ("tcp6", "tcp", "0A"), ("udp", "udp", "07"),
                                 ("udp6", "udp", "07")):
            for line in read("/proc/net/" + fn).splitlines()[1:]:
                f = line.split()
                if len(f) < 10 or f[3] != state:
                    continue
                ah, _, ph = f[1].partition(":")
                pid = inodes.get(f[9])
                name = read("/proc/%d/comm" % pid).strip() if pid else ""
                res.append(dict(proto=proto, addr=_hex_addr(ah), port=int(ph, 16), proc=name, pid=pid))
        return res

    def load(self):
        res = self._from_ss() if have("ss") else None
        self.source = "ss"
        if res is None:
            res = self._from_proc()
            self.source = "/proc/net"
        seen, out = set(), []
        for s in res:
            k = (s["proto"], s["addr"], s["port"])
            if k in seen:
                continue
            seen.add(k)
            s["svc"] = self._service(s["port"], s["proto"])
            a = s["addr"]
            if a.startswith("127.") or a == "::1":
                s["reach"] = "this Pi only"
            elif a in ("0.0.0.0", "::", "*", ""):
                s["reach"] = "all networks"
            else:
                s["reach"] = "one address"
            out.append(s)
        out.sort(key=lambda s: (s["proto"] != "tcp", s["port"], s["addr"]))
        self.socks = out
        self.loading = False
        self._new = True

    def refilter(self):
        f = self.filter_text()
        items = [s for s in self.socks if (self.show_udp or s["proto"] == "tcp") and
                 (not f or f in ("%s %d %s %s %s" % (s["proto"], s["port"], s["svc"], s["proc"], s["addr"])).lower())]
        self.lv.set(items)

    def tick(self):
        if self._new:
            self._new = False
            self.refilter()
            return True

    def key(self, k):
        if self.filter_key(k):
            return True
        s = self.lv.current
        if k == "r":
            self.loading = True
            bg(self.load)
        elif k == "u":
            self.show_udp = not self.show_udp
            self.refilter()
        elif is_enter(k) and s:
            cmd = read("/proc/%d/cmdline" % s["pid"]).replace("\x00", " ").strip() if s["pid"] else ""
            lines = ["Protocol:  %s" % s["proto"].upper(), "Port:      %d" % s["port"],
                     "Service:   %s" % (s["svc"] or "(not a well-known port)"),
                     "Address:   %s" % (s["addr"] or "*"), "Reachable: %s" % s["reach"],
                     "Program:   %s" % (s["proc"] or "unknown (run as root to see)"),
                     "PID:       %s" % (s["pid"] or "-")]
            if cmd:
                lines += ["", "Command:"] + [cmd[i:i + 64] for i in range(0, min(len(cmd), 320), 64)]
            if s["reach"] == "all networks":
                lines += ["", "Other devices on your network can connect to this port."]
            elif s["reach"] == "this Pi only":
                lines += ["", "Only programs on this Pi can connect (safe)."]
            self.os.message("%s port %d" % (s["proto"].upper(), s["port"]), lines)
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        c.put(0, 0, (" %-5s %6s  %-14s %-26s %-13s %s" % ("PROTO", "PORT", "SERVICE", "ADDRESS", "REACH",
                                                        "PROGRAM")).ljust(c.w), A("bar"))
        c.right(0, "%d listening " % len(self.lv.items), A("bar"))
        if self.loading and not self.socks:
            c.put(2, 2, "Looking for listening sockets...", A("dim"))
            return
        if not self.lv.items:
            c.put(2, 2, "Nothing is listening (or the filter hides everything).", A("dim"))

        def row(cc, y, x, w, s, sel):
            line = " %-5s %6d  %-14s %-26s %-13s %s" % (s["proto"], s["port"], (s["svc"] or "-")[:14],
                                                         (s["addr"] or "*")[:26], s["reach"], s["proc"] or "?")
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
                return
            cc.put(y, x, line[:w], A("norm"))
            cc.put(y, x + 7, "%6d" % s["port"], A("acc"))
            role = {"all networks": "warn", "this Pi only": "ok"}.get(s["reach"], "norm")
            cc.put(y, x + 57, s["reach"], A(role))
        foot = 1
        self.lv.draw(c, 1, 0, c.h - 1 - foot, c.w, row, attr_sb=A("box"))
        if self.filtering or self.filter_text():
            self.draw_filter(c, c.h - 1)
        else:
            unknown = any(not s["proc"] for s in self.socks)
            msg = "source: %s" % self.source
            if unknown and os.geteuid() != 0:
                msg += "   (some program names need root to see)"
            c.put(c.h - 1, 1, msg[: c.w - 2], A("dim"))


# =========================================================================== Remote Access
class RemoteAccess(App):
    name = "Remote Access"
    icon = ("[]--[]", " SSH  ")
    cat = "Network"
    desc = "Control this Pi from another computer via SSH"
    interval = 1.0
    hints = (("e", "Enable SSH"), ("d", "Disable SSH"), ("f", "Fingerprints"), ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        self.st = {}
        self.loading = True
        self._new = False
        try:
            self.user = getpass.getuser()
        except Exception:
            self.user = "pi"
        bg(self.load)

    def load(self):
        st = {}
        st["installed"] = os.path.exists("/usr/sbin/sshd") or have("sshd")
        unit = "ssh"
        if have("systemctl"):
            for key, verb in (("active", "is-active"), ("enabled", "is-enabled")):
                rc, out = run(["systemctl", verb, "ssh"], timeout=4)
                first = out.strip().splitlines()[0].strip() if out.strip() else ""
                st[key] = first if first and " " not in first else "unknown"
        else:
            st["active"] = st["enabled"] = "unknown"
        st["unit"] = unit
        listening = False
        for fn in ("tcp", "tcp6"):
            for line in read("/proc/net/" + fn).splitlines()[1:]:
                f = line.split()
                if len(f) > 3 and f[3] == "0A" and f[1].endswith(":0016"):
                    listening = True
        st["listening"] = listening
        ips = []
        rc, out = run(["ip", "-o", "-4", "addr", "show"], timeout=3)
        for line in (out.splitlines() if rc == 0 else []):
            f = line.split()
            if len(f) >= 4 and f[1] != "lo":
                ips.append((f[1], f[3].split("/")[0]))
        if not ips and self.sys.ip not in ("offline", ""):
            ips.append(("net", self.sys.ip))
        st["ips"] = ips
        rc, out = run(["who"], timeout=3)
        st["sessions"] = [l for l in out.splitlines() if "(" in l and l.strip()]
        st["vnc"] = [n for n in ("wayvnc", "vncserver-x11", "x11vnc", "rpi-connect", "rpi-connect-lite") if have(n)]
        self.st = st
        self.loading = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def key(self, k):
        st = self.st
        if k == "r":
            bg(self.load)
        elif k == "e":
            if not st.get("installed"):
                if self.os.confirm("SSH server is not installed. Install it now?"):
                    self.os.apt_install(["openssh-server"], title="Installing the SSH server")
            if self.os.confirm("Turn on SSH (now and at every boot)?"):
                rc = self.os.run_external(self.os.sudo(["systemctl", "enable", "--now", "ssh"]),
                                          title="Enabling SSH")
                if rc == 0:
                    self.toast("SSH enabled - see the connect instructions", "ok")
                else:
                    self.toast("Could not enable SSH (exit %s)" % rc, "err")
            bg(self.load)
        elif k == "d":
            warn = "You are connected over SSH right now! " if os.environ.get("SSH_CONNECTION") else ""
            if self.os.confirm(warn + "Turn off SSH?", danger=True):
                rc = self.os.run_external(self.os.sudo(["systemctl", "disable", "--now", "ssh"]),
                                          title="Disabling SSH")
                if rc == 0:
                    self.toast("SSH disabled", "warn")
                else:
                    self.toast("Could not disable SSH (exit %s)" % rc, "err")
            bg(self.load)
        elif k == "f":
            lines = ["When you connect for the first time, your computer shows a",
                     "'fingerprint'. It should match one of these:", ""]
            keys = sorted(f for f in os.listdir("/etc/ssh") if f.endswith(".pub")) if os.path.isdir("/etc/ssh") else []
            for fn in keys:
                rc, out = run(["ssh-keygen", "-lf", os.path.join("/etc/ssh", fn)], timeout=3)
                if rc == 0 and out.strip():
                    p = out.split()
                    lines.append("%-8s %s" % (p[-1].strip("()") if p else "", p[1] if len(p) > 1 else out.strip()))
            if len(lines) == 3:
                lines.append("(no host keys found - SSH may not be installed)")
            self.os.message("SSH host key fingerprints", lines)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        st = self.st
        if self.loading and not st:
            c.put(1, 2, "Checking SSH status...", A("dim"))
            return
        active = st.get("active") == "active"
        enabled = st.get("enabled") == "enabled"
        p = self.panel(c, 0, 0, 5, c.w, "SSH server", True)
        if not st.get("installed"):
            p.put(0, 0, GL.bullet + " not installed", A("err"))
            p.put(1, 0, "Press e to install and turn it on.", A("dim"))
        else:
            p.put(0, 0, GL.bullet, A("ok") if active else A("err"))
            p.put(0, 2, "running" if active else "stopped (%s)" % st.get("active", "?"), A("ok") if active else A("err"))
            p.put(0, 24, "starts at boot: %s" % ("yes" if enabled else "no (%s)" % st.get("enabled", "?")),
                  A("norm") if enabled else A("warn"))
            p.put(1, 0, "Port 22 is %s" % ("open - ready for connections" if st.get("listening") else "not listening"),
                  A("dim"))
            p.put(2, 0, ("Press d to turn it off." if active else "Press e to turn it on."), A("dim"))
        y = 5
        ips = st.get("ips", [])
        h = min(max(5, len(ips) + 4), max(3, c.h - y))
        q = self.panel(c, y, 0, h, c.w, "How to connect from another computer")
        q.put(0, 0, "Open a terminal (Windows: PowerShell, Mac: Terminal) and type:", A("dim"))
        r = 1
        for ifname, ip in ips:
            if r >= q.h:
                break
            q.put(r, 2, "ssh %s@%s" % (self.user, ip), A("acc"))
            q.put(r, 4 + len("ssh %s@%s" % (self.user, ip)) + 2, "(%s)" % ifname, A("dim"))
            r += 1
        if not ips and r < q.h:
            q.put(r, 2, "No network address - connect Wi-Fi or Ethernet first.", A("warn"))
            r += 1
        if r < q.h:
            q.put(r, 2, "ssh %s@%s.local" % (self.user, self.sys.hostname), A("acc2"))
            q.put(r, 4 + len("ssh %s@%s.local" % (self.user, self.sys.hostname)) + 2, "(by name)", A("dim"))
            r += 1
        if r < q.h:
            q.put(r, 0, "Then type your password. Phones: try an app like Termius.", A("dim"))
        y += h
        if c.h - y >= 3:
            sess = st.get("sessions", [])
            hh = c.h - y
            s = self.panel(c, y, 0, hh, c.w, "Who is connected (%d)" % len(sess))
            r = 0
            for l in sess[: max(0, s.h - 2)]:
                s.put(r, 0, GL.bullet + " " + l, A("ok"))
                r += 1
            if not sess:
                s.put(r, 0, "Nobody is connected over SSH right now.", A("dim"))
                r += 1
            if r < s.h:
                if st.get("vnc"):
                    s.put(s.h - 1, 0, "Also found: %s (remote desktop/screen sharing)" % ", ".join(st["vnc"]), A("dim"))
                else:
                    s.put(s.h - 1, 0, "Lite has no desktop; for remote access from a browser try "
                          "Raspberry Pi Connect (rpi-connect-lite).", A("dim"))


# =========================================================================== Browser
class Browser(App):
    name = "Browser"
    icon = ("┌www┐", "└───┘")
    cat = "Network"
    desc = "A tiny text web browser"
    interval = 1.0
    singleton = True
    hints = (("g", "Go to"), ("1-9 Enter", "Follow link"), ("b", "Back"), ("L", "Links"),
             ("B", "Bookmark"), ("l", "Bookmarks"), ("H", "History"))

    def __init__(self, os_, url=None):
        super().__init__(os_)
        self.url = ""
        self.title_ = ""
        self.doc = None
        self.links = []
        self.back = []         # (url, top)
        self.history = load_json("browser_history.json", [])
        self.bookmarks = load_json("browser_bookmarks.json", [
            {"title": "Raspberry Pi News", "url": "https://www.raspberrypi.com/news/"},
            {"title": "Wikipedia", "url": "https://en.m.wikipedia.org/"},
            {"title": "Lite.cnn (text news)", "url": "https://lite.cnn.com/"},
            {"title": "Hacker News", "url": "https://news.ycombinator.com/"},
        ])
        self.cache = {}
        self.loading = None
        self.err = None
        self.num = ""
        self._res = None
        self._new = False
        self._gen = 0
        self._h = 10
        if url:
            self.go(url)

    def title(self):
        return "Browser" + ((" - " + self.title_[:30]) if self.title_ else "")

    # ------------------------------------------------------------ loading
    def reopen(self, url=None):
        if url:
            self.go(url)

    def go(self, url, push=True, top=0):
        url = fix_url(url)
        if not url:
            return
        if push and self.url and not (self.back and self.back[-1][0] == self.url):
            self.back.append((self.url, self.doc.top if self.doc else 0))
            self.back = self.back[-50:]
        self._gen += 1
        if url in self.cache:
            self._apply(self.cache[url], top)
            return
        self.loading = url
        self.err = None
        bg(self._fetch, url, top, self._gen)

    def _fetch(self, url, top, gen=0):
        try:
            final, ctype, cs, data, trunc = fetch(url, 15)
            if ctype in ("text/html", "application/xhtml+xml") or (
                    ctype == "text/plain" and re.search(rb"<(!doctype html|html)", data[:2000], re.I)):
                base, wtitle = final, ""
                pu = urllib.parse.urlparse(final)
                if pu.netloc.endswith("wikipedia.org") and "action=render" in pu.query:
                    # article body only (used by the Wiki app); links are relative to /wiki/
                    base = "%s://%s/wiki/" % (pu.scheme, pu.netloc)
                    wtitle = urllib.parse.parse_qs(pu.query).get("title", [""])[0].replace("_", " ")
                blocks, links, title = html_to_blocks(decode(data, cs), base)
                if wtitle:
                    title = wtitle + " - Wikipedia"
                    blocks.insert(0, ("h1", wtitle, 0))
            elif ctype.startswith("text/") or ctype in ("application/json", "application/xml"):
                text = decode(data, cs)
                blocks, links, title = [("pre", text, 0)], [], final.rsplit("/", 1)[-1]
            else:
                blocks = [("h1", "Not a web page", 0),
                          ("p", "This link is a %s file (%d KB). PhotonOS's browser can only show text." %
                           (ctype, len(data) // 1024), 0),
                          ("p", "Download it in the Terminal with:  wget '%s'" % final, 0)]
                links, title = [], "file"
            if trunc:
                blocks.append(("dim", "[page truncated at 2 MB]", 0))
            if not blocks:
                blocks = [("dim", "(this page has no readable text - it may need JavaScript)", 0)]
            res = dict(url=final, req=url, title=title or final, blocks=blocks, links=links)
            res = (res, top, None)
        except Exception as e:
            res = (None, top, net_error(e))
        if gen == self._gen:  # ignore pages the user has already navigated away from
            self._res = res
            self._new = True

    def _apply(self, res, top=0):
        self.url = res["url"]
        self.title_ = res["title"]
        self.doc = TextDoc(res["blocks"])
        self.doc.top = top
        self.links = res["links"]
        self.loading = None
        self.cache[res["url"]] = res
        self.cache[res.get("req", res["url"])] = res
        if len(self.cache) > 20:
            self.cache.pop(next(iter(self.cache)))
        self.history = [h for h in self.history if h.get("url") != res["url"]]
        self.history.append({"url": res["url"], "title": res["title"][:80]})
        self.history = self.history[-100:]
        save_json("browser_history.json", self.history)

    def tick(self):
        if self._new:
            self._new = False
            res, top, err = self._res
            if err:
                self.loading = None
                self.err = err
                if self.back and self.back[-1][0] == self.url:
                    self.back.pop()
            else:
                self._apply(res, top)
            return True

    def follow(self, n):
        if 1 <= n <= len(self.links):
            link = self.links[n - 1]
            if not link.lower().startswith(("http://", "https://")):
                self.toast("Can't open %s links" % link.split(":")[0], "warn")
                return
            m = re.match(r"^https?://([a-z-]+)\.(?:m\.)?wikipedia\.org/wiki/([^#?:]+)$", link)
            if m:  # Wikipedia articles: fetch the body only, without menus
                link = "https://%s.wikipedia.org/w/index.php?action=render&title=%s" % (m.group(1), m.group(2))
            self.go(link)
        else:
            self.toast("No link [%d] on this page" % n, "warn")

    def go_back(self):
        if self.back:
            url, top = self.back.pop()
            self.go(url, push=False, top=top)
        else:
            self.toast("Nothing to go back to")

    def pick_url(self, title, entries):
        if not entries:
            self.toast("The list is empty")
            return
        opts = [("%s  %s" % (e.get("title", "")[:40], e["url"]))[:70] for e in entries]
        i = self.os.choose(title, opts)
        if i is not None:
            self.go(entries[i]["url"])

    # ------------------------------------------------------------ keys
    def key(self, k):
        if isinstance(k, str) and k.isdigit():
            self.num = (self.num + k)[-4:]
            return True
        if is_back(k) and self.num:
            self.num = self.num[:-1]
            return True
        if is_enter(k):
            if self.num:
                n, self.num = int(self.num), ""
                self.follow(n)
            else:
                u = self.os.prompt("Go to address", self.url or "", hint="e.g. example.com or a full https:// link")
                if u:
                    self.go(u)
            return True
        self.num = ""
        if k == "g":
            u = self.os.prompt("Go to address", self.url or "", hint="e.g. example.com or a full https:// link")
            if u:
                self.go(u)
        elif k == "f":
            if not self.links:
                self.toast("No links on this page")
            else:
                n = self.os.prompt("Follow link number (1-%d)" % len(self.links))
                if n and n.strip().isdigit():
                    self.follow(int(n.strip()))
        elif k == "b" or is_back(k) or k == curses.KEY_LEFT:
            self.go_back()
        elif k == "r" and self.url:
            self.cache.pop(self.url, None)
            self.go(self.url, push=False, top=self.doc.top if self.doc else 0)
        elif k == "L":
            self.pick_url("Links on this page", [{"title": "[%d]" % (i + 1), "url": u} for i, u in enumerate(self.links)])
        elif k == "B":
            if not self.url:
                self.toast("Open a page first")
            elif any(b["url"].rstrip("/") == self.url.rstrip("/") for b in self.bookmarks):
                if self.os.confirm("Remove this bookmark?"):
                    self.bookmarks = [b for b in self.bookmarks if b["url"].rstrip("/") != self.url.rstrip("/")]
                    save_json("browser_bookmarks.json", self.bookmarks)
                    self.toast("Bookmark removed")
            else:
                self.bookmarks.append({"title": self.title_[:60], "url": self.url})
                save_json("browser_bookmarks.json", self.bookmarks)
                self.toast("Bookmarked", "ok")
        elif k == "l":
            self.pick_url("Bookmarks", self.bookmarks)
        elif k == "H":
            self.pick_url("History (newest first)", list(reversed(self.history[-40:])))
        elif self.doc and self.doc.scroll_key(k, self._h):
            pass
        else:
            return False
        return True

    # ------------------------------------------------------------ draw
    def draw(self, c):
        A = self.A
        status = self.loading and ("Loading %s ..." % self.loading)
        c.put(0, 0, (" " + (self.url or "no page")).ljust(c.w), A("input"))
        if self.num:
            c.right(0, " link [%s] Enter " % self.num, A("sel"))
        elif self.links:
            c.right(0, " %d links " % len(self.links), A("bar"))
        y0 = 1
        if self.title_ and c.h > 8:
            c.put(1, 1, self.title_[: c.w - 2], A("title"))
            y0 = 2
        if status:
            c.put(c.h - 1, 0, (" " + status)[: c.w].ljust(c.w), A("barhi"))
        elif self.err:
            c.put(c.h - 1, 0, (" " + self.err)[: c.w].ljust(c.w), A("err"))
        h = c.h - y0 - 1
        self._h = max(1, h)
        if self.doc is None:
            self._welcome(c, y0 + 1)
            return
        self.doc.draw(self, c, y0, 1, h, c.w - 1)
        if not status and not self.err:
            lines = self.doc.lines(c.w - 2)
            pct = 100 if len(lines) <= h else int(100 * min(1.0, (self.doc.top + h) / float(len(lines))))
            c.put(c.h - 1, 0, (" %d%%   number+Enter follows a link   g go   b back" % pct)[: c.w].ljust(c.w), A("bar"))

    def _welcome(self, c, y):
        A = self.A
        c.put(y, 2, "Welcome to the PhotonOS text browser.", A("acc"))
        tips = ["Press g (or Enter) and type an address, e.g.  example.com",
                "Links show up as [1], [2] ... - type the number and press Enter.",
                "b goes back, B bookmarks a page, l lists bookmarks, H shows history.",
                "Pages that need JavaScript will not work; simple sites do."]
        for i, t in enumerate(tips):
            c.put(y + 2 + i, 4, t, A("dim"))
        yy = y + 3 + len(tips)
        if yy < c.h - 2 and self.bookmarks:
            c.put(yy, 2, "Bookmarks (press l):", A("title"))
            for i, b in enumerate(self.bookmarks[: max(0, c.h - yy - 3)]):
                c.put(yy + 1 + i, 4, "%s %s" % (GL.bullet, b.get("title") or b["url"]), A("norm"))
                c.hit(yy + 1 + i, 4, 1, 40, ("call", lambda u=b["url"]: self.go(u)))


# =========================================================================== News
DEFAULT_FEEDS = [
    {"title": "Raspberry Pi News", "url": "https://www.raspberrypi.com/news/feed/"},
    {"title": "Hacker News", "url": "https://hnrss.org/frontpage"},
    {"title": "BBC Technology", "url": "https://feeds.bbci.co.uk/news/technology/rss.xml"},
]


def _ln(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _fmt_date(s):
    s = (s or "").strip()
    if not s:
        return ""
    dt = None
    try:
        dt = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        dt = None
    if dt is None:
        try:
            iso = re.sub(r"\.\d+", "", s.replace("Z", "+00:00"))
            dt = datetime.datetime.fromisoformat(iso)
        except ValueError:
            return s[:16]
    try:
        if dt.tzinfo is not None:
            dt = dt.astimezone()
    except (ValueError, OverflowError, OSError):
        pass
    return dt.strftime("%Y-%m-%d %H:%M")


def parse_feed(data):
    """Parse RSS/Atom bytes -> (title, [dict(title, link, date, summary)])."""
    root = ET.fromstring(data)
    title = ""
    for el in [root] + list(root):
        for ch in el:
            if _ln(ch.tag) == "title":
                title = "".join(ch.itertext()).strip()
                break
        if title:
            break
    items = []
    for el in root.iter():
        if _ln(el.tag) not in ("item", "entry"):
            continue
        it = {"title": "", "link": "", "date": "", "summary": ""}
        for ch in el:
            n = _ln(ch.tag)
            if n == "title":
                it["title"] = re.sub(r"\s+", " ", "".join(ch.itertext())).strip()
            elif n == "link":
                href = ch.get("href")
                if href:
                    if ch.get("rel", "alternate") == "alternate" or not it["link"]:
                        it["link"] = href
                elif ch.text and ch.text.strip():
                    it["link"] = ch.text.strip()
            elif n in ("pubdate", "published", "updated", "date") and not it["date"]:
                it["date"] = _fmt_date(ch.text)
            elif n in ("description", "summary", "content", "encoded"):
                txt = "".join(ch.itertext()).strip()
                if len(txt) > len(it["summary"]):
                    it["summary"] = txt
            elif n == "guid" and not it["link"] and (ch.text or "").startswith("http"):
                it["link"] = ch.text.strip()
        if it["summary"]:
            it["summary"] = html_to_plain(it["summary"])[:4000]
        if it["title"] or it["link"]:
            items.append(it)
    return title, items[:100]


class News(App):
    name = "News"
    icon = ("▀▀▀▀", "NEWS")
    cat = "Network"
    desc = "Read RSS news feeds"
    interval = 1.0
    hints = (("Enter", "Open"), ("o", "Open in Browser"), ("b", "Back"), ("a", "Add feed"), ("d", "Delete feed"),
             ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        feeds = load_json("news_feeds.json", None)
        self.feeds = feeds if isinstance(feeds, list) and feeds else [dict(f) for f in DEFAULT_FEEDS]
        self.cache = load_json("news_cache.json", {})
        if not isinstance(self.cache, dict):
            self.cache = {}
        self.view = 0
        self.flv = ListView(self.feeds)
        self.ilv = ListView()
        self.feed = None
        self.doc = None
        self.loading = set()
        self.errs = {}
        self._new = False
        self._h = 10
        self._save_lock = threading.Lock()

    def load(self, url, add=False):
        self.loading.add(url)
        self._new = True
        try:
            _, _, _, data, _ = fetch(url, 15, accept="application/rss+xml, application/atom+xml, application/xml, text/xml, */*")
            title, items = parse_feed(data)
            with self._save_lock:  # several feeds load in parallel; one writer at a time
                self.cache[url] = {"t": time.time(), "title": title, "items": items}
                save_json("news_cache.json", self.cache)
            self.errs.pop(url, None)
            if add:
                self.feeds.append({"title": title or url, "url": url})
                save_json("news_feeds.json", self.feeds)
                self.toast("Added %s (%d stories)" % (title or "feed", len(items)), "ok")
        except ET.ParseError:
            self.errs[url] = "That address is not an RSS/Atom feed"
            if add:
                self.toast(self.errs[url], "err")
        except Exception as e:
            self.errs[url] = net_error(e)
            if add:
                self.toast(self.errs[url], "err")
        self.loading.discard(url)
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            self.flv.set(self.feeds)
            if self.feed:
                self.ilv.set(self.cache.get(self.feed["url"], {}).get("items", []))
            return True

    def open_feed(self, f):
        self.feed = f
        self.view = 1
        self.ilv.set(self.cache.get(f["url"], {}).get("items", []), keep=False)
        ent = self.cache.get(f["url"])
        if f["url"] not in self.loading and (not ent or time.time() - ent.get("t", 0) > 600):
            bg(self.load, f["url"])

    def open_item(self, it):
        blocks = [("h2", it["title"] or "(untitled)", 0)]
        if it.get("date"):
            blocks.append(("dim", it["date"] + ("   " + self.feed["title"] if self.feed else ""), 0))
        for para in (it.get("summary") or "No summary in the feed.").split("\n"):
            if para.strip():
                blocks.append(("p", para, 0))
        if it.get("link"):
            blocks.append(("hr", "", 0))
            blocks.append(("dim", "Press o to read the full story in the Browser.", 0))
            blocks.append(("dim", it["link"], 0))
        self.doc = TextDoc(blocks)
        self.view = 2

    def key(self, k):
        if self.view > 0 and (k in ("b", curses.KEY_LEFT) or is_back(k)):
            self.view -= 1
            return True
        if k == "o" and self.view > 0:
            it = self.ilv.current
            if it and it.get("link"):
                self.os.open_app("Browser", url=it["link"])
            else:
                self.toast("This story has no link", "warn")
            return True
        if k == "a":
            u = self.os.prompt("Feed address (RSS or Atom)", "", hint="e.g. https://hnrss.org/newest")
            if u and fix_url(u):
                u = fix_url(u)
                if any(f["url"] == u for f in self.feeds):
                    self.toast("You already have that feed")
                else:
                    self.toast("Checking feed...")
                    bg(self.load, u, True)
            return True
        if k == "r":
            if self.view == 0:
                for f in self.feeds:
                    if f["url"] not in self.loading:
                        bg(self.load, f["url"])
            elif self.feed:
                bg(self.load, self.feed["url"])
            return True
        if self.view == 0:
            f = self.flv.current
            if k == "d" and f:
                if self.os.confirm("Delete feed %s?" % f["title"][:30], danger=True):
                    self.feeds.remove(f)
                    save_json("news_feeds.json", self.feeds)
                    self.flv.set(self.feeds)
                return True
            if (is_enter(k) or k == curses.KEY_RIGHT) and f:
                self.open_feed(f)
                return True
            return self.flv.key(k)
        if self.view == 1:
            if (is_enter(k) or k == curses.KEY_RIGHT) and self.ilv.current:
                self.open_item(self.ilv.current)
                return True
            return self.ilv.key(k)
        if self.view == 2 and self.doc:
            if k in ("n", "p"):
                lv = self.ilv
                if lv.items:
                    lv.sel = max(0, min(len(lv.items) - 1, lv.sel + (1 if k == "n" else -1)))
                    self.open_item(lv.current)
                return True
            return self.doc.scroll_key(k, self._h)
        return False

    def _ago(self, t):
        d = time.time() - t
        if d < 90:
            return "just now"
        if d < 3600:
            return "%dm ago" % (d // 60)
        if d < 86400:
            return "%dh ago" % (d // 3600)
        return "%dd ago" % (d // 86400)

    def draw(self, c):
        A = self.A
        if self.view == 0:
            c.put(0, 0, " Your feeds".ljust(c.w), A("bar"))
            c.right(0, "Enter open  a add  d delete  r refresh all ", A("bar"))

            def row(cc, y, x, w, f, sel):
                ent = self.cache.get(f["url"])
                if f["url"] in self.loading:
                    info = "loading..."
                elif f["url"] in self.errs:
                    info = "offline"
                elif ent:
                    info = "%d stories, %s" % (len(ent.get("items", [])), self._ago(ent.get("t", 0)))
                else:
                    info = "not loaded yet"
                line = " %s %-34s %s" % (GL.bullet, f["title"][:34], info)
                if sel:
                    cc.put(y, x, line[:w].ljust(w), A("sel"))
                else:
                    cc.put(y, x, line[:w], A("norm"))
                    cc.put(y, x + 1, GL.bullet, A("err") if f["url"] in self.errs else A("acc"))
                    cc.put(y, x + 38, info[: max(0, w - 38)], A("dim"))
            self.flv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))
            if not self.feeds:
                c.put(2, 2, "No feeds. Press a to add one.", A("dim"))
            f = self.flv.current
            if f:
                c.put(c.h - 1, 1, f["url"][: c.w - 2], A("dim"))
        elif self.view == 1:
            f = self.feed
            ent = self.cache.get(f["url"], {})
            c.put(0, 0, (" %s" % f["title"]).ljust(c.w), A("bar"))
            if f["url"] in self.loading:
                c.right(0, " loading... ", A("barhi"))
            elif ent:
                c.right(0, " updated %s " % self._ago(ent.get("t", 0)), A("bar"))
            err = self.errs.get(f["url"])
            if err:
                msg = err + (" - showing saved stories" if ent.get("items") else "")
                c.put(c.h - 1, 1, msg[: c.w - 2], A("warn"))
            if not self.ilv.items:
                c.put(2, 2, "Loading stories..." if f["url"] in self.loading else
                      "No stories. Press r to try again.", A("dim"))
                return

            def row(cc, y, x, w, it, sel):
                d = (it.get("date") or "")[5:16]
                line = " %-11s %s" % (d, it["title"])
                if sel:
                    cc.put(y, x, line[:w].ljust(w), A("sel"))
                else:
                    cc.put(y, x, line[:w], A("norm"))
                    cc.put(y, x + 1, d, A("dim"))
            self.ilv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))
        else:
            c.put(0, 0, (" %s" % (self.feed["title"] if self.feed else "")).ljust(c.w), A("bar"))
            c.right(0, " b back  n/p next/prev  o open ", A("bar"))
            self._h = max(1, c.h - 1)
            if self.doc:
                self.doc.draw(self, c, 1, 1, c.h - 1, c.w - 1)


# =========================================================================== Wiki
WIKI_API = "https://en.wikipedia.org/w/api.php?action=opensearch&limit=20&namespace=0&format=json&search="
WIKI_SEARCH2 = "https://en.wikipedia.org/w/rest.php/v1/search/title?limit=20&q="
WIKI_SUM = "https://en.wikipedia.org/api/rest_v1/page/summary/"
WIKI_UA = "PhotonOS/1.0 (text desktop for Raspberry Pi; Python urllib)"


class Wiki(App):
    name = "Wiki"
    icon = (" ▄W▄ ", " ▀▀▀ ")
    cat = "Network"
    desc = "Search and read Wikipedia"
    interval = 1.0
    hints = (("s", "Search"), ("Enter", "Read"), ("o", "Full article"), ("b", "Back"), ("x", "Random"))

    def __init__(self, os_):
        super().__init__(os_)
        self.query = ""
        self.lv = ListView()
        self.view = 0
        self.doc = None
        self.page = None
        self.loading = None
        self.err = None
        self._res = None
        self._new = False
        self._h = 10

    def _get_json(self, url):
        _, _, _, data, _ = fetch(url, 12, limit=1024 * 1024, accept="application/json", ua=WIKI_UA)
        return json.loads(data.decode("utf-8", "replace"))

    def search(self, q):
        self.loading = "Searching for %s..." % q
        self.err = None
        try:
            try:
                js = self._get_json(WIKI_API + urllib.parse.quote(q))
                titles = js[1] if len(js) > 1 else []
                descs = js[2] if len(js) > 2 else []
                res = [(t, descs[i] if i < len(descs) else "") for i, t in enumerate(titles)]
            except urllib.error.HTTPError:
                js = self._get_json(WIKI_SEARCH2 + urllib.parse.quote(q))  # newer REST search
                res = [(p.get("title", ""), p.get("description") or "") for p in js.get("pages", [])]
            self._res = ("search", res)
        except urllib.error.HTTPError as e:
            try:  # search refused (e.g. rate limited): try the query as an article title
                self._res = ("page", self._get_json(WIKI_SUM + urllib.parse.quote(q.replace(" ", "_"), safe="")))
            except Exception:
                self._res = ("err", net_error(e))
        except Exception as e:
            self._res = ("err", net_error(e))
        self._new = True

    def summary(self, title, random=False):
        self.loading = "Loading %s..." % ("a random article" if random else title)
        self.err = None
        try:
            if random:
                url = "https://en.wikipedia.org/api/rest_v1/page/random/summary"
            else:
                url = WIKI_SUM + urllib.parse.quote(title.replace(" ", "_"), safe="")
            self._res = ("page", self._get_json(url))
        except urllib.error.HTTPError as e:
            self._res = ("err", "Article not found" if e.code == 404 else net_error(e))
        except Exception as e:
            self._res = ("err", net_error(e))
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            self.loading = None
            kind, val = self._res
            if kind == "err":
                self.err = val
            elif kind == "search":
                self.lv.set(val, keep=False)
                self.view = 0
                if not val:
                    self.err = "No articles found for '%s'" % self.query
            else:
                self.page = val
                blocks = [("h1", val.get("title", "?"), 0)]
                if val.get("description"):
                    blocks.append(("dim", val["description"], 0))
                if val.get("type") == "disambiguation":
                    blocks.append(("quote", "This title can mean several things - press o to see them all.", 0))
                for para in (val.get("extract") or "No summary available.").split("\n"):
                    if para.strip():
                        blocks.append(("p", para, 0))
                blocks.append(("hr", "", 0))
                blocks.append(("dim", "Press o to read the full article in the Browser, b to go back.", 0))
                self.doc = TextDoc(blocks)
                self.view = 1
            return True

    def ask(self):
        q = self.os.prompt("Search Wikipedia", self.query, hint="e.g. Raspberry Pi")
        if q and q.strip():
            self.query = q.strip()
            bg(self.search, self.query)

    def article_url(self):
        p = self.page or {}
        t = p.get("titles", {}).get("canonical") or (p.get("title") or "").replace(" ", "_")
        return "https://en.wikipedia.org/w/index.php?action=render&title=" + urllib.parse.quote(t, safe="")

    def key(self, k):
        if self.loading:
            return True
        if k in ("s", "/"):
            self.ask()
        elif k == "x":
            bg(self.summary, "", True)
        elif self.view == 1 and (k in ("b", curses.KEY_LEFT) or is_back(k)):
            self.view = 0
        elif k == "o" and self.page:
            self.os.open_app("Browser", url=self.article_url())
        elif self.view == 0 and is_enter(k):
            if self.lv.current:
                bg(self.summary, self.lv.current[0])
            else:
                self.ask()
        elif self.view == 0:
            return self.lv.key(k)
        elif self.doc:
            return self.doc.scroll_key(k, self._h)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        head = " Wikipedia" + (("  -  results for '%s'" % self.query) if self.query and self.view == 0 else "")
        c.put(0, 0, head.ljust(c.w), A("bar"))
        if self.loading:
            c.put(c.h - 1, 0, (" " + self.loading)[: c.w].ljust(c.w), A("barhi"))
        elif self.err:
            c.put(c.h - 1, 0, (" " + self.err)[: c.w].ljust(c.w), A("err"))
        if self.view == 1 and self.doc:
            self._h = max(1, c.h - 2)
            self.doc.draw(self, c, 1, 1, c.h - 2, c.w - 1)
            return
        if not self.lv.items:
            c.put(2, 2, "Search the free encyclopedia.", A("acc"))
            c.put(4, 4, "s  search for an article", A("dim"))
            c.put(5, 4, "x  read a random article", A("dim"))
            c.put(6, 4, "o  open the full article in the Browser", A("dim"))
            return

        def row(cc, y, x, w, it, sel):
            line = " %-34s %s" % (it[0][:34], it[1])
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
            else:
                cc.put(y, x, line[:w], A("norm"))
                cc.put(y, x + 1, it[0][:34], A("acc"))
        self.lv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))


APPS = [Ports, RemoteAccess, Browser, News, Wiki]
