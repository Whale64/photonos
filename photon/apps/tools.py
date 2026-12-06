"""Productivity apps: Files, Editor, Terminal, Calculator, Converter, Notes, Todo, Calendar,
Clock, Password generator, Music."""
import ast
import calendar
import curses
import datetime
import math
import operator
import os
import random
import secrets
import shutil
import signal
import stat
import string
import subprocess
import time

from ..core import (GL, KEY_ESC, App, LineEdit, ListView, big_width, ctrl, data_path, draw_big,
                    fmt_bytes, is_back, is_char, is_enter, load_json, save_json)
from ..sysinfo import have, run
from .system import FilterMixin, bg

TEXT_EXT = {".txt", ".md", ".py", ".sh", ".conf", ".cfg", ".ini", ".json", ".yaml", ".yml", ".toml",
            ".c", ".h", ".cpp", ".js", ".html", ".css", ".log", ".csv", ".xml", ".service", ".rules", ""}
AUDIO_EXT = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}


def is_text_file(path):
    try:
        with open(path, "rb") as f:
            chunk = f.read(2048)
        return b"\x00" not in chunk
    except OSError:
        return False


# =========================================================================== Files
class Files(App, FilterMixin):
    name = "Files"
    icon = ("┌─┐__", "└───┘")
    cat = "Tools"
    desc = "File manager with preview, copy, move, rename"
    interval = 1.0
    hints = (("Enter", "Open"), ("Bksp", "Up"), ("c/x/p", "Copy/Cut/Paste"), ("r", "Rename"),
             ("d", "Delete"), ("n/N", "New file/dir"), (".", "Hidden"), ("s", "Sort"))
    SORTS = ["name", "size", "time"]

    def __init__(self, os_, path=None):
        super().__init__(os_)
        self.path = os.path.abspath(path or os.path.expanduser("~"))
        self.hidden = False
        self.sort = 0
        self.lv = ListView()
        self.clip = None   # (op, fullpath)
        self.entries = []
        self.load()

    def load(self, select=None):
        try:
            names = os.listdir(self.path)
        except OSError as e:
            self.toast(str(e), "err")
            names = []
        ents = []
        for n in names:
            if not self.hidden and n.startswith("."):
                continue
            full = os.path.join(self.path, n)
            try:
                st = os.stat(full)
                isdir = stat.S_ISDIR(st.st_mode)
                ents.append(dict(name=n, dir=isdir, size=st.st_size, mtime=st.st_mtime, mode=st.st_mode,
                                 link=os.path.islink(full)))
            except OSError:
                ents.append(dict(name=n, dir=False, size=0, mtime=0, mode=0, link=True))
        key = self.SORTS[self.sort]
        if key == "name":
            ents.sort(key=lambda e: (not e["dir"], e["name"].lower()))
        elif key == "size":
            ents.sort(key=lambda e: (not e["dir"], -e["size"]))
        else:
            ents.sort(key=lambda e: (not e["dir"], -e["mtime"]))
        self.entries = ents
        self.refilter()
        if select:
            for i, e in enumerate(self.lv.items):
                if e["name"] == select:
                    self.lv.sel = i

    def refilter(self):
        f = self.filter_text()
        self.lv.set([e for e in self.entries if not f or f in e["name"].lower()])

    def cd(self, path, select=None):
        if os.path.isdir(path) and os.access(path, os.R_OK | os.X_OK):
            self.path = os.path.abspath(path)
            self.lv.sel = self.lv.top = 0
            self.load(select)
        else:
            self.toast("Cannot open " + path, "err")

    def title(self):
        return "Files " + os.path.basename(self.path.rstrip("/"))

    def open_entry(self, e):
        full = os.path.join(self.path, e["name"])
        if e["dir"]:
            self.cd(full)
            return
        ext = os.path.splitext(e["name"])[1].lower()
        if ext in AUDIO_EXT:
            m = self.os.open_app("Music")
            if m:
                m.play_file(full)
            return
        opts = ["Edit in Editor", "View (less)", "Run", "Info"]
        if not is_text_file(full):
            opts = ["Info", "Run", "Edit anyway"]
        ch = self.os.choose(e["name"], opts)
        if ch is None:
            return
        choice = opts[ch]
        if choice.startswith("Edit"):
            self.os.open_app("Editor", path=full)
        elif choice.startswith("View"):
            self.os.run_external(["less", full], pause=False)
        elif choice == "Run":
            cmd = [full] if os.access(full, os.X_OK) else (["bash", full] if ext == ".sh" else ["python3", full] if ext == ".py" else [full])
            self.os.run_external(cmd)
        else:
            self.info(e)

    def info(self, e):
        full = os.path.join(self.path, e["name"])
        self.os.message(e["name"], [
            "Path     " + full, "Type     " + ("directory" if e["dir"] else "file"),
            "Size     %s (%d bytes)" % (fmt_bytes(e["size"]), e["size"]),
            "Mode     " + stat.filemode(e["mode"]),
            "Modified " + time.strftime("%Y-%m-%d %H:%M", time.localtime(e["mtime"])),
            "Symlink  " + ("-> " + os.readlink(full) if os.path.islink(full) else "no")])

    def key(self, k):
        if self.filter_key(k):
            return True
        e = self.lv.current
        full = os.path.join(self.path, e["name"]) if e else None
        if is_enter(k) or k in (curses.KEY_RIGHT, "l"):
            if e:
                if k == curses.KEY_RIGHT or k == "l":
                    if e["dir"]:
                        self.cd(full)
                else:
                    self.open_entry(e)
        elif is_back(k) or k in (curses.KEY_LEFT, "h"):
            old = os.path.basename(self.path)
            self.cd(os.path.dirname(self.path) or "/", select=old)
        elif k == "~":
            self.cd(os.path.expanduser("~"))
        elif k == "g":
            p = self.os.prompt("Go to path", self.path)
            if p:
                self.cd(os.path.expanduser(p))
        elif k == ".":
            self.hidden = not self.hidden
            self.load()
        elif k == "s":
            self.sort = (self.sort + 1) % 3
            self.load()
            self.toast("Sort by " + self.SORTS[self.sort])
        elif k == "i" and e:
            self.info(e)
        elif k in ("c", "x") and e:
            self.clip = ("copy" if k == "c" else "move", full)
            self.toast("%s %s" % ("Copied" if k == "c" else "Cut", e["name"]), "ok")
        elif k == "p" and self.clip:
            op, src = self.clip
            dst = os.path.join(self.path, os.path.basename(src))
            if os.path.lexists(dst):
                base, ext = os.path.splitext(dst)
                n = 1
                while os.path.lexists(dst):         # never paste over an existing file
                    dst = "%s_copy%s%s" % (base, n if n > 1 else "", ext)
                    n += 1
            rs, rd = os.path.realpath(src), os.path.realpath(self.path)
            if os.path.isdir(src) and os.path.commonpath([rs, rd]) == rs:
                self.toast("Can't put a folder inside itself", "warn")
                return True
            try:
                if op == "move":
                    shutil.move(src, dst)
                    self.clip = None
                elif os.path.isdir(src):
                    shutil.copytree(src, dst, symlinks=True)
                else:
                    shutil.copy2(src, dst)
                self.toast("Pasted " + os.path.basename(dst), "ok")
            except Exception as ex:
                self.toast(str(ex)[:60], "err")
            self.load(os.path.basename(dst))
        elif k == "r" and e:
            n = self.os.prompt("Rename", e["name"])
            if n and n != e["name"]:
                if os.path.lexists(os.path.join(self.path, n)):
                    self.toast("%s already exists" % n, "warn")
                    return True
                try:
                    os.rename(full, os.path.join(self.path, n))
                except OSError as ex:
                    self.toast(str(ex), "err")
                self.load(n)
        elif k in ("d", curses.KEY_DC) and e:
            if self.os.confirm("Delete %s%s?" % (e["name"], "/ and everything inside" if e["dir"] else ""), danger=True):
                try:
                    if e["dir"] and not e["link"]:
                        shutil.rmtree(full)
                    else:
                        os.remove(full)
                    self.toast("Deleted " + e["name"], "ok")
                except OSError as ex:
                    self.toast(str(ex)[:60], "err")
                self.load()
        elif k == "n":
            n = self.os.prompt("New file name")
            if n:
                try:
                    open(os.path.join(self.path, n), "a").close()
                except OSError as ex:
                    self.toast(str(ex), "err")
                self.load(n)
        elif k == "N":
            n = self.os.prompt("New folder name")
            if n:
                try:
                    os.makedirs(os.path.join(self.path, n))
                except OSError as ex:
                    self.toast(str(ex), "err")
                self.load(n)
        elif k == "t":
            self.os.run_external("cd %s && exec ${SHELL:-/bin/bash}" % _q(self.path), pause=False, shell=True)
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        c.put(0, 0, (" " + GL.folder + " " + self.path).ljust(c.w), A("bar"))
        info = "%d items  %s%s " % (len(self.lv.items), self.SORTS[self.sort], "  +hidden" if self.hidden else "")
        c.right(0, info, A("bar"))
        lw = c.w if c.w < 80 else c.w * 3 // 5
        lst = c.sub(1, 0, c.h - 2, lw)

        def row(cc, y, x, w, e, sel):
            icon = GL.folder if e["dir"] else GL.file
            name = e["name"] + ("/" if e["dir"] else "") + (" @" if e["link"] else "")
            size = "" if e["dir"] else fmt_bytes(e["size"])
            line = " %s %s" % (icon, name)
            if sel:
                cc.put(y, x, line[: w - 9].ljust(w), A("sel"))
                cc.put(y, x + w - 8, size.rjust(7), A("sel"))
                return
            ext = os.path.splitext(e["name"])[1].lower()
            role = "acc" if e["dir"] else ("acc2" if ext in AUDIO_EXT else "ok" if e["mode"] & 0o111 else "norm")
            cc.put(y, x, line[: w - 9], A(role))
            cc.put(y, x + w - 8, size.rjust(7), A("dim"))
        self.lv.draw(lst, 0, 0, lst.h, lst.w, row, attr_sb=A("box"))
        if not self.lv.items:
            lst.put(1, 2, "(empty)", A("dim"))
        if lw < c.w:
            self.preview(c.sub(1, lw + 1, c.h - 2, c.w - lw - 1))
        if self.clip:
            c.put(c.h - 1, 0, " clip: %s %s " % (self.clip[0], os.path.basename(self.clip[1])), A("inv2"))
        self.draw_filter(c, c.h - 1)

    def preview(self, c):
        A = self.A
        e = self.lv.current
        c.vline(0, 0, c.h, A("box"))
        if not e:
            return
        full = os.path.join(self.path, e["name"])
        p = c.sub(0, 2, c.h, c.w - 2)
        p.put(0, 0, e["name"][: p.w], A("title"))
        p.put(1, 0, "%s  %s" % (stat.filemode(e["mode"]), time.strftime("%Y-%m-%d %H:%M", time.localtime(e["mtime"]))), A("dim"))
        if e["dir"]:
            try:
                items = sorted(os.listdir(full))[: p.h - 3]
            except OSError:
                items = ["(no access)"]
            for i, n in enumerate(items):
                p.put(3 + i, 0, n[: p.w], A("norm"))
        elif e["size"] < 2_000_000 and is_text_file(full):
            try:
                with open(full, errors="replace") as f:
                    for i in range(p.h - 3):
                        line = f.readline()
                        if not line:
                            break
                        p.put(3 + i, 0, line.rstrip("\n").expandtabs(4)[: p.w], A("norm"))
            except OSError:
                pass
        else:
            p.put(3, 0, "binary file, %s" % fmt_bytes(e["size"]), A("dim"))


