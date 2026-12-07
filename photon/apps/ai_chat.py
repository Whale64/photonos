"""AI Chat: talk to a small language model running on the Pi itself, through Ollama.

Nothing leaves the Pi: Ollama runs the model locally and PhotonOS talks to it on 127.0.0.1:11434.
The two models offered are tiny (about 400 MB each), so they fit in a Pi 3's 1 GB of memory.
"""
import curses
import json
import shutil
import textwrap
import threading
import time
import urllib.error
import urllib.request

from ..core import GL, App, LineEdit, ctrl, is_enter, load_json, save_json
from .system import bg

OLLAMA = "http://127.0.0.1:11434"
MODELS = [
    ("qwen2.5:0.5b", "Qwen 2.5 0.5B", "general chat, questions, writing"),
    ("qwen2.5-coder:0.5b", "Qwen 2.5 Coder 0.5B", "programming help: code, commands, errors"),
]
INSTALL_CMD = "curl -fsSL https://ollama.com/install.sh | sh"
SYSTEM_PROMPT = ("You are a helpful assistant inside PhotonOS, running on a Raspberry Pi. "
                 "Keep answers short and clear.")
MAX_TURNS = 12          # earlier messages are dropped from what the model sees (small context, slow CPU)

# talk to Ollama directly, never through a proxy
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post(path, body, timeout):
    req = urllib.request.Request(OLLAMA + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return _opener.open(req, timeout=timeout)


def _stream(resp):
    """JSON objects from an Ollama streaming response (one per line)."""
    for line in resp:
        line = line.strip()
        if line:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def model_label(name):
    for m, label, _ in MODELS:
        if m == name:
            return label
    return name


class AIChat(App):
    name = "AI Chat"
    icon = ("╭───╮", "│ AI│")
    cat = "Tools"
    desc = "Chat with Qwen 2.5 (0.5B / Coder 0.5B) running on the Pi through Ollama"
    hints = (("Enter", "Send"), ("^O", "Model"), ("^N", "New chat"), ("^X", "Stop"), ("PgUp/Dn", "Scroll"))

    def __init__(self, os_):
        super().__init__(os_)
        data = load_json("ai_chat.json", {})
        if not isinstance(data, dict):
            data = {}
        self.model = data.get("model") if data.get("model") in [m[0] for m in MODELS] else MODELS[0][0]
        msgs = data.get("messages")
        self.messages = [m for m in msgs if isinstance(m, dict) and m.get("role") in ("user", "assistant")
                         and isinstance(m.get("content"), str)] if isinstance(msgs, list) else []
        self.ed = LineEdit(maxlen=2000)
        self.lock = threading.Lock()
        self.state = "checking"       # checking / no-ollama / not-running / no-model / pulling / ready
        self.status = "Checking for Ollama..."
        self.installed = []
        self.busy = False             # a reply is being written
        self.stop = False
        self.pull_pct = None
        self.scroll = 0               # lines scrolled up from the bottom
        self.changed = True
        self._page = 10
        self._started = None
        self._tokens = 0
        self.speed = ""
        bg(self.check)

    @property
    def interval(self):
        return 0.1 if (self.busy or self.state in ("pulling", "checking")) else 1.0

    def title(self):
        return "AI Chat - " + model_label(self.model)

    # ------------------------------------------------------------- Ollama
    def check(self):
        """What's there: Ollama installed? running? the chosen model downloaded?"""
        try:
            with _opener.open(OLLAMA + "/api/tags", timeout=4) as r:
                tags = json.loads(r.read().decode("utf-8", "replace"))
            self.installed = [m.get("name", "") for m in tags.get("models", [])]
            if self.model in self.installed or self.model + ":latest" in self.installed:
                self.state, self.status = "ready", ""
            else:
                self.state = "no-model"
                self.status = "%s isn't downloaded yet - press d to download it (about 400 MB)." % model_label(self.model)
        except (urllib.error.URLError, OSError, ValueError):
            if shutil.which("ollama"):
                self.state = "not-running"
                self.status = "Ollama is installed but not running - press s to start it."
            else:
                self.state = "no-ollama"
                self.status = "Ollama isn't installed - press i to install it."
        self.changed = True

    def install(self):
        if not self.os.confirm("Install Ollama? It downloads the official installer from ollama.com "
                               "(about 50 MB, asks for your password)."):
            return
        self.os.run_external(INSTALL_CMD, shell=True, title="Installing Ollama")
        self.state, self.status = "checking", "Checking for Ollama..."
        bg(self.check)

    def start_service(self):
        self.os.run_external(self.os.sudo(["systemctl", "enable", "--now", "ollama"]), pause=False,
                             title="Starting Ollama")
        self.state, self.status = "checking", "Starting Ollama..."

        def later():
            for _ in range(10):
                time.sleep(1)
                self.check()
                if self.state != "not-running":
                    return
        bg(later)

    def pull(self):
        self.state = "pulling"
        self.pull_pct = 0
        self.status = "Downloading %s..." % model_label(self.model)
        self.changed = True
        try:
            with _post("/api/pull", {"model": self.model, "stream": True}, 60) as r:
                for ev in _stream(r):
                    if ev.get("error"):
                        raise RuntimeError(ev["error"])
                    total, done = ev.get("total"), ev.get("completed")
                    if total and done is not None:
                        self.pull_pct = min(100, done * 100 // max(1, total))
                    self.status = "Downloading %s: %s" % (model_label(self.model), ev.get("status", ""))
                    self.changed = True
            self.pull_pct = None
            self.check()
        except Exception as e:      # noqa: BLE001 - shown to the user
            self.pull_pct = None
            self.state = "no-model"
            self.status = "Download failed (%s) - press d to try again." % str(e)[:80]
            self.changed = True

    def reply(self):
        """Stream the model's answer into the last message."""
        sent = [{"role": "system", "content": SYSTEM_PROMPT}]
        with self.lock:
            sent += [dict(m) for m in self.messages[-MAX_TURNS * 2:]]
            self.messages.append({"role": "assistant", "content": ""})
        self._started, self._tokens = time.time(), 0
        self.speed = "thinking..."
        try:
            body = {"model": self.model, "messages": sent, "stream": True, "keep_alive": "10m",
                    "options": {"num_ctx": 2048}}
            with _post("/api/chat", body, 300) as r:
                for ev in _stream(r):
                    if self.stop:
                        break
                    if ev.get("error"):
                        raise RuntimeError(ev["error"])
                    piece = (ev.get("message") or {}).get("content", "")
                    if piece:
                        with self.lock:
                            self.messages[-1]["content"] += piece
                        self._tokens += 1
                        secs = time.time() - self._started
                        self.speed = "%.1f words/s" % (self._tokens / secs) if secs > 0 else ""
                        self.changed = True
                    if ev.get("done"):
                        break
        except Exception as e:      # noqa: BLE001 - shown to the user
            with self.lock:
                if not self.messages[-1]["content"]:
                    self.messages.pop()
            msg = str(getattr(e, "reason", e))[:100]
            if "memory" in msg.lower():
                msg += " - close other apps (especially Web) and try again"
            self.status = "The model couldn't answer: " + msg
            if isinstance(e, (urllib.error.URLError, ConnectionError)):
                bg(self.check)
        if self.stop:
            with self.lock:
                self.messages[-1]["content"] += " [stopped]"
        self.busy = False
        self.stop = False
        self.save()
        self.changed = True

    # ------------------------------------------------------------- actions
    def save(self):
        with self.lock:
            save_json("ai_chat.json", {"model": self.model, "messages": self.messages[-200:]})

    def send(self):
        text = self.ed.text.strip()
        if not text or self.busy:
            return
        if self.state != "ready":
            self.os.toast(self.status or "Ollama isn't ready yet", "warn")
            return
        with self.lock:
            self.messages.append({"role": "user", "content": text})
        self.ed = LineEdit(maxlen=2000)
        self.scroll = 0
        self.status = ""
        self.busy = True
        bg(self.reply)

    def pick_model(self):
        opts = ["%s  -  %s%s" % (label, what, "" if (m in self.installed or not self.installed) else "  (not downloaded)")
                for m, label, what in MODELS]
        cur = [m[0] for m in MODELS].index(self.model) if self.model in [m[0] for m in MODELS] else 0
        i = self.os.choose("Model", opts, cur)
        if i is None or MODELS[i][0] == self.model:
            return
        self.model = MODELS[i][0]
        self.save()
        self.os.toast("Now using " + model_label(self.model), "ok")
        self.state, self.status = "checking", "Checking for %s..." % model_label(self.model)
        bg(self.check)

    def new_chat(self):
        if self.busy:
            return
        if self.messages and not self.os.confirm("Start a new chat? This one will be cleared."):
            return
        with self.lock:
            self.messages = []
        self.scroll = 0
        self.save()

    def tick(self):
        if self.changed:
            self.changed = False
            return True
        return False

    def key(self, k):
        if is_enter(k):
            self.send()
        elif k == ctrl("x"):
            if self.busy:
                self.stop = True
        elif k == ctrl("o"):
            if not self.busy:
                self.pick_model()
        elif k == ctrl("n"):
            self.new_chat()
        elif k == curses.KEY_PPAGE:
            self.scroll += self._page
        elif k == curses.KEY_NPAGE:
            self.scroll = max(0, self.scroll - self._page)
        elif k in ("i", "s", "d") and not self.ed.text and self.state in ("no-ollama", "not-running", "no-model"):
            if k == "i" and self.state == "no-ollama":
                self.install()
            elif k == "s" and self.state == "not-running":
                self.start_service()
            elif k == "d" and self.state == "no-model":
                bg(self.pull)
            else:
                return self.ed.key(k)
        else:
            return self.ed.key(k)
        return True

    # ------------------------------------------------------------- drawing
    def _lines(self, w):
        """The conversation as (text, role) screen lines."""
        out = []
        with self.lock:
            msgs = [dict(m) for m in self.messages]
        for i, m in enumerate(msgs):
            mine = m["role"] == "user"
            who = "You" if mine else model_label(self.model)
            out.append(("%s %s" % (GL.bullet, who), "acc" if mine else "acc2"))
            text = m["content"]
            if not mine and self.busy and i == len(msgs) - 1:
                text += " _"
            code = False
            for para in text.split("\n"):
                if para.strip().startswith("```"):
                    code = not code
                    out.append(("  " + ("-" * min(20, w - 4)), "dim"))
                    continue
                if code:
                    for j in range(0, max(1, len(para)), max(1, w - 4)):
                        out.append(("    " + para[j: j + w - 4], "acc"))
                    continue
                wrapped = textwrap.wrap(para, max(10, w - 4)) or [""]
                out += [("  " + ln, "norm") for ln in wrapped]
            out.append(("", "norm"))
        return out

    def draw(self, c):
        A = self.A
        top = " AI Chat  %s  %s" % (GL.bullet, model_label(self.model))
        right = (self.speed + "  ") if self.busy else "on this Pi, offline  "
        c.put(0, 0, top.ljust(c.w), A("bar"))
        c.put(0, max(0, c.w - len(right)), right[: c.w], A("bar"))
        body_h = c.h - 5
        self._page = max(1, body_h - 2)
        if not self.messages:
            y = 2
            c.put(y, 2, "Chat with a small AI model that runs right here on the Pi.", A("acc"))
            c.put(y + 2, 4, "Models (Ctrl+O to switch):", A("dim"))
            for i, (m, label, what) in enumerate(MODELS):
                mark = GL.arrow if m == self.model else " "
                c.put(y + 3 + i, 4, "%s %-20s %s" % (mark, label, what), A("norm") if m == self.model else A("dim"))
            c.put(y + 6, 4, "They're small (0.5 billion parameters), so answers are quick but simple.", A("dim"))
            c.put(y + 7, 4, "Nothing you type leaves the Pi.", A("dim"))
        else:
            lines = self._lines(c.w)
            maxscroll = max(0, len(lines) - body_h)
            self.scroll = min(self.scroll, maxscroll)
            start = max(0, len(lines) - body_h - self.scroll)
            for i, (text, role) in enumerate(lines[start: start + body_h]):
                c.put(1 + i, 0, text[: c.w], A(role))
            if self.scroll:
                c.put(1, c.w - 14, " PgDn: newer ", A("barhi"))
        # status line
        if self.pull_pct is not None:
            c.put(c.h - 4, 1, self.status[: c.w - 2], A("dim"))
            c.bar(c.h - 3, 1, c.w - 2, self.pull_pct / 100.0, A("acc"), A("box"))
        elif self.status:
            c.put(c.h - 4, 1, self.status[: c.w - 2], A("warn") if self.state != "ready" else A("err"))
        # input line
        c.put(c.h - 2, 0, (" " + GL.arrow + " ").ljust(3), A("acc"))
        if self.busy:
            c.put(c.h - 2, 3, "writing... (Ctrl+X stops)"[: c.w - 4], A("dim"))
        else:
            self.ed.draw(c, c.h - 2, 3, c.w - 4, A("input"), A("sel"))
            if not self.ed.text:
                c.put(c.h - 2, 4, ("Type a message and press Enter" if self.state == "ready"
                                   else "Type here once the model is ready")[: c.w - 6], A("dim"))


APPS = [AIChat]
