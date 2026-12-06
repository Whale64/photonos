"""More system apps: Cron, Users, Cleaner, Boot Time, Hardware, Audio, Benchmark, Bluetooth."""
import curses
import glob
import multiprocessing
import os
import re
import shutil
import subprocess
import time

from ..core import (GL, App, ListView, data_path, draw_big, fmt_bytes, is_enter, load_json,
                    save_json)
from ..sysinfo import have, read, run
from .system import FilterMixin, bg


# --------------------------------------------------------------------------- helpers
def draw_tabs(app, c, y, names, cur, setter):
    """Draw a row of clickable tabs; setter(i) is called on click."""
    A = app.A
    c.put(y, 0, " " * c.w, A("bar"))
    x = 1
    for i, n in enumerate(names):
        lab = " %s " % n
        c.put(y, x, lab, A("sel") if i == cur else A("bar"))
        c.hit(y, x, 1, len(lab), ("call", lambda i=i: setter(i)))
        x += len(lab) + 1


def dir_size(path, limit_s=20.0):
    """Total size of files under path (no symlinks). Never raises."""
    total = 0
    t0 = time.time()
    if not os.path.isdir(path):
        return 0
    for root, dirs, files in os.walk(path, onerror=lambda e: None):
        for fn in files:
            try:
                st = os.lstat(os.path.join(root, fn))
                total += st.st_blocks * 512 if st.st_blocks else st.st_size
            except OSError:
                pass
        if time.time() - t0 > limit_s:
            break
    return total


def text_rows(c, y, x, w, text, attr, maxrows=99):
    """Very small word wrapper for short help text. Returns rows used."""
    words = text.split()
    line, n = "", 0
    for wd in words:
        if line and len(line) + 1 + len(wd) > w:
            if n < maxrows:
                c.put(y + n, x, line, attr)
            n += 1
            line = wd
        else:
            line = (line + " " + wd) if line else wd
    if line:
        if n < maxrows:
            c.put(y + n, x, line, attr)
        n += 1
    return n


def row_line(c, y, x, w, line, sel, A, role="norm"):
    if sel:
        c.put(y, x, line[:w].ljust(w), A("sel"))
    else:
        c.put(y, x, line[:w], A(role))


# =========================================================================== Cron
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
NAMES = set(d[:3].lower() for d in DAYS) | set(m[:3].lower() for m in MONTHS if m)
SPECIAL = {"@reboot": "when the Pi starts up", "@hourly": "every hour, on the hour",
           "@daily": "every day at midnight", "@midnight": "every day at midnight",
           "@weekly": "every Sunday at midnight", "@monthly": "on the 1st of every month at midnight",
           "@yearly": "every 1st of January at midnight", "@annually": "every 1st of January at midnight"}
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s*=")
# example lines in the comment header Debian's `crontab -e` writes: not real (switched-off) jobs
CRON_TEMPLATE_EXAMPLES = {"0 5 * * 1 tar -zcf /var/backups/home.tgz /home/"}


def cron_escape(cmd):
    """cron turns an unescaped % into a newline (the rest goes to stdin): escape the ones that aren't."""
    return re.sub(r"(?<!\\)%", r"\\%", cmd)


def _field_ok(p):
    if re.fullmatch(r"[0-9*/,\-]+", p):
        return True
    toks = re.split(r"[,\-]", p.lower())
    return all(t in NAMES for t in toks) and bool(toks)


def parse_cron_line(line):
    """Return dict(kind=job|env|comment|blank, enabled, sched, cmd)."""
    s = line.strip()
    if not s:
        return dict(kind="blank")
    body, enabled = s, True
    if s.startswith("#"):
        body, enabled = s.lstrip("#").strip(), False
        if " ".join(body.split()) in CRON_TEMPLATE_EXAMPLES:
            return dict(kind="comment", enabled=False, sched="", cmd=s)
    if body.startswith("@"):
        parts = body.split(None, 1)
        if parts[0].lower() in SPECIAL and len(parts) == 2:
            return dict(kind="job", enabled=enabled, sched=parts[0], cmd=parts[1])
    else:
        parts = body.split(None, 5)
        if len(parts) == 6 and all(_field_ok(p) for p in parts[:5]):
            return dict(kind="job", enabled=enabled, sched=" ".join(parts[:5]), cmd=parts[5])
    if enabled and ENV_RE.match(s):
        return dict(kind="env", enabled=True, sched="", cmd=s)
    return dict(kind="comment", enabled=False, sched="", cmd=s)


def _names(field, table, offset=0):
    out = []
    for part in field.split(","):
        if "-" in part and "/" not in part:
            a, _, b = part.partition("-")
            out.append("%s to %s" % (_name1(a, table, offset), _name1(b, table, offset)))
        else:
            out.append(_name1(part, table, offset))
    return ", ".join(out)


def _name1(v, table, offset):
    if v.isdigit():
        i = int(v) % len(table) if table is DAYS else int(v)
        if 0 <= i < len(table) and table[i]:
            return table[i]
        return v
    for t in table:
        if t and t[:3].lower() == v.lower():
            return t
    return v


def describe_cron(sched):
    """Plain-English version of a cron schedule."""
    s = sched.strip()
    if s.startswith("@"):
        return SPECIAL.get(s.lower(), s)
    f = s.split()
    if len(f) != 5:
        return "invalid schedule"
    mi, hr, dom, mon, dow = f
    num = str.isdigit
    timed = False
    if mi == "*" and hr == "*":
        t = "every minute"
    elif mi.startswith("*/") and hr == "*":
        t = "every %s minutes" % mi[2:]
    elif num(mi) and hr == "*":
        t = "every hour, on the hour" if int(mi) == 0 else "every hour at %d minutes past" % int(mi)
    elif num(mi) and hr.startswith("*/"):
        t = "every %s hours at :%02d" % (hr[2:], int(mi))
    elif num(mi) and num(hr):
        t, timed = "at %02d:%02d" % (int(hr), int(mi)), True
    elif num(mi) and all(num(h) for h in hr.split(",")):
        t, timed = "at " + ", ".join("%02d:%02d" % (int(h), int(mi)) for h in hr.split(",")), True
    elif mi.startswith("*/") and num(hr):
        t = "every %s minutes during hour %s" % (mi[2:], hr)
    else:
        t = "at minute %s of hour %s" % (mi, hr)
    days = []
    if dom != "*":
        days.append("on day %s of the month" % dom)
    if mon != "*":
        days.append("in " + _names(mon, MONTHS))
    if dow != "*":
        d = dow.lower()
        if d in ("1-5", "mon-fri"):
            days.append("on weekdays")
        elif d in ("0,6", "6,0", "6-7", "sat,sun", "sun,sat", "6,7"):
            days.append("on weekends")
        else:
            days.append(("every " if num(dow) else "on ") + _names(dow, DAYS))
    if not days and timed:
        return "every day " + t
    return (t + " " + " ".join(days)).strip()


