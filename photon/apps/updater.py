"""Updater: checks GitHub releases for a newer PhotonOS and installs it."""
import json
import os
import re
import shutil
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

from .. import core
from ..core import GL, App, ListView, draw_big, big_width, is_enter
from .system import bg

API = "https://api.github.com/repos/%s/releases?per_page=15" % core.REPO
MAIN_TARBALL = "https://github.com/%s/archive/refs/heads/main.tar.gz" % core.REPO
TAGS_API = "https://api.github.com/repos/%s/tags?per_page=15" % core.REPO
UA = {"User-Agent": "PhotonOS-Updater", "Accept": "application/vnd.github+json"}


def parse_version(v):
    """'v1.2.3' -> (1, 2, 3, 1); 'v1.2.3-rc1' -> (1, 2, 3, 0, 1): a pre-release ranks below its release."""
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)(.*)", v or "")
    if not m:
        return (0,)
    nums = [int(n) for n in m.group(1).split(".")[:4]]
    nums += [0] * (4 - len(nums))           # 1.2 == 1.2.0
    suffix = m.group(2).strip()
    if not suffix:
        return tuple(nums) + (1,)
    return tuple(nums) + (0,) + tuple(int(n) for n in re.findall(r"\d+", suffix)[:3])


def is_newer(tag, current):
    return parse_version(tag) > parse_version(current)


def latest_stable(rels):
    """Newest non-prerelease release (rels as returned by fetch_releases), or None."""
    stable = [r for r in rels if not r.get("pre") and parse_version(r["tag"])[4:5] != (0,)]
    return stable[0] if stable else None


def _get_json(url, timeout):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def fetch_releases(timeout=10):
    """Returns (releases, error). releases is newest-first, drafts removed. Version tags (v1.2.3)
    without a GitHub Release count too, with their notes taken from the What's new list."""
    rels, err = _fetch_releases(timeout)
    if err:
        return rels, err
    try:
        tags = _get_json(TAGS_API, timeout)
    except Exception:
        return rels, None
    have = {r["tag"] for r in rels}
    from .. import whatsnew
    notes = {v: (title, items) for v, title, items in whatsnew.RELEASES}
    for t in tags if isinstance(tags, list) else []:
        tag = t.get("name", "")
        if tag in have or not re.match(r"^v?\d+\.\d+", tag):
            continue
        title, items = notes.get(tag.lstrip("v"), ("", []))
        rels.append(dict(tag=tag, name=("%s  %s" % (tag, title)).strip(), body="\n".join("- " + i for i in items),
                         date="", tarball=t.get("tarball_url"), pre=False,
                         url="https://github.com/%s/tree/%s" % (core.REPO, tag)))
    rels.sort(key=lambda r: parse_version(r["tag"]), reverse=True)
    return rels, None