def _q(s):
    return "'" + s.replace("'", "'\\''") + "'"


# =========================================================================== Editor
class Editor(App):
    name = "Editor"
    icon = ("┌──┐ ", "│==│/")
    cat = "Tools"
    desc = "Text editor with search, undo and line numbers"
    interval = 1.0
    hints = (("^S", "Save"), ("^F", "Find"), ("^N", "Next"), ("^G", "Goto"), ("^K", "Cut line"),
             ("^U", "Paste"), ("^Z", "Undo"))

    def __init__(self, os_, path=None):
        super().__init__(os_)
        self.path = path
        self.lines = [""]
        self.r = self.c = 0
        self.top = self.left = 0
        self.modified = False
        self.undo = []
        self._last_snap = 0
        self.find = ""
        self.clip = []
        self.h = 20
        if path and os.path.exists(path):
            try:
                with open(path, errors="replace") as f:
                    self.lines = f.read().split("\n") or [""]   # tabs kept, so saving doesn't change them
            except OSError as e:
                self.toast(str(e), "err")

    def title(self):
        return "Editor %s%s" % (os.path.basename(self.path) if self.path else "untitled", " *" if self.modified else "")

    def snap(self, force=False):
        now = time.time()
        if force or now - self._last_snap > 1.0:
            self.undo.append((list(self.lines), self.r, self.c))
            self.undo = self.undo[-200:]
        self._last_snap = now
        self.modified = True

    def save(self, as_=False):
        path = self.path
        if not path or as_:
            p = self.os.prompt("Save as", self.path or os.path.expanduser("~/untitled.txt"))
            if not p:
                return
            path = os.path.expanduser(p)
        data = "\n".join(self.lines)
        try:
            with open(path, "w") as f:
                f.write(data)
            self.path = path
            self.modified = False
            self.toast("Saved " + os.path.basename(self.path), "ok")
        except PermissionError:
            if self.os.confirm("Permission denied. Save with sudo?"):
                cmd = ["tee", path] if os.geteuid() == 0 else ["sudo", "tee", path]
                try:
                    p = subprocess.run(cmd, input=data, universal_newlines=True, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.PIPE, timeout=20)
                    if p.returncode == 0:
                        self.path = path
                        self.modified = False
                        self.toast("Saved with sudo", "ok")
                    else:
                        self.toast(p.stderr.strip()[:60] or "sudo failed", "err")
                except Exception as e:
                    self.toast(str(e)[:60], "err")
        except OSError as e:
            self.toast(str(e)[:60], "err")

    def do_find(self, start_next=True):
        if not self.find:
            return
        n = len(self.lines)
        for off in range(n + 1):
            r = (self.r + off) % n
            line = self.lines[r].lower()
            startc = self.c + 1 if (off == 0 and start_next) else 0
            i = line.find(self.find.lower(), startc)
            if i >= 0:
                self.r, self.c = r, i
                return
        self.toast("Not found: " + self.find, "warn")

    def on_close(self):
        if self.modified and self.os.confirm("Save changes to %s?" % (self.path or "untitled")):
            self.save()

    def key(self, k):
        L = self.lines
        line = L[self.r]
        if k == ctrl("s"):
            self.save()
        elif k == ctrl("f"):
            q = self.os.prompt("Find", self.find)
            if q:
                self.find = q
                self.do_find(False)
        elif k == ctrl("n"):
            self.do_find()
        elif k == ctrl("g"):
            q = self.os.prompt("Go to line", str(self.r + 1))
            if q and q.isdigit():
                self.r = max(0, min(len(L) - 1, int(q) - 1))
                self.c = 0
        elif k == ctrl("z"):
            if self.undo:
                self.lines, self.r, self.c = self.undo.pop()
                self._last_snap = 0
            else:
                self.toast("Nothing to undo")
        elif k == ctrl("k"):
            self.snap(True)
            self.clip = [L.pop(self.r)]
            if not L:
                L.append("")
            self.r = min(self.r, len(L) - 1)
        elif k == ctrl("u"):
            if self.clip:
                self.snap(True)
                for i, cl in enumerate(self.clip):
                    L.insert(self.r + i, cl)
        elif k == ctrl("d"):
            self.snap(True)
            L.insert(self.r + 1, line)
        elif k == curses.KEY_UP:
            self.r = max(0, self.r - 1)
        elif k == curses.KEY_DOWN:
            self.r = min(len(L) - 1, self.r + 1)
        elif k == curses.KEY_LEFT:
            if min(self.c, len(line)) > 0:
                self.c = min(self.c, len(line)) - 1
            elif self.r > 0:
                self.r -= 1
                self.c = len(L[self.r])
        elif k == curses.KEY_RIGHT:
            if self.c < len(line):
                self.c += 1
            elif self.r < len(L) - 1:
                self.r += 1
                self.c = 0
        elif k == curses.KEY_HOME:
            ind = len(line) - len(line.lstrip())
            self.c = ind if self.c != ind else 0
        elif k == curses.KEY_END:
            self.c = len(line)
        elif k == curses.KEY_PPAGE:
            self.r = max(0, self.r - self.h)
        elif k == curses.KEY_NPAGE:
            self.r = min(len(L) - 1, self.r + self.h)
        elif is_enter(k):
            self.snap(True)
            c = min(self.c, len(line))
            ind = len(line) - len(line.lstrip(" "))
            ind = min(ind, c)
            L[self.r] = line[:c]
            L.insert(self.r + 1, " " * ind + line[c:])
            self.r += 1
            self.c = ind
        elif is_back(k):
            c = min(self.c, len(line))
            if c > 0:
                self.snap()
                n = 4 if line[:c].endswith("    ") and line[:c].strip() == "" else 1
                L[self.r] = line[: c - n] + line[c:]
                self.c = c - n
            elif self.r > 0:
                self.snap(True)
                prev = L[self.r - 1]
                L[self.r - 1] = prev + line
                del L[self.r]
                self.r -= 1
                self.c = len(prev)
        elif k == curses.KEY_DC:
            c = min(self.c, len(line))
            self.snap()
            if c < len(line):
                L[self.r] = line[:c] + line[c + 1:]
            elif self.r < len(L) - 1:
                L[self.r] = line + L.pop(self.r + 1)
        elif k == 9:
            self.snap()
            c = min(self.c, len(line))
            L[self.r] = line[:c] + "    " + line[c:]
            self.c = c + 4
        elif is_char(k):
            self.snap()
            c = min(self.c, len(line))
            L[self.r] = line[:c] + k + line[c:]
            self.c = c + len(k)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        L = self.lines
        gut = max(3, len(str(len(L)))) + 1
        h = c.h - 1
        self.h = h
        w = c.w - gut - 1
        if self.r < self.top:
            self.top = self.r
        if self.r >= self.top + h:
            self.top = self.r - h + 1
        cc = min(self.c, len(L[self.r]))
        if cc < self.left:
            self.left = cc
        if cc >= self.left + w:
            self.left = cc - w + 1
        ext = os.path.splitext(self.path or "")[1]
        cmt = "//" if ext in (".c", ".h", ".cpp", ".js", ".css") else "#"
        for i in range(h):
            r = self.top + i
            if r >= len(L):
                c.put(i, 0, "~".rjust(gut - 1), A("dim"))
                continue
            cur = r == self.r
            c.put(i, 0, str(r + 1).rjust(gut - 1), A("acc") if cur else A("dim"))
            line = L[r]
            seg = line[self.left: self.left + w].replace("\t", " ")    # a tab shows as one space
            s = line.lstrip()
            role = "dim" if s.startswith(cmt) else ("acc2" if s.startswith("[") and s.rstrip().endswith("]") else
                                                    "title" if s.startswith("#") and ext == ".md" else "norm")
            if ext == ".md" and s.startswith("#"):
                role = "acc"
            c.put(i, gut + 1, seg, A(role))
            if self.find and self.find.lower() in seg.lower():
                j = seg.lower().find(self.find.lower())
                c.put(i, gut + 1 + j, seg[j: j + len(self.find)], A("selbar"))
            if cur:
                ch = seg[cc - self.left] if cc - self.left < len(seg) else " "
                c.put(i, gut + 1 + cc - self.left, ch, A("sel"))
        st = " %s%s   Ln %d/%d  Col %d  " % (self.path or "untitled", " [modified]" if self.modified else "",
                                             self.r + 1, len(L), cc + 1)
        c.put(c.h - 1, 0, st.ljust(c.w), A("bar"))