class Cron(App):
    name = "Cron"
    icon = (" ___ ", "(_|-)")
    cat = "System"
    desc = "Schedule commands to run automatically"
    interval = 1.0
    hints = (("a", "Add"), ("Enter", "Details"), ("e", "Edit"), ("Space", "On/Off"), ("d", "Delete"), ("r", "Reload"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.lines = []
        self.loading = True
        self.err = None
        self.avail = have("crontab")
        self._new = False
        if self.avail:
            bg(self.load)
        else:
            self.loading = False

    def load(self):
        rc, out = run(["crontab", "-l"], timeout=5)
        if rc == 0:
            self.lines = out.splitlines()
            self.err = None
        elif "no crontab" in out.lower():
            self.lines = []
            self.err = None
        else:
            self.lines = []
            self.err = out.strip()[:100] or "crontab -l failed"
        self.loading = False
        self._new = True

    def rebuild(self):
        items = []
        for i, l in enumerate(self.lines):
            p = parse_cron_line(l)
            if p["kind"] in ("job", "env"):
                p["idx"] = i
                items.append(p)
        self.lv.set(items)

    def tick(self):
        if self._new:
            self._new = False
            self.rebuild()
            return True

    def save(self, lines, msg):
        text = "\n".join(lines).rstrip("\n") + "\n" if lines else ""

        def go():
            try:
                p = subprocess.run(["crontab", "-"], input=text, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, universal_newlines=True, timeout=8)
                ok, out = p.returncode == 0, p.stdout
            except Exception as e:
                ok, out = False, str(e)
            if ok:
                self.toast(msg, "ok")
            else:
                self.toast("crontab rejected it: %s" % out.strip()[:60], "err")
            self.load()
        bg(go)

    @staticmethod
    def _ask_time(os_, title):
        while True:
            t = os_.prompt(title, "03:00", hint="24-hour clock, e.g. 07:30 or 22:00")
            if t is None:
                return None
            m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{1,2}))?\s*", t)
            if m and int(m.group(1)) < 24 and int(m.group(2) or 0) < 60:
                return int(m.group(1)), int(m.group(2) or 0)
            os_.toast("Please type a time like 07:30", "err")

    def add(self):
        opts = ["Every hour", "Every 15 minutes", "Every day at a time...", "Every weekday at a time...",
                "Once a week...", "At reboot (when the Pi starts)", "Custom schedule..."]
        i = self.os.choose("When should it run?", opts)
        if i is None:
            return
        sched = None
        if i == 0:
            sched = "0 * * * *"
        elif i == 1:
            sched = "*/15 * * * *"
        elif i in (2, 3):
            t = self._ask_time(self.os, "Run at what time?")
            if t is None:
                return
            sched = "%d %d * * %s" % (t[1], t[0], "*" if i == 2 else "1-5")
        elif i == 4:
            d = self.os.choose("Which day?", DAYS)
            if d is None:
                return
            t = self._ask_time(self.os, "Run at what time on %s?" % DAYS[d])
            if t is None:
                return
            sched = "%d %d * * %d" % (t[1], t[0], d)
        elif i == 5:
            sched = "@reboot"
        else:
            sched = self.os.prompt("Schedule (5 fields)", "0 * * * *",
                                   hint="minute hour day-of-month month day-of-week")
            if not sched:
                return
            sched = sched.strip()
            if not (sched.lower() in SPECIAL or (len(sched.split()) == 5 and
                                                   all(_field_ok(p) for p in sched.split()))):
                self.toast("That schedule doesn't look right", "err")
                return
        cmd = self.os.prompt("Command to run (%s)" % describe_cron(sched)[:30], "",
                             hint="Use full paths, e.g. /usr/bin/python3 /home/pi/job.py")
        if not cmd or not cmd.strip():
            return
        self.save(self.lines + ["%s %s" % (sched, cron_escape(cmd.strip()))], "Added: runs " + describe_cron(sched))

    def key(self, k):
        if not self.avail:
            return False
        it = self.lv.current
        if k == "a":
            self.add()
        elif k == "r":
            self.loading = True
            bg(self.load)
        elif it and k == " " and it["kind"] == "job":
            lines = list(self.lines)
            if it["enabled"]:
                lines[it["idx"]] = "#" + lines[it["idx"]]
                msg = "Job switched off"
            else:
                lines[it["idx"]] = lines[it["idx"]].strip().lstrip("#").strip()
                msg = "Job switched on"
            self.save(lines, msg)
        elif it and k == "d":
            if self.os.confirm("Delete this line?", danger=True):
                lines = list(self.lines)
                del lines[it["idx"]]
                self.save(lines, "Deleted")
        elif it and k == "e":
            cur = self.lines[it["idx"]]
            new = self.os.prompt("Edit crontab line", cur)
            if new and new.strip() and new != cur:
                new = new.strip()
                p = parse_cron_line(new)
                if p["kind"] == "job" and new.endswith(p["cmd"]):   # cmd is the tail of the line
                    new = new[: len(new) - len(p["cmd"])] + cron_escape(p["cmd"])
                lines = list(self.lines)
                lines[it["idx"]] = new
                self.save(lines, "Saved")
        elif it and is_enter(k):
            if it["kind"] == "job":
                lines = ["When:     " + describe_cron(it["sched"]),
                         "Schedule: " + it["sched"],
                         "Status:   " + ("on" if it["enabled"] else "off (commented out)"),
                         "", "Command:"] + [it["cmd"][i:i + 70] for i in range(0, len(it["cmd"]), 70)]
                lines += ["", "Output is mailed/discarded; add  >> ~/job.log 2>&1  to log it."]
            else:
                lines = ["Environment variable for all jobs below it:", "", it["cmd"]]
            self.os.message("Cron entry", lines)
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        if not self.avail:
            c.put(1, 2, "crontab is not installed.", A("err"))
            c.put(3, 2, "Install it with:  sudo apt install cron", A("norm"))
            c.put(4, 2, "Cron runs commands on a schedule, e.g. a backup every night.", A("dim"))
            return
        c.put(0, 0, (" %-3s %-34s %s" % ("ON", "WHEN", "COMMAND")).ljust(c.w), A("bar"))
        c.right(0, "%d entries " % len(self.lv.items), A("bar"))
        if self.loading:
            c.put(2, 2, "Reading crontab...", A("dim"))
            return
        if self.err:
            c.put(c.h - 1, 1, self.err[: c.w - 2], A("warn"))
        if not self.lv.items:
            c.put(2, 2, "No scheduled jobs yet.", A("norm"))
            c.put(4, 2, "Press 'a' to add one - e.g. run a script every day at 03:00,", A("dim"))
            c.put(5, 2, "or start something automatically when the Pi boots.", A("dim"))
            return

        def row(cc, y, x, w, it, sel):
            if it["kind"] == "env":
                line = " %-3s %-34s %s" % ("var", "(setting)", it["cmd"])
                row_line(cc, y, x, w, line, sel, A, "dim")
                return
            mark = GL.check if it["enabled"] else GL.cross
            line = " %-3s %-34s %s" % (mark, describe_cron(it["sched"])[:34], it["cmd"])
            row_line(cc, y, x, w, line, sel, A, "norm" if it["enabled"] else "dim")
            if not sel:
                cc.put(y, x + 1, mark, A("ok") if it["enabled"] else A("err"))
        self.lv.draw(c, 1, 0, c.h - 2, c.w, row, attr_sb=A("box"))


