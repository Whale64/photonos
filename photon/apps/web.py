"""Web: a real web browser (surf, WebKit engine with JavaScript) opened next to the stats panel."""
import os
import re
import shlex
import shutil
from urllib.parse import quote_plus

from .. import gui
from ..core import App, load_json, save_json

SEARCH = "https://duckduckgo.com/?q=%s"
HOME = "https://duckduckgo.com/"
BROWSER_PACKAGES = ["surf", "x11-utils", "xdotool"]   # xprop + xdotool let the address bar talk to surf

# shown in the stats panel while Web is open (surf has no buttons)
KEYS = [("Ctrl+G", "address bar"), ("Ctrl+H", "back"), ("Ctrl+L", "forward"), ("Ctrl+R", "reload"),
        ("Ctrl+F", "find"), ("Ctrl+N", "find next"), ("Ctrl+Sh+K", "zoom in"), ("Ctrl+Sh+J", "zoom out")]


def to_url(text):
    text = text.strip()
    if not text:
        return HOME
    if re.match(r"^[a-z]+://", text, re.I):
        return text
    if " " not in text and (text.startswith("localhost") or re.match(r"^\d+\.\d+\.\d+\.\d+", text)
                            or text.endswith(".local") or ".local:" in text or ".local/" in text):
        return "http://" + text           # things on your own network rarely have https
    if " " not in text and "." in text:
        return "https://" + text
    return SEARCH % quote_plus(text)


class Web(App):
    name = "Web"
    icon = ("█▀▀▀▀█", "█ www█")
    cat = "GUI"
    desc = "Web browser with JavaScript (surf), next to the stats panel"
    singleton = False
    external = False

    def on_focus(self):
        try:
            self.browse()
        finally:
            self.os.close_app(self)

    def browse(self):
        ok, why = gui.status()
        if not ok:
            self.os.message("Can't open Web here", gui.wrap(why), "warn")
            return
        if not (shutil.which("surf") and shutil.which("xprop") and shutil.which("xdotool")):
            if not self.os.confirm("Web needs the surf browser (about 5 MB plus WebKit). Install it?"):
                return
            if self.os.apt_install(BROWSER_PACKAGES) != 0 \
                    or not shutil.which("surf"):
                self.os.toast("Couldn't install surf", "err", 4)
                return
        data = load_json("web.json", {})
        recent = data.get("recent", [])
        text = None
        if recent:
            choice = self.os.choose("Web: where to?", ["Type an address or search..."] + recent[:9])
            if choice is None:
                return
            if choice > 0:
                text = recent[choice - 1]
        if text is None:
            text = self.os.prompt("Website or search", hint="e.g. raspberrypi.com   or   pi 3 overclock")
            if text is None:
                return
        url = to_url(text)
        entry = text.strip() or HOME
        data["recent"] = [entry] + [r for r in recent if r != entry][:19]
        save_json("web.json", data)
        from ..core import data_path
        xid_file = data_path("web-xid")
        try:
            os.remove(xid_file)
        except OSError:
            pass
        # -x makes surf print its window id, which the address bar uses to talk to it
        # (gui.launch also turns off WebKit's GPU paths, which draw blank or misplaced areas on the Pi)
        env = "GDK_BACKEND=x11 WEBKIT_DISABLE_DMABUF_RENDERER=1 WEBKIT_DISABLE_COMPOSITING_MODE=1"
        gui.launch(self.os, "Web", "%s surf -x %s > %s" % (env, shlex.quote(url), shlex.quote(xid_file)),
                   urlbar=xid_file)


APPS = [Web]