def _fetch_releases(timeout=10):
    try:
        req = urllib.request.Request(API, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return [], "Couldn't see the releases page. The repository may be private."
        if e.code == 403:
            return [], "GitHub is rate-limiting this Pi. Try again in an hour."
        return [], "GitHub returned an error (%d)." % e.code
    except Exception as e:
        return [], "No connection to GitHub (%s)." % type(e).__name__
    rels = []
    for r in data:
        if r.get("draft"):
            continue
        rels.append(dict(tag=r.get("tag_name", "?"), name=r.get("name") or r.get("tag_name", ""),
                         body=(r.get("body") or "").replace("\r", ""), date=(r.get("published_at") or "")[:10],
                         tarball=r.get("tarball_url"), pre=bool(r.get("prerelease")), url=r.get("html_url", "")))
    rels.sort(key=lambda r: parse_version(r["tag"]), reverse=True)
    return rels, None


def _safe_extract(tar, dest):
    dest = os.path.realpath(dest)
    for m in tar.getmembers():
        target = os.path.realpath(os.path.join(dest, m.name))
        if not target.startswith(dest + os.sep) or m.issym() or m.islnk() or m.isdev():
            continue
        tar.extract(m, dest)


class Updater(App):
    name = "Updater"
    icon = ("┌──┐ ", "│▲▲│ ")
    cat = "Settings"
    desc = "Check GitHub for a new PhotonOS release and install it"
    interval = 0.5
    hints = (("c", "Check now"), ("Enter", "Install"), ("Tab", "Releases"), ("m", "Latest code"), ("a", "Auto-check"))

    def __init__(self, os_):
        super().__init__(os_)
        self.releases = []
        self.error = None
        self.checking = False
        self.status = ""
        self.busy = None          # text while downloading
        self.ready = None         # (install.sh path, label) waiting to be run on the main thread
        self.tmp = None
        self.rel_lv = ListView()
        self.notes_top = 0
        self.focus_list = False
        self._new = False
        self.checked_at = None
        self.check()

    # ---------------------------------------------------------------- checking
    def check(self):
        if self.checking:
            return
        self.checking = True

        def work():
            rels, err = fetch_releases()
            self.releases, self.error = rels, err
            self.rel_lv.set(rels, keep=False)
            self.checked_at = time.time()
            self.cfg.data["last_update_check"] = self.checked_at
            stable = latest_stable(rels)
            if stable:
                self.cfg.data["latest_seen"] = stable["tag"]
                self.os.update_available = stable["tag"] if is_newer(stable["tag"], core.VERSION) else None
            self.cfg.save()
            self.checking = False
            self._new = True
        bg(work)

    @property
    def latest(self):
        return latest_stable(self.releases) or (self.releases or [None])[0]

    # ---------------------------------------------------------------- installing
    def start_install(self, url, label):
        if self.busy:
            return
        if not self.os.confirm("Install %s now?" % label):
            return
        self.busy = "Downloading %s..." % label

        def work():
            try:
                tmp = tempfile.mkdtemp(prefix="photon-update-")
                req = urllib.request.Request(url, headers={"User-Agent": "PhotonOS-Updater"})
                path = os.path.join(tmp, "src.tar.gz")
                with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
                    shutil.copyfileobj(r, f)
                self.busy = "Unpacking..."
                with tarfile.open(path) as tar:
                    _safe_extract(tar, tmp)
                script = None
                for root, dirs, files in os.walk(tmp):
                    if "install.sh" in files and os.path.isdir(os.path.join(root, "photon")):
                        script = os.path.join(root, "install.sh")
                        break
                if not script:
                    raise RuntimeError("the download doesn't contain install.sh")
                self.tmp = tmp
                self.ready = (script, label)
            except Exception as e:
                self.os.toast("Update failed: %s" % str(e)[:60], "err", 6)
            finally:
                self.busy = None
                self._new = True
        bg(work)

    def tick(self):
        if self.ready:
            script, label = self.ready
            self.ready = None
            rc = self.os.run_external(["bash", script, "--update"], pause=True, title="Updating to " + label)
            shutil.rmtree(self.tmp or "", ignore_errors=True)
            if rc == 0:
                self.os.update_available = None
                if self.os.confirm("Updated to %s! Restart PhotonOS now?" % label):
                    self.os.restart()
                else:
                    self.os.toast("Restart PhotonOS to use the new version", "ok", 5)
            else:
                self.os.toast("The installer reported a problem (code %s)" % rc, "err", 6)
            return True
        if self._new:
            self._new = False
            return True
        return bool(self.busy or self.checking)

    # ---------------------------------------------------------------- input
    def selected_release(self):
        if self.focus_list and self.rel_lv.current:
            return self.rel_lv.current
        return self.latest

    def key(self, k):
        if k == "c":
            self.check()
        elif k == "a":
            self.cfg["auto_update"] = not self.cfg["auto_update"]
            self.toast("Automatic update checks " + ("on" if self.cfg["auto_update"] else "off"))
        elif k == 9:
            self.focus_list = not self.focus_list
            self.notes_top = 0
        elif k == "m":
            self.start_install(MAIN_TARBALL, "the latest code (main branch)")
        elif is_enter(k) or k == "u":
            rel = self.selected_release()
            if not rel:
                self.toast("No release to install. Press m for the latest code.", "warn")
            elif not is_newer(rel["tag"], core.VERSION) and not self.os.confirm(
                    "%s is not newer than what you have. Install anyway?" % rel["tag"]):
                pass
            else:
                self.start_install(rel["tarball"], "PhotonOS " + rel["tag"])
        elif self.focus_list and self.rel_lv.key(k):
            self.notes_top = 0
        elif k in ("j",) or k == 258:   # KEY_DOWN
            self.notes_top += 1
        elif k in ("k",) or k == 259:   # KEY_UP
            self.notes_top = max(0, self.notes_top - 1)
        else:
            return False
        return True

    # ---------------------------------------------------------------- drawing
    def draw(self, c):
        A = self.A
        top_h = 11
        p = self.panel(c, 0, 0, top_h, c.w, "PhotonOS Updater", True)
        cur = core.VERSION
        scale = 1
        draw_big(p, 1, 1, cur, A("acc"), scale)
        p.put(0, 1, "INSTALLED", A("dim"))
        lx = big_width(cur, scale) + 8
        lat = self.latest
        p.put(0, lx, "LATEST RELEASE", A("dim"))
        if lat:
            tag = lat["tag"].lstrip("vV")
            if all(ch in "0123456789." for ch in tag):
                draw_big(p, 1, lx, tag, A("acc2"), scale)
            else:
                p.put(2, lx, lat["tag"], A("acc2"))
        else:
            p.put(2, lx, "--", A("dim"))
        # status line
        if self.busy:
            spin = "|/-\\"[int(time.time() * 4) % 4]
            msg, role = "%s %s" % (spin, self.busy), "warn"
        elif self.checking:
            msg, role = "Checking GitHub for updates...", "acc"
        elif self.error:
            msg, role = self.error, "err"
        elif not self.releases:
            msg, role = "No releases have been published yet. Press m to get the latest code.", "dim"
        elif is_newer(lat["tag"], cur):
            msg, role = "%s Update available: %s%s. Press Enter to install." % (GL.star, lat["tag"], (" (%s)" % lat["date"]) if lat["date"] else ""), "ok"
        else:
            msg, role = "%s You're up to date." % GL.check, "ok"
        p.put(7, 1, msg[: p.w - 2], A(role))
        info = "repo %s   auto-check %s" % (core.REPO, "on" if self.cfg["auto_update"] else "off")
        if self.checked_at:
            info += "   checked %s" % time.strftime("%H:%M", time.localtime(self.checked_at))
        p.put(8, 1, info[: p.w - 2], A("dim"))
        # buttons
        bx = p.w
        for label, key in ((" Latest code ", "m"), (" Install ", 10), (" Check now ", "c")):
            bx -= len(label) + 2
            if bx > 1:
                p.put(5, bx, label, A("sel") if key == 10 and lat and is_newer(lat["tag"], cur) else A("selbar"))
                p.hit(5, bx, 1, len(label), ("key", key))
        # lower area: releases list + notes
        lh = c.h - top_h
        if lh < 4:
            return
        lw = min(28, c.w // 3)
        q = self.panel(c, top_h, 0, lh, lw, "Releases", self.focus_list)
        if self.releases:
            def row(cc, y, x, w, r, sel):
                mark = GL.bullet if r["tag"].lstrip("vV") == cur.lstrip("vV") else " "
                txt = " %s %-10s %s" % (mark, r["tag"][:10], "pre" if r["pre"] else r["date"][5:])
                cc.put(y, x, txt[:w].ljust(w), A("sel") if (sel and self.focus_list) else
                       A("acc") if mark != " " else A("norm"))
            self.rel_lv.draw(q, 0, 0, q.h, q.w, row, attr_sb=A("box"))
        else:
            q.put(0, 0, "none yet", A("dim"))
        rel = self.selected_release()
        n = self.panel(c, top_h, lw, lh, c.w - lw, "What's new" + (" in " + rel["tag"] if rel else ""))
        if not rel:
            for i, line in enumerate(["Release notes appear here once a release",
                                      "is published on GitHub.", "",
                                      "Tip: m installs the newest code from the",
                                      "main branch even without a release."]):
                n.put(i, 0, line, A("dim"))
            return
        lines = []
        for para in (rel["body"] or "No release notes.").split("\n"):
            para = para.rstrip()
            style = "acc" if para.startswith("#") else "norm"
            text = para.lstrip("# ").replace("**", "")
            if text.startswith(("- ", "* ")):
                text = GL.bullet + " " + text[2:]
            while len(text) > n.w:
                cut = text.rfind(" ", 0, n.w)
                cut = cut if cut > 0 else n.w
                lines.append((text[:cut], style))
                text = "  " + text[cut:].lstrip()
            lines.append((text, style))
        self.notes_top = max(0, min(self.notes_top, len(lines) - n.h))
        for i, (t, style) in enumerate(lines[self.notes_top: self.notes_top + n.h]):
            n.put(i, 0, t, A(style))


APPS = [Updater]