# =========================================================================== Terminal
class Terminal(App):
    name = "Terminal"
    icon = ("┌───┐", "│>_ │")
    cat = "Tools"
    desc = "Drop to a full bash shell (type exit to return)"
    singleton = False

    def on_focus(self):
        sh = os.environ.get("SHELL", "/bin/bash")
        self.os.run_external("echo; echo '  Type exit to return to PhotonOS'; echo; cd ~ && exec %s" % sh,
                             pause=False, shell=True, title="Terminal")
        self.os.close_app(self)


# =========================================================================== Calculator
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos, ast.BitXor: operator.xor,
        ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.LShift: operator.lshift, ast.RShift: operator.rshift}
_FUNCS = {k: getattr(math, k) for k in ("sin", "cos", "tan", "asin", "acos", "atan", "sqrt", "log", "log10",
                                        "log2", "exp", "floor", "ceil", "factorial", "radians", "degrees",
                                        "hypot", "gcd", "sinh", "cosh", "tanh")}
_FUNCS.update(abs=abs, round=round, min=min, max=max, int=int, float=float, hex=hex, bin=bin)
_CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau, "inf": math.inf}


_MAX_BITS = 100000      # results bigger than this would freeze the Pi (the preview runs on every key)


def _chk(v):
    if isinstance(v, int) and v.bit_length() > _MAX_BITS:
        raise ValueError("number too large")
    return v


