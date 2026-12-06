"""Games and eye candy: Snake, Blocks, Mines, Pong, Tic-Tac-Toe, Life, Typing test,
Matrix, Starfield, Pipes, Fortune, and the lock-screen clock."""
import curses
import datetime
import math
import random
import time

from ..core import (GL, App, big_width, draw_big, is_back, is_char, is_enter, load_json,
                    save_json)


def record(game, score):
    hs = load_json("highscores.json", {})
    best = max(score, hs.get(game, 0))
    if best != hs.get(game):
        hs[game] = best
        save_json("highscores.json", hs)
    return best


def best(game):
    return load_json("highscores.json", {}).get(game, 0)


DIRS = {curses.KEY_UP: (-1, 0), curses.KEY_DOWN: (1, 0), curses.KEY_LEFT: (0, -1), curses.KEY_RIGHT: (0, 1),
        "w": (-1, 0), "s": (1, 0), "a": (0, -1), "d": (0, 1), "k": (-1, 0), "j": (1, 0), "h": (0, -1), "l": (0, 1)}


# =========================================================================== Snake
class Snake(App):
    name = "Snake"
    icon = ("▄▄▄▄ ", "   ▀█")
    cat = "Fun"
    desc = "Classic snake. Eat, grow, don't bite yourself"
    interval = 0.1
    hints = (("Arrows", "Steer"), ("p", "Pause"), ("r", "Restart"))

    def __init__(self, os_):
        super().__init__(os_)
        self.W, self.H = 30, 18
        self.reset()

    def reset(self):
        cy, cx = self.H // 2, self.W // 2
        self.body = [(cy, cx - i) for i in range(4)]
        self.dir = (0, 1)
        self.queue = []
        self.score = 0
        self.dead = False
        self.paused = False
        self.food = self.spawn()
        self.last = time.time()

    def spawn(self):
        free = [(y, x) for y in range(self.H) for x in range(self.W) if (y, x) not in self.body]
        return random.choice(free) if free else (0, 0)

    def tick(self):
        if self.dead or self.paused:
            return
        speed = max(0.045, 0.12 - self.score * 0.0025)
        if time.time() - self.last < speed:
            return
        self.last = time.time()
        if self.queue:
            nd = self.queue.pop(0)
            if (nd[0] + self.dir[0], nd[1] + self.dir[1]) != (0, 0):
                self.dir = nd
        hy, hx = self.body[0]
        ny, nx = hy + self.dir[0], hx + self.dir[1]
        if not (0 <= ny < self.H and 0 <= nx < self.W) or (ny, nx) in self.body[:-1]:
            self.dead = True
            record("snake", self.score)
            return
        self.body.insert(0, (ny, nx))
        if (ny, nx) == self.food:
            self.score += 1
            self.food = self.spawn()
        else:
            self.body.pop()
        return True

    def key(self, k):
        if k in DIRS:
            if len(self.queue) < 3:
                self.queue.append(DIRS[k])
        elif k == "p":
            self.paused = not self.paused
        elif k == "r" or (self.dead and (is_enter(k) or k == " ")):
            self.reset()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        W = max(10, min(40, (c.w - 4) // 2))
        H = max(8, min(30, c.h - 4))
        if (W, H) != (self.W, self.H) and len(self.body) == 4 and self.score == 0:
            self.W, self.H = W, H
            self.reset()
        ox = (c.w - self.W * 2 - 2) // 2
        oy = (c.h - self.H - 2) // 2 + 1
        c.box(oy, ox, self.H + 2, self.W * 2 + 2, A("box"))
        c.put(oy - 1, ox, "SCORE %d" % self.score, A("acc"))
        c.right(oy - 1, "BEST %d" % max(best("snake"), self.score), A("dim"), ox)
        fy, fx = self.food
        c.put(oy + 1 + fy, ox + 1 + fx * 2, "<>" if GL.mode != "fancy" else "●", A("err"))
        for i, (y, x) in enumerate(self.body):
            c.put(oy + 1 + y, ox + 1 + x * 2, GL.full * 2, A("acc2") if i == 0 else A("acc") if i % 2 else A("ok"))
        if self.dead:
            c.center(oy + self.H // 2, "  GAME OVER  ", A("sel"))
            c.center(oy + self.H // 2 + 1, " Enter to retry ", A("norm"))
        elif self.paused:
            c.center(oy + self.H // 2, "  PAUSED  ", A("selbar"))


# =========================================================================== Blocks
SHAPES = {
    "I": [(0, 0), (0, 1), (0, 2), (0, 3)], "O": [(0, 0), (0, 1), (1, 0), (1, 1)],
    "T": [(0, 1), (1, 0), (1, 1), (1, 2)], "S": [(0, 1), (0, 2), (1, 0), (1, 1)],
    "Z": [(0, 0), (0, 1), (1, 1), (1, 2)], "J": [(0, 0), (1, 0), (1, 1), (1, 2)],
    "L": [(0, 2), (1, 0), (1, 1), (1, 2)],
}
SHAPE_ROLE = {"I": "acc", "O": "warn", "T": "acc2", "S": "ok", "Z": "err", "J": "title", "L": "hi"}


class Blocks(App):
    name = "Blocks"
    icon = (" ██  ", "████ ")
    cat = "Fun"
    desc = "Falling blocks puzzle with ghost piece and levels"
    interval = 0.05
    hints = (("Left/Right", "Move"), ("Up/x", "Rotate"), ("Down", "Soft drop"), ("Space", "Drop"), ("c", "Hold"), ("p", "Pause"))
    BW, BH = 10, 20

    def __init__(self, os_):
        super().__init__(os_)
        self.reset()

    def reset(self):
        self.board = [[None] * self.BW for _ in range(self.BH)]
        self.bag = []
        self.next = self.draw_piece()
        self.hold = None
        self.can_hold = True
        self.score = self.lines = 0
        self.level = 1
        self.over = False
        self.paused = False
        self.spawn()

    def draw_piece(self):
        if not self.bag:
            self.bag = list(SHAPES)
            random.shuffle(self.bag)
        return self.bag.pop()

    def spawn(self, kind=None):
        self.kind = kind or self.next
        if not kind:
            self.next = self.draw_piece()
        self.cells = list(SHAPES[self.kind])
        self.py, self.px = 0, 3
        self.last = time.time()
        if not self.fits(self.cells, self.py, self.px):
            self.over = True
            record("blocks", self.score)

    def fits(self, cells, py, px):
        for y, x in cells:
            yy, xx = py + y, px + x
            if xx < 0 or xx >= self.BW or yy >= self.BH:
                return False
            if yy >= 0 and self.board[yy][xx]:
                return False
        return True

    def rotate(self):
        if self.kind == "O":
            return
        mx = max(max(y, x) for y, x in self.cells)
        rot = [(x, mx - y) for y, x in self.cells]
        miny = min(y for y, x in rot)
        minx = min(x for y, x in rot)
        rot = [(y - miny, x - minx) for y, x in rot]
        for dx in (0, -1, 1, -2, 2):
            if self.fits(rot, self.py, self.px + dx):
                self.cells, self.px = rot, self.px + dx
                return

    def lock(self):
        for y, x in self.cells:
            if self.py + y >= 0:
                self.board[self.py + y][self.px + x] = self.kind
        full = [i for i, row in enumerate(self.board) if all(row)]
        for i in full:
            del self.board[i]
            self.board.insert(0, [None] * self.BW)
        n = len(full)
        self.lines += n
        self.score += [0, 100, 300, 500, 800][n] * self.level
        self.level = 1 + self.lines // 10
        self.can_hold = True
        self.spawn()

    def tick(self):
        if self.over or self.paused:
            return
        gravity = max(0.05, 0.8 * (0.85 ** (self.level - 1)))
        if time.time() - self.last >= gravity:
            self.last = time.time()
            if self.fits(self.cells, self.py + 1, self.px):
                self.py += 1
            else:
                self.lock()
            return True

    def key(self, k):
        if self.over:
            if k in ("r", " ") or is_enter(k):
                self.reset()
                return True
            return False
        if k == "p":
            self.paused = not self.paused
        elif self.paused:
            return False
        elif k in (curses.KEY_LEFT, "h", "a"):
            if self.fits(self.cells, self.py, self.px - 1):
                self.px -= 1
        elif k in (curses.KEY_RIGHT, "l", "d"):
            if self.fits(self.cells, self.py, self.px + 1):
                self.px += 1
        elif k in (curses.KEY_UP, "x", "k", "w"):
            self.rotate()
        elif k in (curses.KEY_DOWN, "j", "s"):
            if self.fits(self.cells, self.py + 1, self.px):
                self.py += 1
                self.score += 1
        elif k == " ":
            while self.fits(self.cells, self.py + 1, self.px):
                self.py += 1
                self.score += 2
            self.lock()
        elif k == "c" and self.can_hold:
            old = self.hold
            self.hold = self.kind
            self.can_hold = False
            self.spawn(old) if old else self.spawn()
            self.can_hold = False
        elif k == "r":
            self.reset()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        bw = self.BW * 2 + 2
        ox = (c.w - bw - 18) // 2
        oy = max(0, (c.h - self.BH - 2) // 2)
        c.box(oy, ox, self.BH + 2, bw, A("box"))
        cell = GL.full * 2
        for y, row in enumerate(self.board):
            for x, v in enumerate(row):
                if v:
                    c.put(oy + 1 + y, ox + 1 + x * 2, cell, A(SHAPE_ROLE[v]))
                else:
                    c.put(oy + 1 + y, ox + 1 + x * 2, " " + GL.dot, A("box"))
        if not self.over:
            gy = self.py
            while self.fits(self.cells, gy + 1, self.px):
                gy += 1
            for y, x in self.cells:
                if gy + y >= 0:
                    c.put(oy + 1 + gy + y, ox + 1 + (self.px + x) * 2, GL.light * 2, A("dim"))
            for y, x in self.cells:
                if self.py + y >= 0:
                    c.put(oy + 1 + self.py + y, ox + 1 + (self.px + x) * 2, cell, A(SHAPE_ROLE[self.kind]))
        sx = ox + bw + 2
        c.put(oy, sx, "NEXT", A("dim"))
        for y, x in SHAPES[self.next]:
            c.put(oy + 1 + y, sx + x * 2, cell, A(SHAPE_ROLE[self.next]))
        c.put(oy + 4, sx, "HOLD", A("dim"))
        if self.hold:
            for y, x in SHAPES[self.hold]:
                c.put(oy + 5 + y, sx + x * 2, cell, A(SHAPE_ROLE[self.hold]))
        for i, (k, v) in enumerate([("SCORE", self.score), ("LINES", self.lines), ("LEVEL", self.level),
                                    ("BEST", max(best("blocks"), self.score))]):
            c.put(oy + 8 + i * 2, sx, k, A("dim"))
            c.put(oy + 9 + i * 2, sx, str(v), A("acc"))
        if self.over:
            c.put(oy + self.BH // 2, ox + 4, " GAME OVER ", A("sel"))
            c.put(oy + self.BH // 2 + 1, ox + 3, " Enter: again ", A("norm"))
        elif self.paused:
            c.put(oy + self.BH // 2, ox + 6, " PAUSED ", A("selbar"))


# =========================================================================== Mines
class Mines(App):
    name = "Mines"
    icon = ("[1][ ]", "[*][2]")
    cat = "Fun"
    desc = "Find the mines without blowing up"
    interval = 1.0
    hints = (("Arrows", "Move"), ("Space", "Reveal"), ("f", "Flag"), ("1/2/3", "Difficulty"), ("r", "New"))
    LEVELS = [(9, 9, 10), (16, 12, 30), (24, 16, 70)]

    def __init__(self, os_):
        super().__init__(os_)
        self.level = 1
        self.reset()

    def reset(self):
        self.W, self.H, self.N = self.LEVELS[self.level]
        self.mines = set()
        self.open = set()
        self.flags = set()
        self.cy, self.cx = self.H // 2, self.W // 2
        self.state = "ready"
        self.t0 = None
        self.t1 = None

    def neighbors(self, y, x):
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if (dy or dx) and 0 <= y + dy < self.H and 0 <= x + dx < self.W:
                    yield y + dy, x + dx

    def count(self, y, x):
        return sum(1 for p in self.neighbors(y, x) if p in self.mines)

    def place(self, sy, sx):
        safe = {(sy, sx)} | set(self.neighbors(sy, sx))
        cells = [(y, x) for y in range(self.H) for x in range(self.W) if (y, x) not in safe]
        self.mines = set(random.sample(cells, self.N))

    def reveal(self, y, x):
        if (y, x) in self.flags or (y, x) in self.open:
            return
        if self.state == "ready":
            self.place(y, x)
            self.state = "play"
            self.t0 = time.time()
        if (y, x) in self.mines:
            self.state = "lost"
            self.t1 = time.time()
            return
        stack = [(y, x)]
        while stack:
            p = stack.pop()
            if p in self.open:
                continue
            self.open.add(p)
            if self.count(*p) == 0:
                stack.extend(q for q in self.neighbors(*p) if q not in self.open and q not in self.flags)
        if len(self.open) == self.W * self.H - self.N:
            self.state = "won"
            self.t1 = time.time()
            secs = int(self.t1 - self.t0)
            hs = load_json("highscores.json", {})
            key = "mines%d" % self.level
            if key not in hs or secs < hs[key]:
                hs[key] = secs
                save_json("highscores.json", hs)
                self.toast("New best time: %ds" % secs, "ok")

    def click(self, y, x, right):
        self.cy, self.cx = y, x
        self.key("f" if right else " ")

    def key(self, k):
        if k in DIRS and k not in ("s", "d", "a", "w"):
            dy, dx = DIRS[k]
            self.cy = (self.cy + dy) % self.H
            self.cx = (self.cx + dx) % self.W
        elif k == "r":
            self.reset()
        elif is_char(k) and k in "123":
            self.level = int(k) - 1
            self.reset()
        elif self.state in ("lost", "won"):
            if is_enter(k) or k == " ":
                self.reset()
            else:
                return False
        elif k == " " or is_enter(k):
            p = (self.cy, self.cx)
            if p in self.open:  # chord
                if sum(1 for q in self.neighbors(*p) if q in self.flags) == self.count(*p):
                    for q in self.neighbors(*p):
                        self.reveal(*q)
            else:
                self.reveal(*p)
        elif k == "f":
            p = (self.cy, self.cx)
            if p not in self.open:
                self.flags ^= {p}
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        cw = 3
        bw = self.W * cw + 2
        ox = (c.w - bw) // 2
        oy = max(1, (c.h - self.H - 3) // 2)
        el = int((self.t1 or time.time()) - self.t0) if self.t0 else 0
        c.put(oy - 1, ox, "MINES %d" % (self.N - len(self.flags)), A("err"))
        c.right(oy - 1, "TIME %03d" % el, A("acc"), c.w - ox - bw)
        c.box(oy, ox, self.H + 2, bw, A("box"))
        colors = {1: "acc", 2: "ok", 3: "err", 4: "acc2", 5: "warn", 6: "title", 7: "hi", 8: "dim"}
        for y in range(self.H):
            for x in range(self.W):
                p = (y, x)
                cur = p == (self.cy, self.cx)
                if p in self.open:
                    n = self.count(y, x)
                    txt, role = (" %d " % n, colors[n]) if n else ("   ", "norm")
                elif self.state == "lost" and p in self.mines:
                    txt, role = (" * ", "err")
                elif p in self.flags:
                    txt, role = (" F " if GL.mode != "fancy" else " ⚑ ", "warn")
                else:
                    txt, role = (" " + GL.light + " ", "box")
                c.put(oy + 1 + y, ox + 1 + x * cw, txt, A("sel") if cur else A(role))
                c.hit(oy + 1 + y, ox + 1 + x * cw, 1, cw, ("call", lambda r, y=y, x=x: self.click(y, x, r), True))
        msg = {"ready": "Space to reveal, f to flag", "play": "", "lost": "BOOM! Enter for a new game",
               "won": "Cleared in %ds! Enter for a new game" % el}[self.state]
        best_t = load_json("highscores.json", {}).get("mines%d" % self.level)
        c.center(oy + self.H + 2, msg or ("best %ss" % best_t if best_t else ""), A("err") if self.state == "lost" else A("ok") if self.state == "won" else A("dim"))


# =========================================================================== Pong
class Pong(App):
    name = "Pong"
    icon = ("|  o ", "|   |")
    cat = "Fun"
    desc = "Paddle duel against the CPU. First to 7"
    interval = 0.03
    hints = (("Up/Down", "Paddle"), ("p", "Pause"), ("r", "Restart"))

    def __init__(self, os_):
        super().__init__(os_)
        self.W, self.H = 60, 20
        self.reset()

    def reset(self):
        self.p1 = self.p2 = self.H / 2
        self.s1 = self.s2 = 0
        self.serve(1)
        self.paused = False
        self.over = None

    def serve(self, d):
        self.bx, self.by = self.W / 2, self.H / 2
        ang = random.uniform(-0.6, 0.6)
        sp = 0.9
        self.vx, self.vy = sp * d, sp * math.sin(ang)
        self.wait = time.time() + 0.8
        self.last = time.time()

    def tick(self):
        now = time.time()
        dt = min(0.1, now - self.last) * 30
        self.last = now
        if self.paused or self.over or now < self.wait:
            return
        ph = 4
        # cpu
        target = self.by if self.vx > 0 else self.H / 2
        self.p2 += max(-0.55, min(0.55, (target - self.p2) * 0.12)) * dt
        self.bx += self.vx * dt
        self.by += self.vy * dt
        if self.by < 0:
            self.by, self.vy = -self.by, -self.vy
        if self.by > self.H - 1:
            self.by, self.vy = 2 * (self.H - 1) - self.by, -self.vy
        if self.bx <= 2 and abs(self.by - self.p1) <= ph / 2 + 0.5 and self.vx < 0:
            self.vx = -self.vx * 1.05
            self.vy += (self.by - self.p1) * 0.25
            self.bx = 2.0          # back in front of the paddle, so a slow frame can't also score
        if self.bx >= self.W - 3 and abs(self.by - self.p2) <= ph / 2 + 0.5 and self.vx > 0:
            self.vx = -self.vx * 1.05
            self.vy += (self.by - self.p2) * 0.25
            self.bx = self.W - 3.0
        self.vx = max(-2.2, min(2.2, self.vx))
        if self.bx < 0:
            self.s2 += 1
            self.serve(1)
        elif self.bx > self.W:
            self.s1 += 1
            self.serve(-1)
        if self.s1 >= 7 or self.s2 >= 7:
            self.over = "YOU WIN!" if self.s1 > self.s2 else "CPU WINS"

    def key(self, k):
        if k in (curses.KEY_UP, "w", "k"):
            self.p1 = max(2, self.p1 - 1.5)
        elif k in (curses.KEY_DOWN, "s", "j"):
            self.p1 = min(self.H - 2, self.p1 + 1.5)
        elif k == "p":
            self.paused = not self.paused
        elif k == "r" or (self.over and (is_enter(k) or k == " ")):
            self.reset()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        W = max(30, min(100, c.w - 4))
        H = max(10, min(30, c.h - 4))
        if (W, H) != (self.W, self.H):
            self.W, self.H = W, H
            self.p1 = self.p2 = H / 2
            self.bx, self.by = W / 2, H / 2
        ox = (c.w - self.W - 2) // 2
        oy = (c.h - self.H - 2) // 2 + 1
        c.box(oy, ox, self.H + 2, self.W + 2, A("box"))
        for y in range(0, self.H, 2):
            c.put(oy + 1 + y, ox + 1 + self.W // 2, GL.v, A("box"))
        sc = "%d  %d" % (self.s1, self.s2)
        c.put(oy - 1, ox + self.W // 2 - len(sc) // 2 + 1, sc, A("acc"))
        c.put(oy - 1, ox, "YOU", A("acc2"))
        c.right(oy - 1, "CPU", A("acc2"), c.w - ox - self.W - 2)
        for i in range(-2, 2):
            c.put(oy + 1 + int(self.p1) + i, ox + 2, GL.full, A("acc2"))
            c.put(oy + 1 + int(self.p2) + i, ox + self.W - 1, GL.full, A("acc"))
        if 0 <= self.bx < self.W:
            c.put(oy + 1 + int(round(self.by)), ox + 1 + int(self.bx), "●" if GL.mode == "fancy" else "O", A("hi"))
        if self.over:
            c.center(oy + self.H // 2, "  %s  " % self.over, A("sel"))
            c.center(oy + self.H // 2 + 2, "Enter to play again", A("dim"))
        elif self.paused:
            c.center(oy + self.H // 2, "  PAUSED  ", A("selbar"))


# =========================================================================== Tic-Tac-Toe
LINES3 = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]


def winner(b):
    for a, b2, c in LINES3:
        if b[a] and b[a] == b[b2] == b[c]:
            return b[a]
    return "draw" if all(b) else None


def minimax(b, me, turn):
    w = winner(b)
    if w == me:
        return 1, None
    if w == "draw":
        return 0, None
    if w:
        return -1, None
    best_ = (-2, None) if turn == me else (2, None)
    other = "O" if turn == "X" else "X"
    for i in range(9):
        if not b[i]:
            b[i] = turn
            sc, _ = minimax(b, me, other)
            b[i] = None
            if (turn == me and sc > best_[0]) or (turn != me and sc < best_[0]):
                best_ = (sc, i)
    return best_


class TicTacToe(App):
    name = "Tic-Tac-Toe"
    icon = ("X|O|X", "O|X|O")
    cat = "Fun"
    desc = "Beat the unbeatable AI, or play a friend"
    interval = 1.0
    hints = (("Arrows", "Move"), ("Enter", "Place"), ("m", "Mode"), ("r", "Reset"))

    def __init__(self, os_):
        super().__init__(os_)
        self.vs_ai = True
        self.stats = {"X": 0, "O": 0, "draw": 0}
        self.reset()

    def reset(self):
        self.b = [None] * 9
        self.turn = "X"
        self.cur = 4
        self.done = None

    def click(self, i):
        self.cur = i
        if self.done:
            self.reset()
        else:
            self.place(i)

    def place(self, i):
        if self.b[i] or self.done:
            return
        self.b[i] = self.turn
        self.turn = "O" if self.turn == "X" else "X"
        self.done = winner(self.b)
        if self.done:
            self.stats[self.done] += 1
        elif self.vs_ai and self.turn == "O":
            if self.b.count(None) == 8 and random.random() < 0.3:
                mv = random.choice([j for j in range(9) if not self.b[j]])
            else:
                _, mv = minimax(self.b, "O", "O")
            self.place(mv)

    def key(self, k):
        if k in DIRS:
            dy, dx = DIRS[k]
            r, c = divmod(self.cur, 3)
            self.cur = ((r + dy) % 3) * 3 + (c + dx) % 3
        elif is_char(k) and k in "123456789":
            self.place(int(k) - 1)
        elif is_enter(k) or k == " ":
            if self.done:
                self.reset()
            else:
                self.place(self.cur)
        elif k == "m":
            self.vs_ai = not self.vs_ai
            self.reset()
        elif k == "r":
            self.reset()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        cw, ch = 9, 5
        bw, bh = cw * 3 + 2, ch * 3 + 2
        ox, oy = (c.w - bw) // 2, max(1, (c.h - bh) // 2)
        X = ["\\   /", "  X  ", "/   \\"] if GL.mode != "fancy" else ["╲   ╱", "  ╳  ", "╱   ╲"]
        O = [" .-. ", "(   )", " '-' "] if GL.mode != "fancy" else ["╭───╮", "│   │", "╰───╯"]
        for i in range(9):
            r, col = divmod(i, 3)
            y, x = oy + r * (ch + 1), ox + col * (cw + 1)
            if i == self.cur and not self.done:
                c.clear_rect(y, x, ch, cw, A("bar"))
            c.hit(y, x, ch, cw, ("call", lambda i=i: self.click(i)))
            v = self.b[i]
            if v:
                art = X if v == "X" else O
                for j, line in enumerate(art):
                    c.put(y + 1 + j, x + 2, line, A("acc") if v == "X" else A("acc2"))
        for i in (1, 2):
            c.hline(oy + i * (ch + 1) - 1, ox, bw, A("box"))
            c.vline(oy, ox + i * (cw + 1) - 1, bh, A("box"))
        msg = ("%s wins!" % self.done if self.done in ("X", "O") else "Draw!") if self.done else "%s to move" % self.turn
        c.center(oy - 1 if oy > 1 else 0, msg, A("hi"))
        c.center(oy + bh + 1, "mode: %s   X %d  O %d  draws %d" % ("vs AI" if self.vs_ai else "2 players",
                                                                   self.stats["X"], self.stats["O"], self.stats["draw"]), A("dim"))


# =========================================================================== Life
class Life(App):
    name = "Life"
    icon = (" ▄█ ", "█▀ █")
    cat = "Fun"
    desc = "Conway's Game of Life in double resolution"
    interval = 0.1
    hints = (("Space", "Run/Pause"), ("n", "Step"), ("r", "Random"), ("c", "Clear"), ("g", "Glider gun"),
             ("Enter", "Toggle cell"), ("+/-", "Speed"))

    def __init__(self, os_):
        super().__init__(os_)
        self.W = self.H = 0
        self.grid = set()
        self.running = True
        self.gen = 0
        self.speed = 0.1
        self.last = 0
        self.cy = self.cx = 5

    def resize(self, w, h):
        if (w, h) != (self.W, self.H):
            self.W, self.H = w, h
            if not self.grid:
                self.randomize()

    def randomize(self):
        self.grid = {(y, x) for y in range(self.H) for x in range(self.W) if random.random() < 0.22}
        self.gen = 0

    def gun(self):
        pat = ["........................O", "......................O.O",
               "............OO......OO............OO", "...........O...O....OO............OO",
               "OO........O.....O...OO", "OO........O...O.OO....O.O", "..........O.....O.......O",
               "...........O...O", "............OO"]
        self.grid = {(y + 2, x + 2) for y, row in enumerate(pat) for x, ch in enumerate(row) if ch == "O"}
        self.gen = 0

    def step(self):
        counts = {}
        W, H = self.W, self.H
        for (y, x) in self.grid:
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy or dx:
                        p = ((y + dy) % H, (x + dx) % W)
                        counts[p] = counts.get(p, 0) + 1
        g = self.grid
        self.grid = {p for p, n in counts.items() if n == 3 or (n == 2 and p in g)}
        self.gen += 1

    def tick(self):
        if self.running and self.W and time.time() - self.last >= self.speed:
            self.last = time.time()
            self.step()

    def key(self, k):
        if k == " ":
            self.running = not self.running
        elif k == "n":
            self.step()
        elif k == "r":
            self.randomize()
        elif k == "c":
            self.grid = set()
            self.gen = 0
            self.running = False
        elif k == "g":
            self.gun()
        elif k in ("+", "="):
            self.speed = max(0.02, self.speed / 1.5)
        elif k == "-":
            self.speed = min(2.0, self.speed * 1.5)
        elif k in DIRS:
            dy, dx = DIRS[k]
            self.cy = (self.cy + dy) % max(1, self.H)
            self.cx = (self.cx + dx) % max(1, self.W)
        elif is_enter(k):
            self.grid ^= {(self.cy, self.cx)}
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        self.resize(c.w, (c.h - 1) * 2)
        g = self.grid
        top, bot, full = GL.htop, GL.hbot, GL.full
        attr = A("acc")
        for r in range(c.h - 1):
            y0, y1 = r * 2, r * 2 + 1
            row = []
            for x in range(self.W):
                a, b = (y0, x) in g, (y1, x) in g
                row.append(full if a and b else top if a else bot if b else " ")
            c.put(r, 0, "".join(row), attr)
        if not self.running:
            r = self.cy // 2
            c.put(r, self.cx, "+", A("sel"))
        c.put(c.h - 1, 0, (" gen %d  cells %d  %s  speed %.2fs " % (self.gen, len(g), "running" if self.running else "paused", self.speed)).ljust(c.w), A("bar"))


# =========================================================================== Typing test
TYPE_WORDS = ("the of and to in is you that it he was for on are as with his they at be this have from or one "
              "had by word but not what all were we when your can said there use an each which she do how their "
              "if will up other about out many then them these so some her would make like him into time has look "
              "two more write go see number no way could people my than first water been call who oil its now find "
              "long down day did get come made may part pi photon light speed shell code byte pixel signal kernel "
              "linux green orbit system power future simple quick bright terminal").split()


class TypeTest(App):
    name = "Typing Test"
    icon = ("[asdf]", "[jkl;]")
    cat = "Fun"
    desc = "How fast can you type? 30 second WPM test"
    interval = 0.25
    hints = (("type", "Go"), ("Tab", "Restart"), ("1/2/3", "15/30/60s"))

    def __init__(self, os_):
        super().__init__(os_)
        self.dur = 30
        self.reset()

    def reset(self):
        self.words = [random.choice(TYPE_WORDS) for _ in range(300)]
        self.typed = [""]
        self.t0 = None
        self.done = False
        self.result = None

    def tick(self):
        if self.t0 and not self.done and time.time() - self.t0 >= self.dur:
            self.finish()

    def finish(self):
        self.done = True
        correct_chars = 0
        correct_words = 0
        total = 0
        for i, t in enumerate(self.typed[:-1] if self.typed[-1] == "" else self.typed):
            total += len(t) + 1
            if t == self.words[i]:
                correct_words += 1
                correct_chars += len(t) + 1
        wpm = correct_chars / 5 / (self.dur / 60)
        acc = 100 * correct_chars / total if total else 0
        self.result = (wpm, acc, correct_words)
        best_ = record("wpm%d" % self.dur, int(wpm))
        if int(wpm) >= best_ and wpm > 0:
            self.toast("New personal best!", "ok")

    def key(self, k):
        if k == 9:
            self.reset()
            return True
        if self.done:
            if is_char(k) and k in "123":
                self.dur = {"1": 15, "2": 30, "3": 60}[k]
                self.reset()
            elif is_enter(k):
                self.reset()
            return True
        if not self.t0 and is_char(k) and k in "123" and self.typed == [""]:
            self.dur = {"1": 15, "2": 30, "3": 60}[k]
            return True
        if is_char(k):
            if self.t0 is None:
                self.t0 = time.time()
            if k == " ":
                if self.typed[-1]:
                    self.typed.append("")
            else:
                self.typed[-1] += k
            return True
        if is_back(k):
            if self.typed[-1]:
                self.typed[-1] = self.typed[-1][:-1]
            elif len(self.typed) > 1:
                self.typed.pop()
            return True
        return False

    def draw(self, c):
        A = self.A
        left = self.dur - (time.time() - self.t0) if self.t0 else self.dur
        if self.done:
            wpm, acc, cw = self.result
            y = max(1, c.h // 2 - 6)
            txt = "%d" % wpm
            draw_big(c, y, (c.w - big_width(txt, 2)) // 2, txt, A("acc"), 2)
            c.center(y + 6, "WORDS PER MINUTE", A("acc2"))
            c.center(y + 8, "accuracy %.0f%%   correct words %d   test %ds" % (acc, cw, self.dur), A("hi"))
            c.center(y + 9, "best %d wpm" % best("wpm%d" % self.dur), A("dim"))
            c.center(y + 11, "Enter: again   1/2/3: 15/30/60s", A("dim"))
            return
        c.center(1, "%ds" % max(0, math.ceil(left)), A("acc") if self.t0 else A("dim"))
        w = min(c.w - 6, 70)
        x0 = (c.w - w) // 2
        y, x = 4, 0
        lines = []
        line = []
        lw = 0
        for i, word in enumerate(self.words):
            if lw + len(word) + 1 > w:
                lines.append(line)
                line, lw = [], 0
            line.append(i)
            lw += len(word) + 1
            if len(lines) > 40:
                break
        cur = len(self.typed) - 1
        cur_line = next((li for li, l in enumerate(lines) if cur in l), 0)
        start = max(0, cur_line - 1)
        for li, l in enumerate(lines[start: start + 4]):
            xx = x0
            for i in l:
                word = self.words[i]
                if i < cur:
                    role = "ok" if self.typed[i] == word else "err"
                    c.put(y + li * 2, xx, word, A(role))
                elif i == cur:
                    t = self.typed[i]
                    for j, ch in enumerate(word):
                        if j < len(t):
                            role = "hi" if t[j] == ch else "err"
                        else:
                            role = "dim"
                        c.put(y + li * 2, xx + j, ch, A(role))
                    if len(t) > len(word):
                        c.put(y + li * 2, xx + len(word), t[len(word):], A("err"))
                    cp = min(len(t), len(word) + 3)
                    c.put(y + li * 2 + 1, xx + cp, GL.up, A("acc"))
                else:
                    c.put(y + li * 2, xx, word, A("dim"))
                xx += len(word) + 1
        if not self.t0:
            c.center(y + 10, "start typing to begin  -  1/2/3 for 15/30/60 seconds", A("dim"))


# =========================================================================== Matrix
class Matrix(App):
    name = "Matrix"
    icon = ("1 0 1", " 0 1 ")
    cat = "Fun"
    desc = "Digital rain (also a screensaver)"
    interval = 0.06
    CHARS = "0123456789ABCDEF$#@%&*+=<>?/\\|abcdefxyz"

    def __init__(self, os_):
        super().__init__(os_)
        self.cols = []
        self.size = (0, 0)
        self.saver_mode = False

    def init(self, w, h):
        self.size = (w, h)
        self.cols = [self.new_drop(h, True) for _ in range(w)]

    def new_drop(self, h, scatter=False):
        return [random.uniform(-h, 0) if scatter else random.uniform(-h / 2, 0), random.uniform(0.3, 1.1),
                random.randint(5, max(6, h // 2)), [random.choice(self.CHARS) for _ in range(h + 1)]]

    def tick(self):
        h = self.size[1]
        for i, d in enumerate(self.cols):
            d[0] += d[1]
            if d[0] - d[2] > h:
                self.cols[i] = self.new_drop(h)
            elif random.random() < 0.05:
                d[3][random.randrange(len(d[3]))] = random.choice(self.CHARS)

    def draw(self, c):
        A = self.A
        if self.size != (c.w, c.h):
            self.init(c.w, c.h)
        hi, acc, dim = A("hi"), A("ok"), A("dim")
        for x, (y, sp, ln, chars) in enumerate(self.cols):
            if x % 2:
                continue
            head = int(y)
            for j in range(ln):
                yy = head - j
                if 0 <= yy < c.h:
                    c.put(yy, x, chars[yy], hi if j == 0 else acc if j < ln * 0.6 else dim)


# =========================================================================== Starfield
class Starfield(App):
    name = "Starfield"
    icon = (" . * ", "*  . ")
    cat = "Fun"
    desc = "Warp through space (also a screensaver)"
    interval = 0.04
    hints = (("+/-", "Warp speed"),)

    def __init__(self, os_):
        super().__init__(os_)
        self.stars = [self.new() for _ in range(160)]
        self.speed = 0.02
        self.saver_mode = False

    @staticmethod
    def new(z=None):
        return [random.uniform(-1, 1), random.uniform(-1, 1), z if z is not None else random.uniform(0.05, 1)]

    def tick(self):
        for s in self.stars:
            s[2] -= self.speed
            if s[2] <= 0.02:
                s[:] = self.new(1.0)

    def key(self, k):
        if k in ("+", "="):
            self.speed = min(0.1, self.speed * 1.4)
        elif k == "-":
            self.speed = max(0.002, self.speed / 1.4)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        cx, cy = c.w / 2, c.h / 2
        chars = ("·", "∙", "•", "*") if GL.mode == "fancy" else (".", ".", "+", "*")
        roles = (A("dim"), A("norm"), A("acc"), A("hi"))
        for x, y, z in self.stars:
            sx = int(cx + x / z * cx * 0.9)
            sy = int(cy + y / z * cy * 0.9)
            if 0 <= sx < c.w and 0 <= sy < c.h:
                b = min(3, int((1 - z) * 4))
                c.put(sy, sx, chars[b], roles[b])
        if self.saver_mode:
            t = datetime.datetime.now().strftime("%H:%M")
            c.put(c.h - 2, c.w - len(t) - 3, t, A("dim"))


# =========================================================================== Pipes
class Pipes(App):
    name = "Pipes"
    icon = ("┌──┐ ", "│  └─")
    cat = "Fun"
    desc = "Retro growing pipes screensaver"
    interval = 0.03

    def __init__(self, os_):
        super().__init__(os_)
        self.cells = {}
        self.size = (0, 0)
        self.saver_mode = False
        self.walkers = []

    def reset(self, w, h):
        self.size = (w, h)
        self.cells = {}
        roles = ["acc", "acc2", "ok", "warn", "err", "title"]
        self.walkers = [[random.randrange(h), random.randrange(w), random.choice([(0, 1), (1, 0), (0, -1), (-1, 0)]),
                         random.choice(roles)] for _ in range(3)]

    def tick(self):
        w, h = self.size
        if not w:
            return
        if len(self.cells) > w * h * 0.6:
            self.reset(w, h)
        V, H = (GL.vv, GL.hh)
        corners = {((-1, 0), (0, 1)): "┌", ((-1, 0), (0, -1)): "┐", ((1, 0), (0, 1)): "└", ((1, 0), (0, -1)): "┘",
                   ((0, 1), (1, 0)): "┐", ((0, 1), (-1, 0)): "┘", ((0, -1), (1, 0)): "┌", ((0, -1), (-1, 0)): "└"}
        for wk in self.walkers:
            for _ in range(2):
                y, x, d, role = wk
                nd = d
                if random.random() < 0.12:
                    nd = random.choice([(d[1], d[0]), (-d[1], -d[0])])
                ch = (V if d[0] else H) if nd == d else corners.get((d, nd), "+")
                self.cells[(y, x)] = (ch, role)
                y, x = (y + nd[0]) % h, (x + nd[1]) % w
                wk[:] = [y, x, nd, role]
                if random.random() < 0.004:
                    wk[3] = random.choice(["acc", "acc2", "ok", "warn", "err", "title"])

    def draw(self, c):
        if self.size != (c.w, c.h):
            self.reset(c.w, c.h)
        A = self.A
        for (y, x), (ch, role) in self.cells.items():
            c.put(y, x, ch, A(role))


# =========================================================================== Fortune
FORTUNES = [
    "The best way to predict the future is to invent it. - Alan Kay",
    "Talk is cheap. Show me the code. - Linus Torvalds",
    "Simplicity is prerequisite for reliability. - Edsger Dijkstra",
    "Any sufficiently advanced technology is indistinguishable from magic. - Arthur C. Clarke",
    "First, solve the problem. Then, write the code. - John Johnson",
    "Programs must be written for people to read. - Harold Abelson",
    "The Raspberry Pi 3 has a 1.2 GHz quad-core ARM Cortex-A53.",
    "Photons have no mass but they do carry momentum.",
    "Light takes about 8 minutes 20 seconds to travel from the Sun to Earth.",
    "The first Raspberry Pi launched in February 2012 for $35.",
    "Unix time began on 1 January 1970.",
    "There are 10 types of people: those who understand binary and those who don't.",
    "It's not a bug, it's an undocumented feature.",
    "Keep your SD card happy: shut down cleanly before pulling the plug.",
    "Under-voltage? A good 5V 2.5A supply fixes most mysterious Pi crashes.",
    "Weeks of coding can save you hours of planning.",
    "A ship in harbor is safe, but that is not what ships are built for. - John A. Shedd",
    "Stay curious. Break things. Fix them.",
    "The light that burns twice as bright burns half as long.",
    "Real programmers count from 0.",
    "In the beginning was the command line. - Neal Stephenson",
    "Make it work, make it right, make it fast. - Kent Beck",
    "Deleted code is debugged code. - Jeff Sickel",
    "Hofstadter's Law: It always takes longer than you expect, even when you account for Hofstadter's Law.",
    "The quieter you become, the more you are able to hear.",
    "sudo make me a sandwich.",
    "There's no place like 127.0.0.1",
    "Every great developer you know got there by solving problems they were unqualified to solve.",
]


class Fortune(App):
    name = "Fortune"
    icon = (" .--. ", "( ?? )")
    cat = "Fun"
    desc = "Quotes, facts and nerdy wisdom"
    interval = 1.0
    hints = (("Enter", "Next"),)

    def __init__(self, os_):
        super().__init__(os_)
        self.i = random.randrange(len(FORTUNES))

    def key(self, k):
        if is_enter(k) or k in (" ", "n", curses.KEY_RIGHT):
            self.i = (self.i + random.randint(1, len(FORTUNES) - 1)) % len(FORTUNES)
            return True
        return False

    def draw(self, c):
        A = self.A
        text = FORTUNES[self.i]
        quote, _, author = text.partition(" - ")
        w = min(60, c.w - 10)
        words, lines, line = quote.split(), [], ""
        for wd in words:
            if len(line) + len(wd) + 1 > w:
                lines.append(line)
                line = wd
            else:
                line = (line + " " + wd).strip()
        lines.append(line)
        bh = len(lines) + 4 + (2 if author else 0)
        y = (c.h - bh) // 2
        x = (c.w - w - 6) // 2
        c.box(y, x, bh, w + 6, A("acc"), fill=A("norm"))
        c.put(y + 1, x + 2, "“" if GL.mode == "fancy" else '"', A("acc2"))
        for i, l in enumerate(lines):
            c.put(y + 2 + i, x + 3, l, A("hi"))
        if author:
            c.put(y + 3 + len(lines), x + w + 3 - len(author) - 2, "- " + author, A("acc2"))
        c.center(y + bh + 1, "Enter for another", A("dim"))


# =========================================================================== Lock clock (screensaver)
class LockClock(App):
    name = "Lock"
    icon = ("┌─┐", "│▄│")
    cat = "System"
    desc = "Lock screen clock"
    interval = 1.0

    def __init__(self, os_):
        super().__init__(os_)
        self.saver_mode = False
        self.pos = None
        self.moved = 0

    def draw(self, c):
        A = self.A
        t = self.os.clock_str().split(" ")[0]
        bw = big_width(t, 2)
        if self.pos is None or time.time() - self.moved > 30:
            self.moved = time.time()
            self.pos = (random.randint(0, max(0, c.h - 12)), random.randint(0, max(0, c.w - bw - 2)))
        y, x = self.pos
        draw_big(c, y + 1, x, t, A("acc"), 2)
        date = datetime.datetime.now().strftime("%A, %d %B")
        c.put(y + 7, x + (bw - len(date)) // 2, date, A("acc2"))
        s = self.sys
        info = "%s  %s  CPU %.0f%%" % (s.hostname, self.os.fmt_temp(s.temp), s.cpu)
        c.put(y + 8, x + (bw - len(info)) // 2, info, A("dim"))
        c.put(y + 10, x + (bw - 21) // 2, "press any key to wake", A("dim"))