# =========================================================================== Users
class Users(App, FilterMixin):
    name = "Users"
    icon = (" o o ", "/|\\/|\\")
    cat = "System"
    desc = "User accounts, groups and who is logged in"
    interval = 1.0
    hints = (("Tab", "Section"), ("Enter", "Details"), ("s", "System users"), ("/", "Filter"), ("r", "Refresh"))
    TABS = ["Users", "Groups", "Logged in"]

    def __init__(self, os_):
        super().__init__(os_)
        self.tab = 0
        self.show_sys = False
        self.lv = ListView()
        self.users, self.groups = [], []
        self.who, self.last = [], []
        self._new = False
        self.load_files()
        bg(self.load_sessions)

    def load_files(self):
        users = []
        for l in read("/etc/passwd").splitlines():
            f = l.split(":")
            if len(f) >= 7:
                try:
                    uid, gid = int(f[2]), int(f[3])
                except ValueError:
                    continue
                users.append(dict(name=f[0], uid=uid, gid=gid, gecos=f[4].split(",")[0], home=f[5],
                                  shell=f[6], human=(1000 <= uid < 60000 and not f[6].endswith(("nologin", "false")))))
        users.sort(key=lambda u: (not u["human"], u["uid"]))
        groups = []
        for l in read("/etc/group").splitlines():
            f = l.split(":")
            if len(f) >= 4:
                try:
                    gid = int(f[2])
                except ValueError:
                    continue
                groups.append(dict(name=f[0], gid=gid, members=[m for m in f[3].split(",") if m]))
        groups.sort(key=lambda g: g["gid"])
        self.users, self.groups = users, groups
        self.refilter()

    def load_sessions(self):
        rc, out = run(["who"], timeout=4)
        self.who = [l for l in out.splitlines() if l.strip()] if rc == 0 else []
        self.last = []
        if have("last"):
            rc, out = run(["last", "-n", "25", "-w"], timeout=5)
            if rc == 0:
                self.last = [l for l in out.splitlines() if l.strip() and not l.startswith("wtmp")]
        self._new = True

    def groups_of(self, u):
        out = [g["name"] for g in self.groups if g["gid"] == u["gid"]]
        out += [g["name"] for g in self.groups if u["name"] in g["members"] and g["name"] not in out]
        return out

    def refilter(self):
        f = self.filter_text()
        if self.tab == 0:
            items = [u for u in self.users if (self.show_sys or u["human"] or u["uid"] == 0)
                     and (not f or f in u["name"].lower() or f in u["gecos"].lower())]
        elif self.tab == 1:
            items = [g for g in self.groups if not f or f in g["name"].lower()
                     or any(f in m.lower() for m in g["members"])]
        else:
            items = [("who", l) for l in self.who] + [("last", l) for l in self.last]
            items = [i for i in items if not f or f in i[1].lower()]
        self.lv.set(items)

    def set_tab(self, i):
        self.tab = i
        self.lv.sel = self.lv.top = 0
        self.refilter()

    def tick(self):
        if self._new:
            self._new = False
            self.refilter()
            return True

    def key(self, k):
        if self.filter_key(k):
            return True
        it = self.lv.current
        if k == 9:
            self.set_tab((self.tab + 1) % len(self.TABS))
        elif k == curses.KEY_BTAB:
            self.set_tab((self.tab - 1) % len(self.TABS))
        elif k == "s":
            self.show_sys = not self.show_sys
            self.refilter()
            self.toast("System users " + ("shown" if self.show_sys else "hidden"))
        elif k == "r":
            self.load_files()
            bg(self.load_sessions)
        elif is_enter(k) and it:
            if self.tab == 0:
                u = it
                online = [l for l in self.who if l.split()[:1] == [u["name"]]]
                lines = ["Name:      %s" % u["name"], "Full name: %s" % (u["gecos"] or "-"),
                         "UID/GID:   %d / %d" % (u["uid"], u["gid"]), "Home:      %s" % u["home"],
                         "Shell:     %s" % u["shell"],
                         "Can log in: %s" % ("no" if u["shell"].endswith(("nologin", "false")) else "yes"),
                         "Online:    %s" % ("yes (%d session%s)" % (len(online), "s" if len(online) > 1 else "")
                                            if online else "no"),
                         "", "Groups:"]
                gs = self.groups_of(u)
                line = " "
                for g in gs:
                    if len(line) + len(g) > 60:
                        lines.append(line)
                        line = " "
                    line += g + " "
                lines.append(line)
                if "sudo" in gs:
                    lines += ["", "This user can run admin commands with sudo."]
                self.os.message("User " + u["name"], lines)
            elif self.tab == 1:
                g = it
                lines = ["GID: %d" % g["gid"], ""]
                prim = [u["name"] for u in self.users if u["gid"] == g["gid"]]
                lines.append("Members: " + (", ".join(sorted(set(g["members"] + prim))) or "(none)"))
                self.os.message("Group " + g["name"], lines)
            else:
                self.os.message("Session", [it[1]])
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        draw_tabs(self, c, 0, self.TABS, self.tab, self.set_tab)
        if self.tab == 0:
            c.right(0, "%s system users " % ("with" if self.show_sys else "no"), A("bar"))
            c.put(1, 0, (" %-16s %-6s %-22s %s" % ("USER", "UID", "NAME", "HOME")).ljust(c.w), A("dim"))
            online = set(l.split()[0] for l in self.who if l.split())

            def row(cc, y, x, w, u, sel):
                dot = GL.bullet if u["name"] in online else " "
                line = "%s%-16s %-6d %-22s %s" % (dot, u["name"][:16], u["uid"], u["gecos"][:22], u["home"])
                row_line(cc, y, x, w, line, sel, A, "acc" if u["human"] else "dim")
                if not sel and dot != " ":
                    cc.put(y, x, dot, A("ok"))
        elif self.tab == 1:
            c.put(1, 0, (" %-20s %-7s %s" % ("GROUP", "GID", "MEMBERS")).ljust(c.w), A("dim"))

            def row(cc, y, x, w, g, sel):
                line = " %-20s %-7d %s" % (g["name"][:20], g["gid"], ", ".join(g["members"]))
                row_line(cc, y, x, w, line, sel, A, "norm" if g["members"] else "dim")
        else:
            c.put(1, 0, " Currently logged in (who), then recent logins (last)".ljust(c.w), A("dim"))
            if not self.lv.items:
                c.put(3, 2, "Nobody logged in / no login history available.", A("dim"))

            def row(cc, y, x, w, it, sel):
                row_line(cc, y, x, w, (" %s %s" % (GL.bullet if it[0] == "who" else " ", it[1])), sel, A,
                         "ok" if it[0] == "who" else "norm")
        self.lv.draw(c, 2, 0, c.h - 3, c.w, row, attr_sb=A("box"))
        self.draw_filter(c, c.h - 1)


# =========================================================================== Cleaner
class Cleaner(App):
    name = "Cleaner"
    icon = ("  |  ", " /▒\\ ")
    cat = "System"
    desc = "Free up SD card space: caches, logs, trash"
    interval = 1.0
    hints = (("Enter", "Clean selected"), ("r", "Re-scan"))

    def __init__(self, os_):
        super().__init__(os_)
        home = os.path.expanduser("~")
        self.items = [
            dict(id="apt", label="APT package cache", path="/var/cache/apt/archives",
                 info="Downloaded .deb files; safe to delete", size=None),
            dict(id="auto", label="Unused packages", path=None,
                 info="Packages nothing needs any more (apt autoremove)", size=None),
            dict(id="journal", label="System journal (logs)", path=None,
                 info="Old system logs; vacuum keeps the newest 50 MB", size=None),
            dict(id="cache", label="Your cache (~/.cache)", path=os.path.join(home, ".cache"),
                 info="Thumbnails, pip & app caches; rebuilt when needed", size=None),
            dict(id="trash", label="Trash", path=os.path.join(home, ".local/share/Trash"),
                 info="Files you deleted to the trash", size=None),
            dict(id="tmp", label="Temporary files (/tmp)", path="/tmp",
                 info="Cleared automatically on reboot", size=None),
        ]
        self.lv = ListView(self.items)
        self.scanning = False
        self.busy = None
        self._new = False
        bg(self.scan)

    def scan(self):
        self.scanning = True
        for it in self.items:
            it["size"] = None
            it["note"] = ""
        self._new = True
        for it in self.items:
            try:
                if it["id"] == "auto":
                    if have("apt-get"):
                        rc, out = run(["apt-get", "-s", "autoremove"], timeout=30)
                        n = len([l for l in out.splitlines() if l.startswith("Remv ")])
                        it["size"] = 0
                        it["note"] = "%d package%s" % (n, "" if n == 1 else "s")
                        # apt 2.x: "12.3 MB disk space will be freed"; apt 3 (trixie): "Freed space: 12.3 MB"
                        m = (re.search(r"([\d.,]+)\s*([kMG]B) disk space will be freed", out)
                             or re.search(r"Freed space:\s*([\d.,]+)\s*([kMG]B)", out))
                        if m:
                            mult = {"kB": 1e3, "MB": 1e6, "GB": 1e9}[m.group(2)]
                            it["size"] = int(float(m.group(1).replace(",", "")) * mult)
                    else:
                        it["size"], it["note"] = 0, "apt not found"
                elif it["id"] == "journal":
                    if have("journalctl"):
                        rc, out = run(["journalctl", "--disk-usage"], timeout=10)
                        m = re.search(r"take up ([\d.]+)\s*([KMGT]?)", out)
                        if m:
                            mult = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2)]
                            total = int(float(m.group(1)) * mult)
                            it["note"] = "%s total" % fmt_bytes(total)
                            it["size"] = max(0, total - 50 * 1024 ** 2)
                        else:
                            it["size"], it["note"] = 0, "no journal"
                    else:
                        it["size"], it["note"] = 0, "journalctl not found"
                else:
                    it["size"] = dir_size(it["path"])
            except Exception as e:
                it["size"], it["note"] = 0, "error: %s" % e
            self._new = True
        self.scanning = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def _empty_dir(self, path):
        n = 0
        try:
            entries = list(os.scandir(path))
        except OSError:
            return 0
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    shutil.rmtree(e.path, ignore_errors=True)
                else:
                    os.unlink(e.path)
                n += 1
            except OSError:
                pass
        return n

    def clean(self, it):
        i = it["id"]
        sudo = self.os.sudo
        if i == "tmp":
            self.os.message("Temporary files", ["/tmp is emptied automatically every time the Pi",
                                                "reboots, so there is nothing to do here.",
                                                "", "Files there now: %s" % fmt_bytes(it["size"] or 0)])
            return
        if i == "apt":
            if self.os.confirm("Delete downloaded package files?"):
                self.os.run_external(sudo(["apt-get", "clean"]), pause=True, title="Cleaning APT cache")
        elif i == "auto":
            if self.os.confirm("Remove packages that are no longer needed?"):
                self.os.run_external(sudo(["apt-get", "autoremove"]), pause=True, title="apt autoremove")
        elif i == "journal":
            if self.os.confirm("Shrink system logs to 50 MB?"):
                self.os.run_external(sudo(["journalctl", "--vacuum-size=50M"]), pause=True,
                                     title="Vacuuming the journal")
        elif i in ("cache", "trash"):
            what = "your cache folder" if i == "cache" else "the trash"
            if not self.os.confirm("Permanently empty %s?" % what, danger=True):
                return
            path = it["path"]

            def go():
                self.busy = "Emptying %s..." % what
                self._new = True
                if i == "trash":
                    n = self._empty_dir(os.path.join(path, "files"))
                    self._empty_dir(os.path.join(path, "info"))
                    self._empty_dir(os.path.join(path, "expunged"))
                else:
                    n = self._empty_dir(path)
                self.busy = None
                self.toast("Removed %d item%s" % (n, "" if n == 1 else "s"), "ok")
                self.scan()
            bg(go)
            return
        else:
            return
        bg(self.scan)

    def key(self, k):
        if k == "r" and not self.scanning:
            bg(self.scan)
        elif is_enter(k) and self.lv.current and not self.busy:
            if self.lv.current["size"] is None:
                self.toast("Still measuring...", "warn")
            else:
                self.clean(self.lv.current)
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        total = sum(it["size"] or 0 for it in self.items if it["id"] != "tmp")
        top = max([it["size"] or 0 for it in self.items] + [1])
        p = self.panel(c, 0, 0, 5, c.w, "Reclaimable space", True)
        p.put(0, 0, fmt_bytes(total), A("acc2"))
        p.put(0, len(fmt_bytes(total)) + 1, "can be freed" + (" (still measuring...)" if self.scanning else ""), A("dim"))
        rt, ru = self.sys.disk("/")
        if rt:
            p.put(1, 0, "SD card: %s free of %s" % (fmt_bytes(rt - ru), fmt_bytes(rt)), A("norm"))
            frac = ru / rt
            p.bar(2, 0, max(1, p.w - 8), frac, A("ok" if frac < .7 else "warn" if frac < .9 else "err"), A("box"))
            p.put(2, max(1, p.w - 7), "%5.1f%%" % (frac * 100), A("dim"))
        if self.busy:
            c.put(5, 2, self.busy, A("acc"))

        def row(cc, y, x, w, it, sel):
            sz = "measuring" if it["size"] is None else fmt_bytes(it["size"])
            bw = max(0, min(20, w - 52))
            line = " %-26s %10s  %s" % (it["label"][:26], sz, it.get("note") or "")
            row_line(cc, y, x, w - bw - 1, line, sel, A)
            if bw > 2 and it["size"] is not None:
                cc.bar(y, x + w - bw, bw, (it["size"] or 0) / top, A("acc2"), A("box"))
            cc.put(y + 1, x + 3, it["info"][: max(0, w - 4)], A("dim"))

        q = self.panel(c, 6, 0, c.h - 6, c.w, "What to clean  (Enter on an item)")
        y = 0
        for i, it in enumerate(self.items):
            if y + 1 >= q.h:
                break
            row(q, y, 0, q.w, it, i == self.lv.sel)
            q.hit(y, 0, 2, q.w, ("list", self.lv, i))
            y += 2