def safe_eval(expr, names):
    expr = expr.replace("^", "**").replace("×", "*").replace("÷", "/")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow):
                if abs(b) > 10000 or (isinstance(a, int) and isinstance(b, int) and b > 0 and abs(a) > 1
                                      and b * math.log2(abs(a)) > _MAX_BITS):
                    raise ValueError("number too large")
            if isinstance(n.op, ast.LShift) and isinstance(b, int) and b > _MAX_BITS:
                raise ValueError("number too large")
            return _chk(_OPS[type(n.op)](a, b))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _chk(_OPS[type(n.op)](ev(n.operand)))
        if isinstance(n, ast.Name):
            if n.id in names:
                return names[n.id]
            if n.id in _CONSTS:
                return _CONSTS[n.id]
            raise NameError(n.id)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS:
            args = [ev(a) for a in n.args]
            if n.func.id == "factorial" and args and isinstance(args[0], (int, float)) and args[0] > 5000:
                raise ValueError("number too large")
            return _chk(_FUNCS[n.func.id](*args))
        raise ValueError("unsupported")
    return ev(ast.parse(expr, mode="eval"))


class Calculator(App):
    name = "Calculator"
    icon = ("┌───┐", "│+-=│")
    cat = "Tools"
    desc = "Scientific calculator with history and variables"
    interval = 1.0
    hints = (("Enter", "Evaluate"), ("Up/Dn", "History"), ("^U", "Clear"))
    KEYS = [["7", "8", "9", "/", "sqrt("], ["4", "5", "6", "*", "^"], ["1", "2", "3", "-", "("],
            ["0", ".", "ans", "+", ")"]]

    def __init__(self, os_):
        super().__init__(os_)
        self.ed = LineEdit()
        self.hist = load_json("calc_history.json", [])
        if not isinstance(self.hist, list):
            self.hist = []
        self.vars = {"ans": 0}
        self.hi = None
        self.preview = ""

    def key(self, k):
        if is_enter(k):
            expr = self.ed.text.strip()
            if not expr:
                return True
            name = None
            if "=" in expr and expr.split("=", 1)[0].strip().isidentifier():
                name, expr = [s.strip() for s in expr.split("=", 1)]
            try:
                v = safe_eval(expr, self.vars)
                self.vars["ans"] = v
                if name:
                    self.vars[name] = v
                self.hist.append([self.ed.text, self.fmt(v)])
                self.hist = self.hist[-200:]
                save_json("calc_history.json", self.hist)
                self.ed = LineEdit()
            except Exception as e:
                self.toast("Error: %s" % e, "err")
            self.hi = None
        elif k == curses.KEY_UP and self.hist:
            self.hi = len(self.hist) - 1 if self.hi is None else max(0, self.hi - 1)
            self.ed = LineEdit(self.hist[self.hi][0])
        elif k == curses.KEY_DOWN and self.hi is not None:
            self.hi += 1
            if self.hi >= len(self.hist):
                self.hi = None
                self.ed = LineEdit()
            else:
                self.ed = LineEdit(self.hist[self.hi][0])
        else:
            if not self.ed.key(k):
                return False
        try:
            self.preview = self.fmt(safe_eval(self.ed.text, self.vars)) if self.ed.text.strip() else ""
        except Exception:
            self.preview = ""
        return True

    @staticmethod
    def fmt(v):
        if isinstance(v, str):
            return v
        if isinstance(v, float):
            if v.is_integer() and abs(v) < 1e15:
                return str(int(v))
            return "%.10g" % v
        return str(v)

    def draw(self, c):
        A = self.A
        lw = c.w - 34 if c.w > 80 else c.w
        p = self.panel(c, 0, 0, c.h, lw, "Calculator", True)
        hh = p.h - 5
        hist = self.hist[-hh:]
        for i, (e, r) in enumerate(hist):
            y = hh - len(hist) + i
            p.put(y, 0, e[: p.w - len(r) - 3], A("dim"))
            p.right(y, r, A("acc2"))
        p.hline(p.h - 4, 0, p.w, A("box"))
        p.put(p.h - 3, 0, GL.arrow, A("acc"))
        self.ed.draw(p, p.h - 3, 2, p.w - 2, A("input"), A("sel"))
        if self.preview:
            p.right(p.h - 2, "= " + self.preview, A("acc"))
            try:
                v = int(float(self.preview))
                if float(self.preview) == v and abs(v) < 2 ** 64:
                    p.put(p.h - 1, 0, "hex %s  bin %s" % (hex(v), bin(v))[: p.w], A("dim"))
            except ValueError:
                pass
        if lw < c.w:
            q = self.panel(c, 0, lw, c.h, c.w - lw, "Reference")
            for r, row in enumerate(self.KEYS):
                for j, kk in enumerate(row):
                    q.put(r * 2, j * 6, ("[%s]" % kk[:4]).center(6), A("acc"))
            y = 9
            for line in ["sin cos tan sqrt log", "log2 log10 exp abs", "floor ceil round", "factorial hypot gcd",
                         "", "constants: pi e tau", "variables: x = 2*pi", "ans = last result", "^ is power",
                         "hex(255) bin(10)"]:
                q.put(y, 0, line, A("dim"))
                y += 1