# =========================================================================== Boot Time
BOOT_TIPS = {
    "NetworkManager-wait-online.service": "Waits for the network. Safe to disable if nothing needs "
                                           "the network at boot: sudo systemctl disable NetworkManager-wait-online",
    "systemd-networkd-wait-online.service": "Waits for the network; disable if not needed at boot.",
    "apt-daily.service": "Daily package list download; runs in the background, usually harmless.",
    "apt-daily-upgrade.service": "Automatic upgrades; runs in the background.",
    "man-db.service": "Rebuilds the manual page index; harmless background job.",
    "cloud-init.service": "cloud-init configures first boot. If you don't need it: sudo apt purge cloud-init",
    "cloud-init-local.service": "cloud-init (see above); can be removed after first setup.",
    "cloud-config.service": "cloud-init (see above).",
    "cloud-final.service": "cloud-init (see above).",
    "dphys-swapfile.service": "Sets up the swap file; slow SD cards make this take a while.",
    "rpi-eeprom-update.service": "Checks firmware; Pi 4/5 only - harmless on a Pi 3.",
    "keyboard-setup.service": "Loads the console keymap; often slow on first boots.",
    "e2scrub_reap.service": "Filesystem check cleanup; can be disabled: sudo systemctl disable e2scrub_reap",
    "ModemManager.service": "Only needed for mobile modems: sudo systemctl disable ModemManager",
    "bluetooth.service": "Disable if you never use Bluetooth: sudo systemctl disable bluetooth hciuart",
    "hciuart.service": "Bluetooth UART; disable together with bluetooth if unused.",
    "avahi-daemon.service": "Makes raspberrypi.local work on your network - keep it if you use that.",
    "triggerhappy.service": "Hotkey daemon; disable if unused: sudo systemctl disable triggerhappy",
}


def parse_systemd_time(s):
    """'1min 2.345s' / '345ms' / '1h 2min' -> seconds (float)."""
    total = 0.0
    for num, unit in re.findall(r"([\d.]+)\s*(h|min|ms|us|µs|s)", s):
        v = float(num)
        total += v * {"h": 3600, "min": 60, "s": 1, "ms": 0.001, "us": 1e-6, "µs": 1e-6}[unit]
    return total


class BootTime(App):
    name = "Boot Time"
    icon = ("BOOT", "▓▓▒░")
    cat = "System"
    desc = "What makes your Pi slow to start up"
    interval = 1.0
    hints = (("Enter", "Tip"), ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.summary = ""
        self.err = None
        self.loading = True
        self._new = False
        bg(self.load)

    def load(self):
        self.loading = True
        if not have("systemd-analyze"):
            self.err = "systemd-analyze is not available on this system."
            self.loading = False
            self._new = True
            return
        rc, out = run(["systemd-analyze", "--no-pager"], timeout=15)
        if rc != 0:
            self.err = out.strip().splitlines()[0][:120] if out.strip() else "systemd-analyze failed"
            self.summary = ""
        else:
            self.err = None
            self.summary = " ".join(l.strip() for l in out.splitlines() if l.strip() and "graphical" not in l
                                    and "multi-user" not in l) or out.strip()
            m = re.search(r"(multi-user|graphical)\.target reached after (.+?) in userspace", out)
            if m:
                self.summary += "  |  ready after " + m.group(2)
        units = []
        if rc == 0:
            rc2, out2 = run(["systemd-analyze", "blame", "--no-pager"], timeout=20)
            if rc2 == 0:
                for line in out2.splitlines():
                    m = re.match(r"\s*((?:[\d.]+\s*(?:h|min|ms|us|µs|s)\s*)+)\s+(\S+)", line)
                    if m:
                        units.append((parse_systemd_time(m.group(1)), m.group(1).strip(), m.group(2)))
        units.sort(key=lambda u: -u[0])
        self.lv.set(units)
        self.loading = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def key(self, k):
        if k == "r":
            bg(self.load)
            return True
        u = self.lv.current
        if is_enter(k) and u:
            tip = BOOT_TIPS.get(u[2])
            lines = ["%s took %s." % (u[2], u[1]), ""]
            if tip:
                lines += [tip[i:i + 64] for i in range(0, len(tip), 64)]
            else:
                lines += ["No specific tip for this unit.", "",
                          "Units that only start on demand or run in the background",
                          "don't delay your login, even if they look slow here.",
                          "To stop a unit from starting at boot:",
                          "  sudo systemctl disable %s" % u[2]]
            self.os.message("Boot tip", lines)
            return True
        return self.lv.key(k)

    def draw(self, c):
        A = self.A
        if self.loading and not self.lv.items:
            c.put(1, 2, "Asking systemd how long boot took...", A("dim"))
            return
        if self.err:
            c.put(1, 2, "Boot timing is not available.", A("err"))
            c.put(3, 2, self.err[: c.w - 4], A("dim"))
            c.put(5, 2, "This works on a Raspberry Pi OS that booted with systemd.", A("dim"))
            return
        p = self.panel(c, 0, 0, 4, c.w, "Startup", True)
        n = text_rows(p, 0, 0, p.w, self.summary, A("acc"), maxrows=2)
        if n == 0:
            p.put(0, 0, "-", A("dim"))
        c.put(4, 0, (" %-10s %s" % ("TIME", "UNIT  (slowest first, Enter for a tip)")).ljust(c.w), A("bar"))
        top = self.lv.items[0][0] if self.lv.items else 1
        slow = [u for u in self.lv.items[:5] if u[2] in BOOT_TIPS]

        def row(cc, y, x, w, u, sel):
            bw = max(0, min(30, w // 3))
            line = " %-10s %s" % (u[1][:10], u[2])
            row_line(cc, y, x, w - bw - 1, line, sel, A, "warn" if u[0] > 5 else "norm")
            if bw > 2:
                cc.bar(y, x + w - bw, bw, u[0] / (top or 1), A("err" if u[0] > 5 else "acc2"), A("box"))
        h = c.h - 5 - (1 if slow else 0)
        self.lv.draw(c, 5, 0, h, c.w, row, attr_sb=A("box"))
        if slow:
            c.put(c.h - 1, 1, ("Tip: %s - press Enter on it for advice" % slow[0][2])[: c.w - 2], A("warn"))


# =========================================================================== Hardware
class Hardware(App):
    name = "Hardware"
    icon = ("┤▓▓├", "┤▓▓├")
    cat = "System"
    desc = "USB, I2C, SPI, cameras, storage and CPU details"
    interval = 1.0
    hints = (("Tab", "Section"), ("r", "Refresh"))
    TABS = ["USB", "I2C/SPI", "Cameras", "Storage", "CPU"]

    def __init__(self, os_):
        super().__init__(os_)
        self.tab = 0
        self.data = {t: [("Loading...", "dim")] for t in self.TABS}
        self.lv = ListView()
        self._new = False
        bg(self.load)

    def load(self):
        d = {}
        for t, fn in zip(self.TABS, (self._usb, self._buses, self._cams, self._storage, self._cpu)):
            try:
                d[t] = fn()
            except Exception as e:
                d[t] = [("Could not read: %s" % e, "err")]
        self.data = d
        self._new = True

    def _usb(self):
        names = {}
        if have("lsusb"):
            rc, out = run(["lsusb"], timeout=5)
            for l in out.splitlines():
                m = re.search(r"ID ([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s*(.*)", l)
                if m:
                    names[(m.group(1).lower(), m.group(2).lower())] = m.group(3).strip()
        rows = []
        base = "/sys/bus/usb/devices"
        try:
            devs = sorted(d for d in os.listdir(base) if ":" not in d)
        except OSError:
            devs = []
        for d in devs:
            p = os.path.join(base, d)
            vid, pid = read(p + "/idVendor").strip(), read(p + "/idProduct").strip()
            if not vid:
                continue
            man, prod = read(p + "/manufacturer").strip(), read(p + "/product").strip()
            speed = read(p + "/speed").strip()
            nice = names.get((vid.lower(), pid.lower())) or " ".join(x for x in (man, prod) if x) or "Unknown device"
            hub = read(p + "/bDeviceClass").strip() == "09"
            rows.append(("%s %s:%s  %s" % (GL.bullet, vid, pid, nice), "dim" if hub else "acc"))
            extra = []
            if man or prod:
                extra.append(" ".join(x for x in (man, prod) if x))
            if speed:
                extra.append("%s Mb/s" % speed)
            extra.append("bus %s dev %s" % (read(p + "/busnum").strip(), read(p + "/devnum").strip()))
            rows.append(("     " + "  |  ".join(extra), "dim"))
        if not rows:
            rows = [("No USB devices found.", "dim")]
        else:
            rows.insert(0, ("%d USB devices (hubs dimmed)" % (len(rows) // 2), "title"))
        return rows

    def _buses(self):
        rows = [("I2C buses", "title")]
        i2c = sorted(glob.glob("/dev/i2c-*"))
        for dev in i2c:
            n = dev.rsplit("-", 1)[-1]
            nm = read("/sys/class/i2c-adapter/i2c-%s/name" % n).strip()
            rows.append(("  %s %s  %s" % (GL.bullet, dev, nm), "acc"))
        if not i2c:
            rows.append(("  none - enable with: sudo raspi-config -> Interface Options -> I2C", "dim"))
        else:
            rows.append(("  scan for chips with: i2cdetect -y 1  (apt install i2c-tools)", "dim"))
        rows.append(("", "dim"))
        rows.append(("SPI devices", "title"))
        spi = sorted(glob.glob("/dev/spidev*"))
        for dev in spi:
            rows.append(("  %s %s" % (GL.bullet, dev), "acc"))
        if not spi:
            rows.append(("  none - enable with: sudo raspi-config -> Interface Options -> SPI", "dim"))
        rows.append(("", "dim"))
        rows.append(("Serial ports", "title"))
        ser = sorted(glob.glob("/dev/serial*") + glob.glob("/dev/ttyAMA*") + glob.glob("/dev/ttyUSB*")
                     + glob.glob("/dev/ttyACM*"))
        for dev in ser:
            tgt = os.path.realpath(dev)
            rows.append(("  %s %s%s" % (GL.bullet, dev, ("  -> " + tgt) if tgt != dev else ""), "acc"))
        if not ser:
            rows.append(("  none", "dim"))
        gpio = sorted(glob.glob("/dev/gpiochip*"))
        rows.append(("", "dim"))
        rows.append(("GPIO chips: %s" % (", ".join(os.path.basename(g) for g in gpio) or "none"), "norm"))
        return rows

    def _cams(self):
        rows = [("Video devices", "title")]
        vids = sorted(glob.glob("/dev/video*"), key=lambda v: int(re.sub(r"\D", "", v) or 0))
        for v in vids:
            nm = read("/sys/class/video4linux/%s/name" % os.path.basename(v)).strip()
            rows.append(("  %s %-14s %s" % (GL.bullet, v, nm), "acc" if "usb" in nm.lower() or "camera" in nm.lower()
                         or "uvc" in nm.lower() else "norm"))
        if not vids:
            rows.append(("  no /dev/video* devices", "dim"))
        tool = "rpicam-hello" if have("rpicam-hello") else ("libcamera-hello" if have("libcamera-hello") else None)
        rows.append(("", "dim"))
        rows.append(("Camera modules (libcamera)", "title"))
        if tool:
            rc, out = run([tool, "--list-cameras"], timeout=8)
            lines = [l.rstrip() for l in out.splitlines() if l.strip()][:12]
            rows += [("  " + l, "norm") for l in lines] or [("  none detected", "dim")]
        else:
            rows.append(("  rpicam-apps not installed (sudo apt install rpicam-apps)", "dim"))
        rows.append(("", "dim"))
        rows.append(("Note: the Pi's codec/ISP also show up as video devices.", "dim"))
        return rows

    def _storage(self):
        rows = [("Block devices", "title")]
        try:
            devs = sorted(os.listdir("/sys/block"))
        except OSError:
            devs = []
        n = 0
        for d in devs:
            if d.startswith(("loop", "ram", "zram")):
                continue
            base = "/sys/block/" + d
            try:
                size = int(read(base + "/size", "0").strip() or 0) * 512
            except ValueError:
                size = 0
            if size == 0:
                continue
            model = (read(base + "/device/model").strip() or read(base + "/device/name").strip()
                     or ("SD card" if d.startswith("mmcblk") else ""))
            rem = read(base + "/removable").strip() == "1"
            rot = read(base + "/queue/rotational").strip() == "1"
            kind = "SD/eMMC" if d.startswith("mmcblk") else ("HDD" if rot else "SSD/flash")
            rows.append(("  %s %-10s %9s  %-9s %s%s" % (GL.bullet, d, fmt_bytes(size), kind, model,
                                                       "  (removable)" if rem else ""), "acc"))
            n += 1
            try:
                parts = sorted(p for p in os.listdir(base) if p.startswith(d))
            except OSError:
                parts = []
            for p in parts:
                try:
                    ps = int(read("%s/%s/size" % (base, p), "0").strip() or 0) * 512
                except ValueError:
                    ps = 0
                rows.append(("      %-10s %9s" % (p, fmt_bytes(ps)), "dim"))
        if not n:
            rows.append(("  none found", "dim"))
        return rows

    def _cpu(self):
        info = {}
        cores = 0
        for l in read("/proc/cpuinfo").splitlines():
            k, _, v = l.partition(":")
            k, v = k.strip(), v.strip()
            if k == "processor":
                cores += 1
            if k and v and k not in info:
                info[k] = v
        rows = [("Processor", "title")]
        s = self.sys
        if not s.model.isdigit():
            rows.append(("  Board        %s" % s.model, "acc"))
        for k, lab in (("model name", "Model"), ("Hardware", "SoC"), ("CPU part", "CPU part"),
                       ("Revision", "Revision"), ("Serial", "Serial"), ("BogoMIPS", "BogoMIPS")):
            if k in info:
                rows.append(("  %-12s %s" % (lab, info[k]), "norm"))
        rows.append(("  %-12s %d (%s)" % ("Cores", cores or s.ncpu, s.arch), "norm"))
        cf = "/sys/devices/system/cpu/cpu0/cpufreq/"
        mn, mx = read(cf + "cpuinfo_min_freq").strip(), read(cf + "cpuinfo_max_freq").strip()
        if mx.isdigit():
            rows.append(("  %-12s %s - %s MHz (now %s MHz)" % ("Frequency", int(mn or 0) // 1000, int(mx) // 1000,
                                                            s.freq or "?"), "norm"))
        gov = read(cf + "scaling_governor").strip()
        if gov:
            rows.append(("  %-12s %s" % ("Governor", gov), "norm"))
        if s.temp is not None:
            rows.append(("  %-12s %.1f C" % ("Temperature", s.temp), "norm"))
        rows.append(("  %-12s %s" % ("Memory", fmt_bytes(s.mem_total)), "norm"))
        rows.append(("  %-12s %s" % ("Kernel", s.kernel), "norm"))
        feats = info.get("Features") or info.get("flags") or ""
        if feats:
            rows.append(("", "dim"))
            rows.append(("CPU features", "title"))
            line = "  "
            for f in feats.split():
                if len(line) + len(f) > 70:
                    rows.append((line, "dim"))
                    line = "  "
                line += f + " "
            rows.append((line, "dim"))
        return rows

    def set_tab(self, i):
        self.tab = i
        self.lv.sel = self.lv.top = 0

    def tick(self):
        if self._new:
            self._new = False
            return True

    def key(self, k):
        if k == 9:
            self.set_tab((self.tab + 1) % len(self.TABS))
        elif k == curses.KEY_BTAB:
            self.set_tab((self.tab - 1) % len(self.TABS))
        elif k == "r":
            self.toast("Refreshing hardware list...")
            bg(self.load)
        elif k in ("1", "2", "3", "4", "5"):
            self.set_tab(int(k) - 1)
        elif k in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE, curses.KEY_NPAGE):
            h = getattr(self, "_h", 10)
            n = len(self.lv.items)
            step = {curses.KEY_UP: -1, curses.KEY_DOWN: 1, curses.KEY_PPAGE: -h, curses.KEY_NPAGE: h}[k]
            self.lv.top = max(0, min(max(0, n - h), self.lv.top + step))
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        draw_tabs(self, c, 0, self.TABS, self.tab, self.set_tab)
        rows = self.data.get(self.TABS[self.tab], [])
        self.lv.items = rows
        h = max(1, c.h - 1)
        self._h = h
        top = max(0, min(self.lv.top, max(0, len(rows) - h)))
        self.lv.top = top
        for i in range(h):
            if top + i >= len(rows):
                break
            text, role = rows[top + i]
            c.put(1 + i, 1, text[: c.w - 2], A(role))
        if len(rows) > h:
            c.right(0, "%d-%d of %d " % (top + 1, min(len(rows), top + h), len(rows)), A("bar"))


# =========================================================================== Audio
class Audio(App):
    name = "Audio"
    icon = (" ▄█ )", " ▀█ )")
    cat = "System"
    desc = "Volume, mute and a speaker test (ALSA)"
    interval = 1.0
    hints = (("Left/Right", "Volume"), ("m", "Mute"), ("t", "Speaker test"), ("c", "Sound card"), ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.cards = []
        self.card = 0
        self.loading = True
        self.err = None
        self._new = False
        self.avail = have("amixer")
        bg(self.load)

    def _cards(self):
        cards = []
        for l in read("/proc/asound/cards").splitlines():
            m = re.match(r"\s*(\d+)\s+\[(\S+)\s*\]:\s*(.*)", l)
            if m:
                cards.append((int(m.group(1)), m.group(3).split(" - ")[-1].strip() or m.group(2)))
        return cards

    def _parse(self, out):
        vol = re.findall(r"\[(\d+)%\]", out)
        sw = re.findall(r"\[(on|off)\]", out)
        db = re.findall(r"\[(-?[\d.]+dB)\]", out)
        return (int(vol[0]) if vol else None, (sw[0] == "on") if sw else None, db[0] if db else "")

    def load(self):
        self.cards = self._cards()
        if not self.avail:
            self.loading = False
            self._new = True
            return
        cn = ["-c", str(self.card)] if self.cards else []
        rc, out = run(["amixer"] + cn + ["scontrols"], timeout=4)
        ctrls = []
        if rc == 0:
            for l in out.splitlines():
                m = re.search(r"'(.+)',(\d+)", l)
                if not m:
                    continue
                nm = m.group(1) if m.group(2) == "0" else "%s,%s" % (m.group(1), m.group(2))
                rc2, o2 = run(["amixer"] + cn + ["-M", "sget", nm], timeout=3)
                if rc2 != 0:
                    rc2, o2 = run(["amixer"] + cn + ["sget", nm], timeout=3)
                vol, on, db = self._parse(o2)
                if vol is None and on is None:
                    continue
                ctrls.append(dict(name=nm, vol=vol, on=on, db=db))
            self.err = None
        else:
            self.err = out.strip()[:100] or "amixer failed"
        self.lv.set(ctrls)
        self.loading = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def _set(self, ctl, arg):
        cn = ["-c", str(self.card)] if self.cards else []

        def go():
            rc, out = run(["amixer"] + cn + ["-M", "sset", ctl["name"], arg], timeout=3)
            if rc != 0:
                rc, out = run(["amixer"] + cn + ["sset", ctl["name"], arg], timeout=3)
            if rc == 0:
                vol, on, db = self._parse(out)
                if vol is not None:
                    ctl["vol"] = vol
                if on is not None:
                    ctl["on"] = on
                ctl["db"] = db
            else:
                self.toast(out.strip()[:60] or "amixer failed", "err")
            self._new = True
        bg(go)

    def key(self, k):
        if k == "r":
            self.loading = True
            bg(self.load)
            return True
        if k == "c" and self.cards:
            idx = self.os.choose("Sound card", ["%d: %s" % cd for cd in self.cards])
            if idx is not None:
                self.card = self.cards[idx][0]
                self.loading = True
                bg(self.load)
            return True
        if k == "t":
            if not have("speaker-test"):
                self.toast("speaker-test not found (sudo apt install alsa-utils)", "err")
                return True
            cmd = ["speaker-test", "-t", "wav", "-c", "2", "-l", "1"]
            if self.cards:
                cmd += ["-D", "plughw:%d" % self.card]
            self.os.run_external(cmd, pause=True, title="Speaker test: you should hear 'Front left', 'Front right'")
            return True
        ctl = self.lv.current
        if ctl and k in (curses.KEY_LEFT, curses.KEY_RIGHT, "+", "-", "h", "l"):
            if ctl["vol"] is None:
                return True
            step = 5 if k in (curses.KEY_RIGHT, "+", "l") else -5
            ctl["vol"] = max(0, min(100, ctl["vol"] + step))
            self._set(ctl, "%d%%" % ctl["vol"])
            return True
        if ctl and k == "m":
            if ctl["on"] is None:
                self.toast("This control has no mute switch", "warn")
            else:
                ctl["on"] = not ctl["on"]
                self._set(ctl, "unmute" if ctl["on"] else "mute")
            return True
        return self.lv.key(k)

    def draw(self, c):
        A = self.A
        if not self.avail or (not self.loading and not self.cards and not self.lv.items):
            c.put(1, 2, "No sound card found." if self.avail else "ALSA tools (amixer) are not installed.", A("err"))
            tips = ["Install the tools:   sudo apt install alsa-utils",
                    "Enable audio:        add  dtparam=audio=on  to /boot/firmware/config.txt",
                    "HDMI audio needs a monitor/TV with speakers connected at boot.",
                    "USB sound cards and DACs are detected automatically."]
            for i, t in enumerate(tips):
                c.put(3 + i, 2, t, A("dim"))
            return
        cardname = dict(self.cards).get(self.card, "default")
        c.put(0, 0, (" Card %d: %s" % (self.card, cardname)).ljust(c.w), A("bar"))
        if self.loading:
            c.put(2, 2, "Reading mixer...", A("dim"))
            return
        if self.err:
            c.put(2, 2, self.err[: c.w - 4], A("warn"))
        if not self.lv.items:
            c.put(2, 2, "This card has no volume controls. Press c to pick another card.", A("dim"))
            return
        lw = min(30, max(14, c.w // 3))

        def row(cc, y, x, w, ctl, sel):
            vol = "--" if ctl["vol"] is None else "%3d%%" % ctl["vol"]
            mute = "" if ctl["on"] is None else ("" if ctl["on"] else " muted")
            nw = max(4, w - 8)
            row_line(cc, y, x, w, " %-*s %s%s" % (nw, ctl["name"][:nw], vol, mute), sel, A,
                     "dim" if ctl["on"] is False else "norm")
        self.lv.draw(c, 1, 0, c.h - 1, lw, row, attr_sb=A("box"))
        ctl = self.lv.current
        if not ctl:
            return
        p = self.panel(c, 1, lw + 1, c.h - 1, c.w - lw - 1, ctl["name"], True)
        muted = ctl["on"] is False
        if ctl["vol"] is not None:
            txt = "%d" % ctl["vol"]
            role = "dim" if muted else "acc"
            if p.h >= 12 and p.w >= 20:
                draw_big(p, 1, 1, txt, A(role), scale=2)
                p.put(6, 1, "percent" + ("  (MUTED)" if muted else ""), A("err" if muted else "dim"))
                by = 8
            else:
                p.put(0, 0, "%s%%%s" % (txt, " MUTED" if muted else ""), A(role))
                by = 2
            for r in range(min(2, max(0, p.h - by - 2))):
                p.bar(by + r, 0, p.w, ctl["vol"] / 100.0, A("dim" if muted else "ok"), A("box"))
            if ctl["db"]:
                p.put(min(p.h - 2, by + 3), 0, ctl["db"], A("dim"))
        else:
            p.put(0, 0, "Switch only: %s" % ("on" if ctl["on"] else "off"), A("norm"))
        p.put(p.h - 1, 0, "Left/Right volume  m mute  t test"[: p.w], A("dim"))


# =========================================================================== Benchmark
REF_PI3 = {"single": 95000.0, "multi": 350000.0, "mem": 600.0, "write": 12.0, "read": 22.0}
BENCH_LABELS = [("single", "CPU single-core", "num/s"), ("multi", "CPU multi-core", "num/s"),
                ("mem", "Memory copy", "MB/s"), ("write", "SD card write", "MB/s"), ("read", "SD card read", "MB/s")]
PRIME_CHUNK = 50000
PRIME_CHUNKS = 8


def _count_primes(rng):
    a, b = rng
    n = 0
    for i in range(a, b):
        if i < 2:
            continue
        if i % 2 == 0:
            n += i == 2
            continue
        j, p = 3, 1
        while j * j <= i:
            if i % j == 0:
                p = 0
                break
            j += 2
        n += p
    return n


class Benchmark(App):
    name = "Benchmark"
    icon = (" ▒▓█", "▓███")
    cat = "System"
    desc = "Test CPU, memory and SD card speed"
    interval = 1.0
    hints = (("Enter", "Run"), ("x", "Stop"), ("c", "Clear history"))

    def __init__(self, os_):
        super().__init__(os_)
        self.history = load_json("benchmark.json", [])
        if not isinstance(self.history, list):
            self.history = []
        self.res = dict(self.history[-1]) if self.history else {}
        self.running = False
        self.stage = ""
        self.prog = 0.0
        self.stop = False
        self._new = False

    def on_close(self):
        self.stop = True

    def _p(self, stage, frac):
        self.stage, self.prog = stage, frac
        self._new = True

    def bench(self):
        self.running = True
        self.stop = False
        res = {"t": time.strftime("%Y-%m-%d %H:%M")}
        self.res = res
        try:
            # 1. single core
            t0 = time.time()
            for i in range(PRIME_CHUNKS):
                if self.stop:
                    raise KeyboardInterrupt
                _count_primes((i * PRIME_CHUNK, (i + 1) * PRIME_CHUNK))
                self._p("CPU single-core", 0.25 * (i + 1) / PRIME_CHUNKS)
            res["single"] = PRIME_CHUNK * PRIME_CHUNKS / (time.time() - t0)
            # 2. multi core
            n = os.cpu_count() or 1
            self._p("CPU multi-core (%d cores)" % n, 0.26)
            jobs = [(i * PRIME_CHUNK, (i + 1) * PRIME_CHUNK) for i in range(PRIME_CHUNKS)] * n
            t0 = time.time()
            try:
                ctx = multiprocessing.get_context("fork")
                with ctx.Pool(n) as pool:
                    done = 0
                    for _ in pool.imap_unordered(_count_primes, jobs):
                        done += 1
                        if self.stop:
                            pool.terminate()
                            raise KeyboardInterrupt
                        self._p("CPU multi-core (%d cores)" % n, 0.25 + 0.25 * done / len(jobs))
                res["multi"] = PRIME_CHUNK * len(jobs) / (time.time() - t0)
            except (OSError, ValueError, ImportError):
                res["multi"] = res["single"]
            # 3. memory
            self._p("Memory", 0.5)
            buf = bytearray(16 * 1024 * 1024)
            t0 = time.time()
            moved = 0
            while time.time() - t0 < 2.0:
                if self.stop:
                    raise KeyboardInterrupt
                b2 = bytes(buf)
                moved += len(b2)
                del b2
                self._p("Memory", 0.5 + 0.1 * min(1.0, (time.time() - t0) / 2.0))
            res["mem"] = moved / (time.time() - t0) / 1e6
            del buf
            # 4. SD card
            path = data_path("bench.tmp")
            size_mb = 64
            chunk = os.urandom(1024 * 1024)
            try:
                t0 = time.time()
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                try:
                    for i in range(size_mb):
                        if self.stop:
                            raise KeyboardInterrupt
                        os.write(fd, chunk)
                        if i % 4 == 3:
                            self._p("SD card write", 0.6 + 0.2 * (i + 1) / size_mb)
                    os.fsync(fd)
                finally:
                    os.close(fd)
                res["write"] = size_mb / (time.time() - t0)
                fd = os.open(path, os.O_RDONLY)
                try:
                    if hasattr(os, "posix_fadvise"):
                        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)  # read from card, not cache
                    t0 = time.time()
                    got = 0
                    while True:
                        if self.stop:
                            raise KeyboardInterrupt
                        b = os.read(fd, 1024 * 1024)
                        if not b:
                            break
                        got += len(b)
                        if (got >> 20) % 4 == 0:
                            self._p("SD card read", 0.8 + 0.2 * got / (size_mb << 20))
                    res["read"] = got / 1048576.0 / max(1e-6, time.time() - t0)
                finally:
                    os.close(fd)
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            self.history.append(res)
            self.history = self.history[-20:]
            save_json("benchmark.json", self.history)
            self.toast("Benchmark finished", "ok")
        except KeyboardInterrupt:
            self.toast("Benchmark stopped", "warn")
        except Exception as e:
            self.toast("Benchmark failed: %s" % e, "err")
        self.running = False
        self._p("", 1.0)

    def tick(self):
        if self._new:
            self._new = False
            return True

    def key(self, k):
        if is_enter(k) and not self.running:
            bg(self.bench)
        elif k == "x" and self.running:
            self.stop = True
        elif k == "c" and not self.running and self.history:
            if self.os.confirm("Clear benchmark history?"):
                self.history = []
                save_json("benchmark.json", [])
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        p = self.panel(c, 0, 0, 14 if c.h >= 24 else min(c.h, 9), c.w, "Results" + (
            "  " + self.res.get("t", "") if self.res else ""), True)
        if self.running:
            p.put(0, 0, "Running: %s" % self.stage, A("acc"))
            p.bar(1, 0, max(1, p.w - 6), self.prog, A("acc2"), A("box"))
            p.put(1, max(1, p.w - 5), "%3d%%" % int(self.prog * 100), A("dim"))
        elif not self.res:
            p.put(0, 0, "Press Enter to start (takes under a minute on a Pi 3).", A("norm"))
        else:
            p.put(0, 0, "Bars compare with a Raspberry Pi 3 (approx.)  Enter = run again", A("dim"))
        lw, vw = 17, 14
        bw = max(0, p.w - lw - vw - 12)
        step = 2 if p.h >= 12 else 1
        for i, (kk, lab, unit) in enumerate(BENCH_LABELS):
            y = 2 + i * step
            if y >= p.h:
                break
            v = self.res.get(kk)
            p.put(y, 0, lab, A("norm"))
            if v is None:
                p.put(y, lw, "-", A("dim"))
                continue
            p.put(y, lw, ("%.0f %s" % (v, unit)) if v >= 100 else ("%.1f %s" % (v, unit)), A("acc"))
            ratio = v / REF_PI3[kk]
            if bw > 3:
                p.bar(y, lw + vw, bw, min(1.0, ratio / 2.0), A("ok" if ratio >= 1 else "warn"), A("box"))
            p.put(y, lw + vw + bw + 1, "%.1fx Pi3" % ratio, A("dim"))
            if step == 2 and y + 1 < p.h:
                p.put(y + 1, lw, "Pi 3 approx. %g %s" % (REF_PI3[kk], unit), A("dim"))
        y0 = p.h + 2
        if c.h - y0 >= 3:
            q = self.panel(c, y0, 0, c.h - y0, c.w, "History")
            q.put(0, 0, "%-17s %9s %9s %7s %7s %7s" % ("DATE", "single", "multi", "mem", "write", "read"), A("dim"))
            for i, h in enumerate(reversed(self.history[-(q.h - 1):] if q.h > 1 else [])):
                q.put(1 + i, 0, "%-17s %9.0f %9.0f %7.0f %7.1f %7.1f" % (
                    h.get("t", "?"), h.get("single", 0), h.get("multi", 0), h.get("mem", 0),
                    h.get("write", 0), h.get("read", 0)), A("norm"))


# =========================================================================== Bluetooth
class Bluetooth(App):
    name = "Bluetooth"
    icon = ("  |\\ ", "  |/ ")
    cat = "System"
    desc = "Scan, pair and connect Bluetooth devices"
    interval = 1.0
    hints = (("s", "Scan"), ("Enter", "Actions"), ("c", "Connect"), ("d", "Disconnect"), ("p", "Power"), ("r", "Refresh"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lv = ListView()
        self.avail = have("bluetoothctl")
        self.ctrl = {}
        self.busy = None
        self.err = None
        self.loading = self.avail
        self._new = False
        if self.avail:
            bg(self.load)

    def bt(self, *args, **kw):
        return run(["bluetoothctl"] + list(args), timeout=kw.get("timeout", 6))

    def load(self):
        rc, out = self.bt("show")
        ctrl = {}
        if rc != 0 or "No default controller" in out:
            self.err = "No Bluetooth adapter found." if "controller" in out.lower() or rc == 0 else out.strip()[:90]
        else:
            self.err = None
            m = re.search(r"Controller\s+([0-9A-F:]{17})", out)
            ctrl["addr"] = m.group(1) if m else "?"
            for l in out.splitlines():
                k, _, v = l.strip().partition(":")
                if k in ("Name", "Alias", "Powered", "Discoverable", "Pairable", "Discovering"):
                    ctrl[k] = v.strip()
        self.ctrl = ctrl
        devs = []
        if not self.err:
            rc, out = self.bt("devices")
            seen = set()
            for l in out.splitlines():
                m = re.match(r".*Device\s+([0-9A-F:]{17})\s*(.*)", l)
                if m and m.group(1) not in seen:
                    seen.add(m.group(1))
                    devs.append(dict(mac=m.group(1), name=m.group(2) or m.group(1)))
            for d in devs[:40]:
                rc, info = self.bt("info", d["mac"], timeout=4)
                for key in ("Paired", "Connected", "Trusted"):
                    m = re.search(r"%s:\s*(yes|no)" % key, info)
                    d[key.lower()] = bool(m and m.group(1) == "yes")
                m = re.search(r"Icon:\s*(\S+)", info)
                d["icon"] = m.group(1) if m else ""
                m = re.search(r"RSSI:\s*(?:0x\w+\s*\()?(-?\d+)", info)
                d["rssi"] = int(m.group(1)) if m else None
            devs.sort(key=lambda d: (not d.get("connected"), not d.get("paired"), d["name"].lower()))
        self.lv.set(devs)
        self.loading = False
        self._new = True

    def tick(self):
        if self._new:
            self._new = False
            return True

    def do(self, label, args, timeout=20, ok_msg=None):
        if self.busy:
            self.toast("Busy: " + self.busy, "warn")
            return

        def go():
            self.busy = label
            self._new = True
            rc, out = self.bt(*args, timeout=timeout)
            low = out.lower()
            good = rc == 0 and "failed" not in low and "not available" not in low and "error" not in low
            last = [l for l in out.splitlines() if l.strip()]
            self.toast(ok_msg if (good and ok_msg) else (last[-1][:70] if last else label), "ok" if good else "err")
            self.busy = None
            self.load()
        bg(go)

    def key(self, k):
        if not self.avail:
            return False
        d = self.lv.current
        if k == "r":
            self.loading = True
            bg(self.load)
        elif k == "p":
            on = self.ctrl.get("Powered") == "yes"
            self.do("Power " + ("off" if on else "on"), ["power", "off" if on else "on"], 10,
                    "Bluetooth " + ("off" if on else "on"))
        elif k == "s":
            if self.ctrl.get("Powered") != "yes":
                self.toast("Turn Bluetooth on first (p)", "warn")
            else:
                self.do("Scanning for 8 seconds...", ["--timeout", "8", "scan", "on"], 15, "Scan finished")
        elif d and k == "c":
            self.do("Connecting to %s..." % d["name"], ["connect", d["mac"]], 25, "Connected to " + d["name"])
        elif d and k == "d":
            self.do("Disconnecting...", ["disconnect", d["mac"]], 15, "Disconnected")
        elif d and is_enter(k):
            opts = ["Pair (and trust)", "Connect", "Disconnect", "Trust", "Remove / forget", "Details"]
            i = self.os.choose(d["name"][:40], opts)
            if i == 0:
                def go():
                    self.busy = "Pairing with %s..." % d["name"]
                    self._new = True
                    rc, out = self.bt("pair", d["mac"], timeout=30)
                    if rc == 0 and "failed" not in out.lower():
                        self.bt("trust", d["mac"])
                        self.toast("Paired with " + d["name"], "ok")
                    else:
                        lines = [l for l in out.splitlines() if l.strip()]
                        self.toast((lines[-1] if lines else "Pairing failed")[:70], "err")
                    self.busy = None
                    self.load()
                if not self.busy:
                    bg(go)
            elif i == 1:
                self.do("Connecting...", ["connect", d["mac"]], 25, "Connected")
            elif i == 2:
                self.do("Disconnecting...", ["disconnect", d["mac"]], 15, "Disconnected")
            elif i == 3:
                self.do("Trusting...", ["trust", d["mac"]], 8, "Trusted")
            elif i == 4:
                if self.os.confirm("Forget %s?" % d["name"][:30], danger=True):
                    self.do("Removing...", ["remove", d["mac"]], 10, "Removed")
            elif i == 5:
                self.os.message(d["name"], ["Address:   " + d["mac"], "Type:      " + (d.get("icon") or "unknown"),
                                            "Paired:    %s" % ("yes" if d.get("paired") else "no"),
                                            "Trusted:   %s" % ("yes" if d.get("trusted") else "no"),
                                            "Connected: %s" % ("yes" if d.get("connected") else "no"),
                                            "Signal:    %s" % ("%d dBm" % d["rssi"] if d.get("rssi") is not None else "-"),
                                            "", "Tip: pairing needs the device in pairing mode.",
                                            "Devices with a PIN: run bluetoothctl in the Terminal."])
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        if not self.avail:
            c.put(1, 2, "bluetoothctl is not installed.", A("err"))
            c.put(3, 2, "Install Bluetooth support with:  sudo apt install bluez", A("norm"))
            c.put(4, 2, "If it is blocked, unblock it with:  sudo rfkill unblock bluetooth", A("dim"))
            return
        if self.loading and not self.ctrl and not self.err:
            c.put(1, 2, "Talking to the Bluetooth adapter...", A("dim"))
            return
        if self.err:
            c.put(1, 2, self.err, A("err"))
            c.put(3, 2, "Check:  sudo systemctl status bluetooth   and   rfkill list", A("dim"))
            c.put(4, 2, "On a Pi 3, Bluetooth also needs the hciuart service running.", A("dim"))
            return
        on = self.ctrl.get("Powered") == "yes"
        head = " %s  %s  power %s" % (self.ctrl.get("Alias") or self.ctrl.get("Name", "adapter"),
                                      self.ctrl.get("addr", ""), "ON" if on else "OFF")
        c.put(0, 0, head.ljust(c.w), A("bar"))
        if self.busy:
            c.right(0, " %s " % self.busy, A("barhi"))
        c.put(1, 0, (" %-26s %-18s %s" % ("DEVICE", "ADDRESS", "STATUS")).ljust(c.w), A("dim"))
        if not self.lv.items:
            c.put(3, 2, ("No devices yet. Press s to scan (put your device in pairing mode)." if on
                         else "Bluetooth is off. Press p to turn it on."), A("dim"))
            return

        def row(cc, y, x, w, d, sel):
            st = "connected" if d.get("connected") else "paired" if d.get("paired") else "seen"
            line = " %-26s %-18s %s%s" % (d["name"][:26], d["mac"], st,
                                         ("  " + d["icon"]) if d.get("icon") else "")
            row_line(cc, y, x, w, line, sel, A, "ok" if d.get("connected") else "acc" if d.get("paired") else "norm")
        self.lv.draw(c, 2, 0, c.h - 2, c.w, row, attr_sb=A("box"))


APPS = [Cron, Users, Cleaner, BootTime, Hardware, Audio, Benchmark, Bluetooth]