# =========================================================================== Converter
UNITS = {
    "Length": {"mm": 0.001, "cm": 0.01, "m": 1, "km": 1000, "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344},
    "Mass": {"mg": 1e-6, "g": 0.001, "kg": 1, "t": 1000, "oz": 0.0283495, "lb": 0.453592, "st": 6.35029},
    "Data": {"bit": 0.125, "B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3},
    "Speed": {"m/s": 1, "km/h": 1 / 3.6, "mph": 0.44704, "knot": 0.514444, "ft/s": 0.3048},
    "Time": {"ms": 0.001, "s": 1, "min": 60, "h": 3600, "day": 86400, "week": 604800, "year": 31557600},
    "Volume": {"ml": 0.001, "l": 1, "m3": 1000, "tsp": 0.00492892, "tbsp": 0.0147868, "cup": 0.24, "gal": 3.78541, "floz": 0.0295735},
    "Area": {"cm2": 1e-4, "m2": 1, "ha": 1e4, "km2": 1e6, "ft2": 0.092903, "acre": 4046.86, "mi2": 2.59e6},
    "Temperature": {"C": None, "F": None, "K": None},
    "Energy": {"J": 1, "kJ": 1000, "cal": 4.184, "kcal": 4184, "Wh": 3600, "kWh": 3.6e6},
}


def conv_temp(v, a, b):
    c = v if a == "C" else (v - 32) * 5 / 9 if a == "F" else v - 273.15
    return c if b == "C" else c * 9 / 5 + 32 if b == "F" else c + 273.15


class Converter(App):
    name = "Converter"
    icon = ("A<->", "  B ")
    cat = "Tools"
    desc = "Unit converter: length, mass, data, temp and more"
    interval = 1.0
    hints = (("Tab", "Category"), ("Up/Dn", "From unit"), ("type", "Value"))

    def __init__(self, os_):
        super().__init__(os_)
        self.cats = list(UNITS)
        self.ci = 0
        self.ui = 0
        self.ed = LineEdit("1")

    def key(self, k):
        units = list(UNITS[self.cats[self.ci]])
        if k == 9:
            self.ci = (self.ci + 1) % len(self.cats)
            self.ui = 0
        elif k == curses.KEY_BTAB:
            self.ci = (self.ci - 1) % len(self.cats)
            self.ui = 0
        elif k == curses.KEY_UP:
            self.ui = (self.ui - 1) % len(units)
        elif k == curses.KEY_DOWN:
            self.ui = (self.ui + 1) % len(units)
        elif is_char(k) and k not in "0123456789.-e+":
            return False
        else:
            return self.ed.key(k)
        return True

    def draw(self, c):
        A = self.A
        x = 0
        for i, cat in enumerate(self.cats):
            if x + len(cat) + 3 > c.w:
                break
            c.put(0, x, " %s " % cat, A("sel") if i == self.ci else A("dim"))
            c.hit(0, x, 1, len(cat) + 2, ("call", lambda i=i: setattr(self, "ci", i) or setattr(self, "ui", 0)))
            x += len(cat) + 3
        cat = self.cats[self.ci]
        units = list(UNITS[cat])
        frm = units[self.ui]
        p = self.panel(c, 2, 0, c.h - 2, c.w, "%s  from %s" % (cat, frm), True)
        p.put(0, 0, "Value", A("dim"))
        self.ed.draw(p, 0, 7, 24, A("input"), A("sel"))
        p.put(0, 33, frm, A("acc"))
        try:
            v = float(self.ed.text)
        except ValueError:
            p.put(2, 0, "Enter a number", A("warn"))
            return
        for i, u in enumerate(units):
            if cat == "Temperature":
                r = conv_temp(v, frm, u)
            else:
                r = v * UNITS[cat][frm] / UNITS[cat][u]
            s = ("%.6g" % r)
            sel = i == self.ui
            y = 2 + i
            p.put(y, 0, (" %s %-6s" % (GL.arrow if sel else " ", u)), A("sel") if sel else A("acc"))
            p.put(y, 12, s, A("hi") if sel else A("norm"))


# =========================================================================== Notes
class Notes(App):
    name = "Notes"
    icon = ("┌──┐ ", "│~~│ ")
    cat = "Tools"
    desc = "Markdown notes, opened in the Editor"
    interval = 1.0
    hints = (("Enter", "Open"), ("n", "New"), ("r", "Rename"), ("d", "Delete"))

    def __init__(self, os_):
        super().__init__(os_)
        self.dir = os.path.dirname(data_path("notes", "x"))
        self.lv = ListView()
        self.load()

    def on_focus(self):
        self.load()

    def load(self):
        try:
            fs = [f for f in os.listdir(self.dir) if f.endswith(".md")]
        except OSError:
            fs = []
        fs.sort(key=lambda f: -os.path.getmtime(os.path.join(self.dir, f)))
        self.lv.set(fs)

    def key(self, k):
        f = self.lv.current
        if k == "n":
            t = self.os.prompt("Note title")
            if t:
                fn = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in t).strip() + ".md"
                p = os.path.join(self.dir, fn)
                if not os.path.exists(p):
                    with open(p, "w") as fh:
                        fh.write("# %s\n\n" % t)
                self.os.open_app("Editor", path=p)
        elif is_enter(k) and f:
            self.os.open_app("Editor", path=os.path.join(self.dir, f))
        elif k == "d" and f:
            if self.os.confirm("Delete note %s?" % f[:-3], danger=True):
                os.remove(os.path.join(self.dir, f))
                self.load()
        elif k == "r" and f:
            t = self.os.prompt("Rename note", f[:-3])
            fn = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in (t or "")).strip()
            if fn and fn + ".md" != f:
                dst = os.path.join(self.dir, fn + ".md")
                if os.path.exists(dst):
                    self.os.toast("A note called %s already exists" % fn, "warn")
                else:
                    os.rename(os.path.join(self.dir, f), dst)
                    self.load()
        else:
            return self.lv.key(k)
        return True

    def draw(self, c):
        A = self.A
        lw = min(36, c.w // 3)
        p = self.panel(c, 0, 0, c.h, lw, "Notes (%d)" % len(self.lv.items), True)

        def row(cc, y, x, w, f, sel):
            cc.put(y, x, (" " + f[:-3]).ljust(w)[:w], A("sel") if sel else A("norm"))
        if not self.lv.items:
            p.put(0, 0, "No notes. Press n.", A("dim"))
        self.lv.draw(p, 0, 0, p.h, p.w, row, attr_sb=A("box"))
        f = self.lv.current
        q = self.panel(c, 0, lw, c.h, c.w - lw, f[:-3] if f else "Preview")
        if f:
            full = os.path.join(self.dir, f)
            q.put(0, 0, time.strftime("edited %Y-%m-%d %H:%M", time.localtime(os.path.getmtime(full))), A("dim"))
            try:
                with open(full, errors="replace") as fh:
                    for i, line in enumerate(fh):
                        if i + 2 >= q.h:
                            break
                        line = line.rstrip("\n")
                        role = "acc" if line.startswith("#") else "acc2" if line.lstrip().startswith(("-", "*")) else "norm"
                        if line.lstrip().startswith(("- [x]", "* [x]")):
                            role = "dim"
                        q.put(i + 2, 0, line[: q.w], A(role))
            except OSError:
                pass


# =========================================================================== Todo
class Todo(App):
    name = "Todo"
    icon = ("[x]--", "[ ]--")
    cat = "Tools"
    desc = "Tasks with priorities, persisted between sessions"
    interval = 1.0
    hints = (("a", "Add"), ("Space", "Done"), ("e", "Edit"), ("d", "Delete"), ("+/-", "Priority"),
             ("J/K", "Move"), ("c", "Clear done"))

    def __init__(self, os_):
        super().__init__(os_)
        items = load_json("todo.json", [])
        self.items = [dict({"text": "", "done": False, "prio": 0}, **it) for it in
                      (items if isinstance(items, list) else []) if isinstance(it, dict)]
        self.lv = ListView(self.items)

    def save(self):
        save_json("todo.json", self.items)

    def key(self, k):
        it = self.lv.current
        i = self.lv.sel
        if k in ("a", "n"):
            t = self.os.prompt("New task")
            if t:
                self.items.append({"text": t, "done": False, "prio": 0, "created": time.strftime("%Y-%m-%d")})
                self.lv.sel = len(self.items) - 1
        elif k == " " and it:
            it["done"] = not it["done"]
        elif k == "e" and it:
            t = self.os.prompt("Edit task", it["text"])
            if t:
                it["text"] = t
        elif k in ("d", curses.KEY_DC) and it:
            self.items.pop(i)
        elif k in ("+", "=") and it:
            it["prio"] = min(3, it["prio"] + 1)
        elif k == "-" and it:
            it["prio"] = max(0, it["prio"] - 1)
        elif k == "J" and it and i < len(self.items) - 1:
            self.items[i], self.items[i + 1] = self.items[i + 1], self.items[i]
            self.lv.sel += 1
        elif k == "K" and it and i > 0:
            self.items[i], self.items[i - 1] = self.items[i - 1], self.items[i]
            self.lv.sel -= 1
        elif k == "c":
            self.items[:] = [x for x in self.items if not x["done"]]
        elif k == "s":
            self.items.sort(key=lambda x: (x["done"], -x["prio"]))
        else:
            return self.lv.key(k)
        self.lv.set(self.items)
        self.save()
        return True

    def draw(self, c):
        A = self.A
        done = sum(1 for x in self.items if x["done"])
        n = len(self.items)
        p = self.panel(c, 0, 0, c.h, c.w, "Todo  %d/%d done" % (done, n), True)
        if n:
            p.bar(0, 0, p.w - 6, done / n, A("ok"), A("box"))
            p.put(0, p.w - 5, "%3d%%" % (100 * done // n), A("ok"))
        else:
            p.put(0, 0, "Nothing to do! Press a to add a task.", A("dim"))

        def row(cc, y, x, w, it, sel):
            box = "[%s]" % (GL.check if it["done"] else " ")
            pr = "!" * it["prio"]
            line = " %s %-3s %s" % (box, pr, it["text"])
            if sel:
                cc.put(y, x, line[:w].ljust(w), A("sel"))
                return
            cc.put(y, x, line[:w], A("dim") if it["done"] else A("norm"))
            cc.put(y, x + 1, box, A("ok") if it["done"] else A("acc"))
            cc.put(y, x + 5, pr, A("err") if it["prio"] >= 3 else A("warn"))
            cc.right(y, it.get("created", "") + " ", A("dim"))
        self.lv.draw(p, 2, 0, p.h - 2, p.w, row, attr_sb=A("box"))


# =========================================================================== Calendar
class Calendar(App):
    name = "Calendar"
    icon = ("┌┬┬┬┐", "├┼┼┼┤")
    cat = "Tools"
    desc = "Month view with events and reminders"
    interval = 1.0
    hints = (("Arrows", "Day"), ("PgUp/Dn", "Month"), ("t", "Today"), ("Enter", "Add event"), ("d", "Delete"))

    def __init__(self, os_):
        super().__init__(os_)
        self.day = datetime.date.today()
        self.events = load_json("calendar.json", {})
        if not isinstance(self.events, dict):
            self.events = {}
        self.esel = 0

    def click(self, d):
        if d == self.day:
            self.key(10)
        self.day = d

    def shift_month(self, n):
        y, m = self.day.year, self.day.month + n
        while m > 12:
            y, m = y + 1, m - 12
        while m < 1:
            y, m = y - 1, m + 12
        d = min(self.day.day, calendar.monthrange(y, m)[1])
        self.day = datetime.date(y, m, d)

    def key(self, k):
        D = datetime.timedelta
        if k == curses.KEY_LEFT:
            self.day -= D(days=1)
        elif k == curses.KEY_RIGHT:
            self.day += D(days=1)
        elif k == curses.KEY_UP:
            self.day -= D(days=7)
        elif k == curses.KEY_DOWN:
            self.day += D(days=7)
        elif k == curses.KEY_PPAGE:
            self.shift_month(-1)
        elif k == curses.KEY_NPAGE:
            self.shift_month(1)
        elif k == "t":
            self.day = datetime.date.today()
        elif is_enter(k) or k == "a":
            t = self.os.prompt("Event on %s" % self.day.isoformat(), hint="e.g. 14:00 Dentist")
            if t:
                self.events.setdefault(self.day.isoformat(), []).append(t)
                self.events[self.day.isoformat()].sort()
                save_json("calendar.json", self.events)
        elif k == "d":
            ev = self.events.get(self.day.isoformat(), [])
            if ev:
                i = self.os.choose("Delete which event?", ev)
                if i is not None:
                    ev.pop(i)
                    if not ev:
                        del self.events[self.day.isoformat()]
                    save_json("calendar.json", self.events)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        today = datetime.date.today()
        cw = 6 if c.w >= 70 else 4
        gw = cw * 7 + 4
        p = self.panel(c, 0, 0, c.h, gw, self.day.strftime("%B %Y"), True)
        for i, dn in enumerate(["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]):
            p.put(0, i * cw + (cw - 2) // 2, dn, A("acc2") if i >= 5 else A("dim"))
        weeks = calendar.Calendar().monthdatescalendar(self.day.year, self.day.month)
        rh = 2 if p.h >= 15 else 1
        for r, week in enumerate(weeks):
            for i, d in enumerate(week):
                y = 2 + r * rh
                x = i * cw
                txt = ("%2d" % d.day).center(cw - 1)
                if d == self.day:
                    role = "sel"
                elif d == today:
                    role = "selbar"
                elif d.month != self.day.month:
                    role = "dim"
                elif i >= 5:
                    role = "acc2"
                else:
                    role = "norm"
                p.put(y, x, txt, A(role))
                p.hit(y, x, rh, cw, ("call", lambda d=d: self.click(d)))
                if d.isoformat() in self.events:
                    p.put(y + (1 if rh == 2 else 0), x + (cw - 1) // 2 + (0 if rh == 2 else 2), GL.bullet, A("warn"))
        q = self.panel(c, 0, gw, c.h, c.w - gw, self.day.strftime("%A %d %B"))
        ev = self.events.get(self.day.isoformat(), [])
        if not ev:
            q.put(0, 0, "No events. Enter to add.", A("dim"))
        for i, e in enumerate(ev):
            q.put(i, 0, "%s %s" % (GL.bullet, e), A("norm"))
        y = len(ev) + 2
        q.put(y, 0, "Upcoming", A("title"))
        y += 1
        for ds in sorted(self.events):
            if ds >= today.isoformat() and y < q.h:
                for e in self.events[ds]:
                    if y >= q.h:
                        break
                    q.put(y, 0, ds[5:], A("acc"))
                    q.put(y, 7, e[: q.w - 7], A("norm"))
                    y += 1


# =========================================================================== Clock
WORLD = [("London", "Europe/London"), ("New York", "America/New_York"), ("Tokyo", "Asia/Tokyo"),
         ("Sydney", "Australia/Sydney"), ("Los Angeles", "America/Los_Angeles"), ("Berlin", "Europe/Berlin")]


class Clock(App):
    name = "Clock"
    icon = (" .-. ", "( '-)")
    cat = "Tools"
    desc = "Big clock, world time, stopwatch, timer, pomodoro"
    interval = 0.5
    hints = (("Tab", "Mode"), ("Space", "Start/Stop"), ("r", "Reset"), ("l", "Lap"), ("+/-", "Timer min"))
    MODES = ["Clock", "Stopwatch", "Timer", "Pomodoro"]

    def __init__(self, os_):
        super().__init__(os_)
        self.mode = 0
        self.sw_start = None
        self.sw_acc = 0.0
        self.laps = []
        self.t_min = 5
        self.t_end = None
        self.t_left = 5 * 60
        self.p_phase = "Focus"
        self.p_end = None
        self.p_left = 25 * 60
        self.p_count = 0
        self.alarm = 0

    def sw(self):
        return self.sw_acc + (time.time() - self.sw_start if self.sw_start else 0)

    def tick(self):
        self.interval = 0.1 if (self.mode == 1 and self.sw_start) else 0.5
        now = time.time()
        if self.t_end and now >= self.t_end:
            self.t_end = None
            self.t_left = 0
            self.ring("Timer done!")
        if self.p_end and now >= self.p_end:
            if self.p_phase == "Focus":
                self.p_count += 1
                self.p_phase = "Long break" if self.p_count % 4 == 0 else "Break"
                self.p_left = (15 if self.p_phase == "Long break" else 5) * 60
            else:
                self.p_phase = "Focus"
                self.p_left = 25 * 60
            self.p_end = now + self.p_left
            self.ring("Pomodoro: " + self.p_phase)
        if self.alarm:
            self.alarm -= 1
            try:
                curses.beep()
                if self.alarm % 2:
                    curses.flash()
            except curses.error:
                pass

    def ring(self, msg):
        self.alarm = 6
        self.os.toast(msg, "warn", 6)

    def key(self, k):
        if k == 9:
            self.mode = (self.mode + 1) % 4
        elif k == curses.KEY_BTAB:
            self.mode = (self.mode - 1) % 4
        elif is_char(k) and k in "1234":
            self.mode = int(k) - 1
        elif k == " ":
            now = time.time()
            if self.mode == 1:
                if self.sw_start:
                    self.sw_acc += now - self.sw_start
                    self.sw_start = None
                else:
                    self.sw_start = now
            elif self.mode == 2:
                if self.t_end:
                    self.t_left = self.t_end - now
                    self.t_end = None
                else:
                    if self.t_left <= 0:
                        self.t_left = self.t_min * 60
                    self.t_end = now + self.t_left
            elif self.mode == 3:
                if self.p_end:
                    self.p_left = self.p_end - now
                    self.p_end = None
                else:
                    self.p_end = now + self.p_left
        elif k == "r":
            if self.mode == 1:
                self.sw_start, self.sw_acc, self.laps = None, 0.0, []
            elif self.mode == 2:
                self.t_end, self.t_left = None, self.t_min * 60
            elif self.mode == 3:
                self.p_end, self.p_left, self.p_phase, self.p_count = None, 25 * 60, "Focus", 0
        elif k == "l" and self.mode == 1:
            self.laps.append(self.sw())
        elif k in ("+", "=", "-") and self.mode == 2 and not self.t_end:
            self.t_min = max(1, min(600, self.t_min + (1 if k != "-" else -1)))
            self.t_left = self.t_min * 60
        elif k == "s" and self.mode == 2:
            v = self.os.prompt("Timer minutes", str(self.t_min))
            try:
                self.t_min = min(6000, max(0.1, float(v)))
                self.t_left = self.t_min * 60
            except (TypeError, ValueError):
                if v:
                    self.os.toast("Type a number of minutes", "warn")
        else:
            return False
        return True

    @staticmethod
    def hms(sec, cs=False):
        sec = max(0, sec)
        h, rem = divmod(int(sec), 3600)
        m, s = divmod(rem, 60)
        base = ("%d:%02d:%02d" % (h, m, s)) if h else ("%02d:%02d" % (m, s))
        return base + (".%d" % int((sec % 1) * 10) if cs else "")

    def big(self, c, y, text, role="acc"):
        scale = 2 if big_width(text, 2) < c.w - 2 else 1
        draw_big(c, y, max(0, (c.w - big_width(text, scale)) // 2), text, self.A(role), scale)

    def draw(self, c):
        A = self.A
        x = 1
        for i, m in enumerate(self.MODES):
            c.put(0, x, " %d %s " % (i + 1, m), A("sel") if i == self.mode else A("dim"))
            c.hit(0, x, 1, len(m) + 4, ("key", str(i + 1)))
            x += len(m) + 5
        y = max(2, c.h // 2 - 6)
        now = time.time()
        if self.mode == 0:
            t = self.os.clock_str(secs=True).split(" ")[0]
            self.big(c, y, t)
            c.center(y + 6, datetime.datetime.now().strftime("%A, %d %B %Y   week %V   day %j"), A("acc2"))
            try:
                from zoneinfo import ZoneInfo
                yy = y + 8
                cols = max(1, c.w // 26)
                for i, (city, tz) in enumerate(WORLD):
                    dt = datetime.datetime.now(ZoneInfo(tz))
                    xx = (i % cols) * 26 + (c.w - cols * 26) // 2
                    c.put(yy + (i // cols) * 2, xx, "%-12s" % city, A("dim"))
                    c.put(yy + (i // cols) * 2, xx + 12, dt.strftime("%H:%M %a"), A("norm"))
            except Exception:
                pass
        elif self.mode == 1:
            self.big(c, y, self.hms(self.sw(), True), "acc" if self.sw_start else "dim")
            c.center(y + 6, "running" if self.sw_start else "space to start, l for lap", A("dim"))
            for i, lap in enumerate(reversed(self.laps[-(c.h - y - 9):])):
                n = len(self.laps) - i
                c.center(y + 8 + i, "lap %2d   %s" % (n, self.hms(lap, True)), A("acc2"))
        elif self.mode == 2:
            left = self.t_end - now if self.t_end else self.t_left
            self.big(c, y, self.hms(left), "warn" if left < 10 and self.t_end else "acc")
            total = self.t_min * 60
            bw = min(60, c.w - 4)
            c.bar(y + 6, (c.w - bw) // 2, bw, 1 - left / total if total else 0, A("acc2"), A("box"))
            c.center(y + 8, "%s min timer  %s  (+/- or s to set)" % (
                ("%g" % self.t_min), "running" if self.t_end else "paused"), A("dim"))
        else:
            left = self.p_end - now if self.p_end else self.p_left
            role = "err" if self.p_phase == "Focus" else "ok"
            c.center(y - 1, self.p_phase.upper(), A(role))
            self.big(c, y, self.hms(left), role)
            c.center(y + 6, ("%s " % GL.bullet) * (self.p_count % 4) + ("%s " % GL.empty) * (4 - self.p_count % 4), A("warn"))
            c.center(y + 8, "%d pomodoros completed  %s" % (self.p_count, "running" if self.p_end else "space to start"), A("dim"))


# =========================================================================== Password generator
WORDS = ("acid aqua atom beam bolt byte cake calm chip coal code comet coral crisp cube dawn delta dune echo "
         "ember fern flux foam fog frost fuse gale gear glow grid halo haze iris jade jet kilo lamp laser leaf "
         "lime lunar lynx maple mars mesa mint mist moon neon nova oak onyx opal orbit owl palm pearl photon "
         "pixel plum polar prism pulse quartz quasar radar rain raven reef ridge river ruby rust sage sand "
         "shell sky solar sonic spark spice star stone storm sun swift tango tide tiger topaz torch tulip "
         "ultra vapor vector velvet violet volt wave willow wind wolf xenon yarn zebra zen zinc zoom").split()


class PassGen(App):
    name = "Passwords"
    icon = ("*****", "[***]")
    cat = "Tools"
    desc = "Strong password and passphrase generator"
    interval = 1.0
    hints = (("Enter", "New"), ("+/-", "Length"), ("u/l/d/s", "Toggle sets"), ("p", "Passphrase"), ("w", "Save"))

    def __init__(self, os_):
        super().__init__(os_)
        self.length = 20
        self.sets = {"u": True, "l": True, "d": True, "s": True}
        self.phrase = False
        self.history = []
        self.gen()

    def pool(self):
        p = ""
        if self.sets["u"]:
            p += string.ascii_uppercase
        if self.sets["l"]:
            p += string.ascii_lowercase
        if self.sets["d"]:
            p += string.digits
        if self.sets["s"]:
            p += "!@#$%^&*-_=+?"
        return p or string.ascii_lowercase

    def gen(self):
        if self.phrase:
            n = max(3, self.length // 5)
            self.pw = "-".join(secrets.choice(WORDS) for _ in range(n)) + "-" + str(secrets.randbelow(100))
            self.bits = n * math.log2(len(WORDS)) + math.log2(100)
        else:
            pool = self.pool()
            self.pw = "".join(secrets.choice(pool) for _ in range(self.length))
            self.bits = self.length * math.log2(len(pool))
        self.history.insert(0, self.pw)
        self.history = self.history[:12]

    def key(self, k):
        if is_enter(k) or k == " ":
            self.gen()
        elif k in ("+", "="):
            self.length = min(128, self.length + 1)
            self.gen()
        elif k == "-":
            self.length = max(4, self.length - 1)
            self.gen()
        elif is_char(k) and k in self.sets:
            self.sets[k] = not self.sets[k]
            self.gen()
        elif k == "p":
            self.phrase = not self.phrase
            self.gen()
        elif k == "w":
            path = data_path("passwords.txt")
            with open(path, "a") as f:
                f.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M"), self.pw))
            os.chmod(path, 0o600)
            self.toast("Appended to " + path, "ok")
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        p = self.panel(c, 0, 0, 9, c.w, "Generated", True)
        p.center(1, self.pw[: p.w], A("hi"))
        strength = "weak" if self.bits < 50 else "ok" if self.bits < 70 else "strong" if self.bits < 100 else "excellent"
        role = {"weak": "err", "ok": "warn", "strong": "ok", "excellent": "acc"}[strength]
        bw = min(50, p.w - 2)
        p.bar(3, (p.w - bw) // 2, bw, self.bits / 128, A(role), A("box"))
        p.center(4, "%.0f bits of entropy  %s  %s" % (self.bits, GL.dot, strength), A(role))
        p.center(6, "length %d   mode %s" % (self.length, "passphrase" if self.phrase else "characters"), A("dim"))
        q = self.panel(c, 9, 0, c.h - 9, c.w, "Options & history")
        for i, (k, label) in enumerate([("u", "UPPER"), ("l", "lower"), ("d", "digits"), ("s", "symbols")]):
            on = self.sets[k]
            q.put(0, i * 16, "[%s] %s %s" % (GL.check if on else " ", k, label), A("ok") if on else A("dim"))
        for i, h in enumerate(self.history[1: q.h - 1]):
            q.put(2 + i, 0, h[: q.w], A("dim"))


# =========================================================================== Music
class Music(App):
    name = "Music"
    icon = ("  d| ", " d| d|")
    cat = "Tools"
    desc = "Play MP3/WAV from ~/Music with a visualizer"
    interval = 0.12
    hints = (("Enter", "Play"), ("Space", "Pause"), ("n/p", "Next/Prev"), ("s", "Stop"), ("+/-", "Volume"), ("g", "Folder"))

    def __init__(self, os_):
        super().__init__(os_)
        self.dir = os.path.expanduser("~/Music")
        self.lv = ListView()
        self.proc = None
        self.playing = None
        self.paused = False
        self.started = 0
        self.bars = [0.0] * 64
        self.load()

    def load(self):
        files = []
        for root, dirs, fs in os.walk(self.dir):
            for f in fs:
                if os.path.splitext(f)[1].lower() in AUDIO_EXT:
                    files.append(os.path.join(root, f))
            if len(files) > 2000:
                break
        files.sort()
        self.lv.set(files)

    def player(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext == ".mp3" and have("mpg123"):
            return ["mpg123", "-q", path]
        if ext == ".wav" and have("aplay"):
            return ["aplay", "-q", path]
        if have("ffplay"):
            return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path]
        if have("mpv"):
            return ["mpv", "--no-video", "--really-quiet", path]
        return None

    def play_file(self, path):
        self.stop()
        cmd = self.player(path)
        if not cmd:
            self.toast("No player for this file. Install mpg123 via Packages.", "err", 5)
            return
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.playing = path
            self.paused = False
            self.started = time.time()
        except OSError as e:
            self.toast(str(e), "err")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            if self.paused:
                self.proc.send_signal(signal.SIGCONT)
            self.proc.terminate()
        self.proc = None
        self.playing = None

    def tick(self):
        if self.proc and self.proc.poll() is not None:
            # track finished: auto-advance
            items = self.lv.items
            if self.playing in items:
                i = items.index(self.playing) + 1
                self.proc = None
                if i < len(items):
                    self.lv.sel = i
                    self.play_file(items[i])
                else:
                    self.playing = None
        active = self.proc is not None and not self.paused
        for i in range(len(self.bars)):
            if active:
                target = random.random() ** 1.6 * (1.0 - i / len(self.bars) * 0.6)
                self.bars[i] += (target - self.bars[i]) * 0.5
            else:
                self.bars[i] *= 0.7
        self.interval = 0.12 if (active or max(self.bars) > 0.01) else 1.0

    def key(self, k):
        if is_enter(k) and self.lv.current:
            self.play_file(self.lv.current)
        elif k == " " and self.proc:
            self.proc.send_signal(signal.SIGCONT if self.paused else signal.SIGSTOP)
            self.paused = not self.paused
        elif k == "s":
            self.stop()
        elif k in ("n", "p") and self.lv.items:
            self.lv.sel = (self.lv.sel + (1 if k == "n" else -1)) % len(self.lv.items)
            self.play_file(self.lv.current)
        elif k in ("+", "=", "-"):
            run(["amixer", "-q", "sset", "Master", "5%+" if k != "-" else "5%-"], timeout=3)
            rc, out = run(["amixer", "sget", "Master"], timeout=3)
            vol = out.split("[")[1].split("]")[0] if "[" in out else "?"
            self.toast("Volume " + vol)
        elif k == "g":
            p = self.os.prompt("Music folder", self.dir)
            if p:
                self.dir = os.path.expanduser(p)
                self.load()
        else:
            return self.lv.key(k)
        return True

    def on_close(self):
        self.stop()

    def draw(self, c):
        A = self.A
        vh = min(10, c.h // 2)
        p = self.panel(c, 0, 0, vh, c.w, "Now playing", True)
        if self.playing:
            name = os.path.splitext(os.path.basename(self.playing))[0]
            p.put(0, 0, ("%s %s" % (GL.pause if self.paused else GL.play, name))[: p.w], A("hi"))
            el = time.time() - self.started
            p.right(0, "%d:%02d" % (el // 60, el % 60), A("dim"))
        else:
            p.put(0, 0, "Nothing playing" + ("" if have("mpg123") else "  (tip: install mpg123 in Packages)"), A("dim"))
        n = min(len(self.bars), p.w // 2)
        gh = p.h - 1
        for i in range(n):
            hgt = self.bars[i] * gh
            for r in range(gh):
                if hgt > r:
                    role = "err" if r > gh * 0.8 else "warn" if r > gh * 0.5 else "acc"
                    p.put(p.h - 1 - r, i * 2 + (p.w - n * 2) // 2, GL.full, A(role))
        q = self.panel(c, vh, 0, c.h - vh, c.w, "%s  (%d tracks)" % (self.dir, len(self.lv.items)))
        if not self.lv.items:
            q.put(0, 0, "No audio files in %s" % self.dir, A("dim"))
            q.put(1, 0, "Copy .mp3/.wav files there or press g to choose a folder.", A("dim"))

        def row(cc, y, x, w, f, sel):
            rel = os.path.relpath(f, self.dir)
            mark = GL.play if f == self.playing else " "
            cc.put(y, x, (" %s %s" % (mark, rel)).ljust(w)[:w], A("sel") if sel else (A("acc") if f == self.playing else A("norm")))
        self.lv.draw(q, 0, 0, q.h, q.w, row, attr_sb=A("box"))
