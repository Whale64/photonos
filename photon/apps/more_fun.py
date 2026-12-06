"""More games and eye candy: Sudoku, Hangman, Bricks, Four in a Row, Memory, Maze, Dodge,
Reaction, Scramble, Guess, RPS, Fire and Aquarium."""
import curses
import datetime
import itertools
import math
import random
import time
from collections import deque

from ..core import GL, App, LineEdit, is_back, is_char, is_enter, load_json, save_json
from .fun import DIRS, best, record

ARROWS = {curses.KEY_UP: (-1, 0), curses.KEY_DOWN: (1, 0), curses.KEY_LEFT: (0, -1), curses.KEY_RIGHT: (0, 1)}


def best_min(key):
    """Best score where lower is better (times, move counts). None if never set."""
    return load_json("highscores.json", {}).get(key)


def record_min(key, value):
    """Store value if it beats the stored minimum. Returns True on a new best."""
    hs = load_json("highscores.json", {})
    old = hs.get(key)
    if old is None or value < old:
        hs[key] = value
        save_json("highscores.json", hs)
        return True
    return False


def fmt_mmss(sec):
    sec = int(sec)
    return "%d:%02d" % (sec // 60, sec % 60)


# =========================================================================== word list
WORDS = {
    "Animals": ["badger", "beaver", "buffalo", "camel", "cheetah", "dolphin", "donkey", "eagle", "falcon",
                "ferret", "giraffe", "hamster", "hedgehog", "jaguar", "kangaroo", "koala", "leopard", "lizard",
                "lobster", "meerkat", "octopus", "otter", "panther", "penguin", "rabbit", "raccoon", "squirrel",
                "tortoise", "walrus", "zebra"],
    "Food": ["avocado", "banana", "biscuit", "broccoli", "burrito", "cabbage", "cherry", "coconut", "cucumber",
             "dumpling", "garlic", "lasagne", "lemon", "mango", "muffin", "noodle", "omelette", "pancake",
             "papaya", "peanut", "pepper", "pickle", "pretzel", "pumpkin", "radish", "sandwich", "spinach",
             "tomato", "waffle", "yogurt"],
    "Countries": ["argentina", "australia", "austria", "belgium", "brazil", "canada", "chile", "denmark",
                  "egypt", "finland", "france", "germany", "greece", "iceland", "india", "ireland", "italy",
                  "jamaica", "japan", "kenya", "mexico", "morocco", "norway", "peru", "poland", "portugal",
                  "spain", "sweden", "thailand", "vietnam"],
    "Science": ["atom", "battery", "carbon", "circuit", "comet", "crystal", "electron", "energy", "fossil",
                "galaxy", "gravity", "helium", "magnet", "molecule", "neutron", "nucleus", "orbit", "oxygen",
                "photon", "plasma", "planet", "proton", "quantum", "rocket", "spectrum", "telescope", "volcano",
                "voltage", "nebula", "isotope"],
    "Computing": ["algorithm", "binary", "browser", "compiler", "cursor", "database", "debugger", "desktop",
                  "firmware", "folder", "gigabyte", "hardware", "kernel", "keyboard", "laptop", "network",
                  "packet", "pixel", "processor", "python", "router", "server", "software", "terminal", "update",
                  "variable", "widget", "monitor", "syntax", "function"],
    "Sports": ["archery", "badminton", "baseball", "boxing", "cricket", "cycling", "diving", "fencing",
               "football", "golf", "handball", "hockey", "judo", "karate", "rowing", "rugby", "sailing",
               "skating", "skiing", "snooker", "surfing", "swimming", "tennis", "volleyball", "wrestling",
               "climbing", "marathon", "javelin", "hurdles", "canoeing"],
}
ALL_WORDS = sorted({w for ws in WORDS.values() for w in ws})


# =========================================================================== Sudoku
def _box(i):
    return (i // 27) * 3 + (i % 9) // 3


def sudoku_solve(grid, limit=2, randomize=False):
    """Count solutions (up to limit) with a bitmask MRV solver. Returns (count, first_solution)."""
    g = list(grid)
    rows, cols, boxes = [0] * 9, [0] * 9, [0] * 9
    empty = []
    for i, v in enumerate(g):
        if v:
            b = 1 << v
            r, c, x = i // 9, i % 9, _box(i)
            if rows[r] & b or cols[c] & b or boxes[x] & b:
                return 0, None
            rows[r] |= b
            cols[c] |= b
            boxes[x] |= b
        else:
            empty.append(i)
    found = [0, None]
    full = 0x3FE

    def rec():
        if not empty:
            found[0] += 1
            if found[1] is None:
                found[1] = list(g)
            return found[0] >= limit
        best_i, best_m, best_n = -1, 0, 10
        for j, i in enumerate(empty):
            m = full & ~(rows[i // 9] | cols[i % 9] | boxes[_box(i)])
            n = bin(m).count("1")
            if n < best_n:
                best_i, best_m, best_n = j, m, n
                if n <= 1:
                    break
        if best_n == 0:
            return False
        i = empty[best_i]
        empty[best_i] = empty[-1]
        empty.pop()
        r, c, x = i // 9, i % 9, _box(i)
        digits = [d for d in range(1, 10) if best_m >> d & 1]
        if randomize:
            random.shuffle(digits)
        for d in digits:
            b = 1 << d
            g[i] = d
            rows[r] |= b
            cols[c] |= b
            boxes[x] |= b
            stop = rec()
            rows[r] &= ~b
            cols[c] &= ~b
            boxes[x] &= ~b
            g[i] = 0
            if stop:
                empty.append(i)
                return True
        empty.append(i)
        return False

    rec()
    return found[0], found[1]


def sudoku_generate(clues, budget=2.5):
    _, sol = sudoku_solve([0] * 81, 1, randomize=True)
    puz = list(sol)
    cells = list(range(81))
    random.shuffle(cells)
    t0 = time.time()
    count = 81
    for i in cells:
        if count <= clues or time.time() - t0 > budget:
            break
        v = puz[i]
        puz[i] = 0
        n, _ = sudoku_solve(puz, 2)
        if n != 1:
            puz[i] = v
        else:
            count -= 1
    return puz, sol


class Sudoku(App):
    name = "Sudoku"
    icon = ("┌─┬─┐", "│5│3│")
    cat = "Fun"
    desc = "Number placement puzzle with three difficulties"
    interval = 1.0
    hints = (("Arrows", "Move"), ("1-9", "Place"), ("0/Space", "Clear"), ("x", "Reveal cell"),
             ("n", "New game"))
    LEVELS = [("Easy", 40), ("Medium", 32), ("Hard", 25)]

    def __init__(self, os_):
        super().__init__(os_)
        self.level = 0
        self.new_game(self.level)

    def new_game(self, level):
        self.level = level
        self.pending = 2
        self.interval = 0.05
        self.puzzle = [0] * 81
        self.sol = [0] * 81
        self.grid = [0] * 81
        self.cur = 40
        self.t0 = None
        self.t1 = None
        self.won = False
        self.helped = 0

    def tick(self):
        if self.pending:
            self.pending -= 1
            if self.pending == 0:
                self.puzzle, self.sol = sudoku_generate(self.LEVELS[self.level][1])
                self.grid = list(self.puzzle)
                self.t0 = time.time()
                self.interval = 1.0
            return True
        return False

    def conflicts(self):
        bad = set()
        g = self.grid
        groups = ([[r * 9 + c for c in range(9)] for r in range(9)] + [[r * 9 + c for r in range(9)] for c in range(9)]
                  + [[(b // 3 * 3 + k // 3) * 9 + b % 3 * 3 + k % 3 for k in range(9)] for b in range(9)])
        for grp in groups:
            seen = {}
            for i in grp:
                if g[i]:
                    seen.setdefault(g[i], []).append(i)
            for idxs in seen.values():
                if len(idxs) > 1:
                    bad.update(idxs)
        return bad

    def check_win(self):
        if 0 not in self.grid and not self.conflicts():
            self.won = True
            self.t1 = time.time()
            secs = int(self.t1 - self.t0)
            if not self.helped and record_min("sudoku%d" % self.level, secs):
                self.toast("New best %s time: %s" % (self.LEVELS[self.level][0], fmt_mmss(secs)), "ok")
            else:
                self.toast("Solved in %s!" % fmt_mmss(secs), "ok")

    def set_cell(self, v):
        if self.won or self.pending or self.puzzle[self.cur]:
            return
        self.grid[self.cur] = v
        if v:
            self.check_win()

    def pick_new(self):
        idx = self.os.choose("New Sudoku", [n for n, _ in self.LEVELS], self.level)
        if idx is not None:
            self.new_game(idx)

    def click(self, i, right):
        self.cur = i
        if right:
            self.set_cell(0)

    def key(self, k):
        if self.pending:
            return False
        if k in ARROWS or (is_char(k) and k in "hjkl"):
            dy, dx = DIRS[k]
            r, c = divmod(self.cur, 9)
            self.cur = ((r + dy) % 9) * 9 + (c + dx) % 9
        elif is_char(k) and k in "123456789":
            self.set_cell(int(k))
        elif k in ("0", " ", ".") or is_back(k) or k == curses.KEY_DC:
            self.set_cell(0)
        elif k == "x":
            if not self.won and not self.puzzle[self.cur]:
                self.helped += 1
                self.grid[self.cur] = self.sol[self.cur]
                self.check_win()
        elif k == "n":
            self.pick_new()
        elif self.won and (is_enter(k)):
            self.new_game(self.level)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        if self.pending:
            c.center(c.h // 2, "Generating %s puzzle..." % self.LEVELS[self.level][0], A("acc"))
            return
        compact = c.h < 16
        cw = 3
        bw = 9 * cw + 4
        bh = 9 + (2 if compact else 4)
        ox = max(0, (c.w - bw - 22) // 2)
        oy = max(0, (c.h - bh) // 2)
        bad = self.conflicts()
        cr, cc = divmod(self.cur, 9)
        curv = self.grid[self.cur]
        # frame lines
        sep_rows = [0, 4, 8, 12] if not compact else []
        if not compact:
            for i, sy in enumerate(sep_rows):
                l, m, r = (("┌", "┬", "┐") if i == 0 else ("└", "┴", "┘") if i == 3 else ("├", "┼", "┤"))
                c.put(oy + sy, ox, l + (GL.h * 9 + m) * 2 + GL.h * 9 + r, A("box"))
        for r in range(9):
            y = oy + (r + r // 3 + 1 if not compact else r)
            for b in range(4):
                c.put(y, ox + b * (3 * cw + 1), GL.v, A("box"))
            for col in range(9):
                i = r * 9 + col
                x = ox + 1 + col * cw + col // 3
                v = self.grid[i]
                txt = " %s " % (v if v else GL.dot)
                if i == self.cur:
                    attr = A("sel")
                elif i in bad:
                    attr = A("err")
                elif v and v == curv:
                    attr = A("acc2")
                elif self.puzzle[i]:
                    attr = A("hi")
                elif v:
                    attr = A("acc")
                elif r == cr or col == cc:
                    attr = A("norm")
                else:
                    attr = A("dim")
                c.put(y, x, txt, attr)
                c.hit(y, x, 1, cw, ("call", lambda rt, i=i: self.click(i, rt), True))
        sx = ox + bw + 3
        el = int((self.t1 or time.time()) - self.t0) if self.t0 else 0
        name = self.LEVELS[self.level][0]
        bt = best_min("sudoku%d" % self.level)
        info = [("LEVEL", name, "acc2"), ("TIME", fmt_mmss(el), "acc"),
                ("FILLED", "%d/81" % (81 - self.grid.count(0)), "norm"),
                ("BEST", fmt_mmss(bt) if bt is not None else "-", "dim")]
        for j, (k, v, role) in enumerate(info):
            c.put(oy + j * 2, sx, k, A("dim"))
            c.put(oy + j * 2 + 1, sx, v, A(role))
        if bad:
            c.put(oy + 9, sx, "%d conflicts" % len(bad), A("err"))
        if self.won:
            c.put(oy + 10, sx, " SOLVED! ", A("sel"))
            c.put(oy + 11, sx, "Enter: again", A("dim"))
            c.put(oy + 12, sx, "n: difficulty", A("dim"))


# =========================================================================== Hangman
GALLOWS = [
    "  ┌─────┐  ",
    "  │     │  ",
    "  │     {0}  ",
    "  │    {2}{1}{3} ",
    "  │    {4} {5} ",
    "  │         ",
    "──┴──────  ",
]


class Hangman(App):
    name = "Hangman"
    icon = ("┌──┐ ", "│  O ")
    cat = "Fun"
    desc = "Guess the word letter by letter before you hang"
    interval = 1.0
    hints = (("a-z", "Guess letter"), ("Enter", "Next word"), ("Tab", "Skip word"))
    MAX_WRONG = 6

    def __init__(self, os_):
        super().__init__(os_)
        self.streak = 0
        self.wins = self.losses = 0
        self.new_word()

    def new_word(self):
        self.category = random.choice(list(WORDS))
        self.word = random.choice(WORDS[self.category])
        self.guessed = set()
        self.wrong = []
        self.state = "play"

    def masked(self):
        return " ".join(ch.upper() if ch in self.guessed else "_" for ch in self.word)

    def guess(self, ch):
        if ch in self.guessed or ch in self.wrong:
            self.toast("Already tried '%s'" % ch.upper())
            return
        if ch in self.word:
            self.guessed.add(ch)
            if all(x in self.guessed for x in self.word):
                self.state = "won"
                self.wins += 1
                self.streak += 1
                if self.streak > best("hangman"):
                    record("hangman", self.streak)
        else:
            self.wrong.append(ch)
            if len(self.wrong) >= self.MAX_WRONG:
                self.state = "lost"
                self.losses += 1
                self.streak = 0

    def key(self, k):
        if self.state == "play":
            if is_char(k) and len(k) == 1 and k.isalpha():
                self.guess(k.lower())
                return True
            if k == 9:
                self.streak = 0
                self.losses += 1
                self.state = "lost"
                return True
            return False
        if is_enter(k) or k in (" ", 9):
            self.new_word()
            return True
        return False

    def draw(self, c):
        A = self.A
        n = len(self.wrong)
        parts = ["O", "|", "/", "\\", "/", "\\"]
        shown = [p if i < n else " " for i, p in enumerate(parts)]
        art = [line.format(*shown) for line in GALLOWS]
        ox = max(0, (c.w - 52) // 2)
        oy = max(0, (c.h - 14) // 2)
        role = "err" if self.state == "lost" else "ok" if self.state == "won" else "box"
        for i, line in enumerate(art):
            c.put(oy + 1 + i, ox, line, A(role) if i >= 2 and self.state != "play" else A("box"))
            if 2 <= i <= 4:  # body parts in a brighter colour while playing
                for j, ch in enumerate(line):
                    if ch in "O|/\\" and j > 3:
                        c.put(oy + 1 + i, ox + j, ch, A("err") if self.state == "lost" else A("hi"))
        tx = ox + 16
        c.put(oy, tx, "Category: ", A("dim"))
        c.put(oy, tx + 10, self.category, A("acc2"))
        word = self.masked() if self.state == "play" else " ".join(self.word.upper())
        c.put(oy + 2, tx, word, A("hi") if self.state == "play" else A(role))
        c.put(oy + 4, tx, "Misses: ", A("dim"))
        c.put(oy + 4, tx + 8, " ".join(x.upper() for x in self.wrong) or "-", A("err"))
        c.put(oy + 5, tx, "Lives:  ", A("dim"))
        left = self.MAX_WRONG - n
        c.put(oy + 5, tx + 8, GL.full * left + GL.light * n, A("ok") if left > 2 else A("warn"))
        # alphabet
        for i, ch in enumerate("abcdefghijklmnopqrstuvwxyz"):
            y, x = oy + 7 + i // 13, tx + (i % 13) * 2
            if ch in self.guessed:
                attr = A("ok")
            elif ch in self.wrong:
                attr = A("err")
            else:
                attr = A("norm")
            c.put(y, x, ch.upper() if ch not in self.wrong else GL.dot, attr)
            if self.state == "play" and ch not in self.guessed and ch not in self.wrong:
                c.hit(y, x, 1, 1, ("call", lambda ch=ch: self.guess(ch)))
        c.put(oy + 10, tx, "Streak %d   Best %d   W/L %d/%d" % (self.streak, max(best("hangman"), self.streak),
                                                              self.wins, self.losses), A("acc"))
        if self.state == "won":
            c.put(oy + 12, tx, " You got it! Enter: next word ", A("sel"))
        elif self.state == "lost":
            lost = "Hanged!" if n >= self.MAX_WRONG else "Skipped."
            c.put(oy + 12, tx, " %s Enter: next word " % lost, A("selbar"))


# =========================================================================== Bricks
BRICK_ROLES = ["err", "warn", "ok", "acc", "acc2", "title", "hi"]


class Bricks(App):
    name = "Bricks"
    icon = ("█▀█▀█", " o ▄▄")
    cat = "Fun"
    desc = "Brick breaker: bounce the ball, clear the wall"
    interval = 1.0
    hints = (("Left/Right", "Paddle"), ("Space", "Launch"), ("p", "Pause"), ("r", "Restart"))
    BW = 4

    def __init__(self, os_):
        super().__init__(os_)
        self.size = None
        self.fw, self.fh = 48, 18
        self.reset()

    def reset(self):
        self.level = 1
        self.lives = 3
        self.score = 0
        self.over = False
        self.paused = False
        self.started = False
        self.setup_level()

    def setup_level(self):
        fw, fh = self.fw, self.fh
        self.cols = max(4, fw // self.BW)
        self.bx0 = (fw - self.cols * self.BW) // 2
        nrows = min(4 + self.level, max(3, fh // 3), 8)
        self.top = 2
        pat = (self.level - 1) % 4
        self.bricks = {}
        mid = (self.cols - 1) / 2.0
        for r in range(nrows):
            for col in range(self.cols):
                if pat == 1 and (r + col) % 2 and r > 0:
                    continue
                if pat == 2 and abs(col - mid) > (nrows - r) * self.cols / (2.0 * nrows) + 0.5:
                    continue
                if pat == 3 and col % 3 == 1 and r % 2:
                    continue
                hp = 2 if (self.level >= 3 and r < 2) or (self.level >= 5 and r < 4) else 1
                self.bricks[(r, col)] = hp
        self.pw = max(5, 10 - self.level)
        self.px = (fw - self.pw) // 2
        self.stick()

    def stick(self):
        self.stuck = True
        self.x = self.px + self.pw / 2.0
        self.y = self.fh - 3.0
        self.vx = self.vy = 0.0
        self.set_iv()

    def speed(self):
        return 20.0 + self.level * 2.5

    def launch(self):
        if self.stuck and not self.over:
            self.stuck = False
            a = random.uniform(-0.6, 0.6)
            s = self.speed()
            self.vx, self.vy = s * math.sin(a), -s * math.cos(a) * 0.55
            self.last = time.time()
            self.started = True
            self.set_iv()

    def set_iv(self):
        self.interval = 0.03 if (not self.stuck and not self.paused and not self.over) else 1.0

    def tick(self):
        if self.stuck or self.paused or self.over:
            return False
        now = time.time()
        dt = min(0.06, now - self.last)
        self.last = now
        steps = max(1, int(math.ceil(max(abs(self.vx), abs(self.vy) * 2) * dt / 0.5)))
        sdt = dt / steps
        pr = self.fh - 2
        for _ in range(steps):
            nx, ny = self.x + self.vx * sdt, self.y + self.vy * sdt
            if nx < 0:
                nx, self.vx = -nx, abs(self.vx)
            elif nx >= self.fw:
                nx, self.vx = 2 * self.fw - nx - 0.01, -abs(self.vx)
            if ny < 0:
                ny, self.vy = -ny, abs(self.vy)
            # paddle
            if self.vy > 0 and self.y < pr <= ny and self.px - 0.5 <= nx < self.px + self.pw + 0.5:
                off = max(-1.0, min(1.0, (nx - self.px) / self.pw * 2 - 1))
                a = off * 1.05 + random.uniform(-0.08, 0.08)
                s = self.speed()
                self.vx, self.vy = s * math.sin(a), -s * max(0.35, math.cos(a)) * 0.55
                ny = pr - 0.01
            if ny >= self.fh:
                self.lives -= 1
                if self.lives <= 0:
                    self.over = True
                    record("bricks", self.score)
                    self.set_iv()
                else:
                    self.stick()
                return True
            # bricks
            r, col = int(ny) - self.top, int((nx - self.bx0) // self.BW)
            if (r, col) in self.bricks:
                hp = self.bricks[(r, col)] - 1
                if hp <= 0:
                    del self.bricks[(r, col)]
                    self.score += 10 * self.level
                else:
                    self.bricks[(r, col)] = hp
                    self.score += 2
                if int(ny) != int(self.y):
                    self.vy = -self.vy
                else:
                    self.vx = -self.vx
                if not self.bricks:
                    self.level += 1
                    self.score += 100
                    self.toast("Level %d" % self.level, "ok")
                    self.setup_level()
                    return True
                continue
            self.x, self.y = nx, ny
        return True

    def move(self, d):
        self.px = max(0, min(self.fw - self.pw, self.px + d))
        if self.stuck:
            self.x = self.px + self.pw / 2.0

    def key(self, k):
        if k in (curses.KEY_LEFT, "a", "h"):
            if not self.paused:
                self.move(-3)
        elif k in (curses.KEY_RIGHT, "d", "l"):
            if not self.paused:
                self.move(3)
        elif k == " " or is_enter(k) or k == curses.KEY_UP:
            if self.over:
                self.reset()
            elif self.paused:
                self.paused = False
                self.last = time.time()
            else:
                self.launch()
        elif k == "p":
            if not self.over:
                self.paused = not self.paused
                self.last = time.time()
        elif k == "r":
            self.reset()
        else:
            return False
        self.set_iv()
        return True

    def draw(self, c):
        A = self.A
        fw = max(24, min(72, c.w - 4))
        fh = max(10, min(24, c.h - 3))
        if (fw, fh) != (self.fw, self.fh) and not self.started:
            self.fw, self.fh = fw, fh
            self.setup_level()
        ox = max(0, (c.w - self.fw - 2) // 2)
        oy = max(1, (c.h - self.fh - 2) // 2 + 1)
        c.box(oy, ox, self.fh + 2, self.fw + 2, A("box"))
        c.put(oy - 1, ox, "SCORE %d" % self.score, A("acc"))
        mid = "LEVEL %d  BEST %d" % (self.level, max(best("bricks"), self.score))
        c.put(oy - 1, ox + (self.fw + 2 - len(mid)) // 2, mid, A("dim"))
        lives = (GL.heart + " ") * self.lives
        c.put(oy - 1, ox + self.fw + 2 - len(lives), lives, A("err"))
        ix, iy = ox + 1, oy + 1
        for (r, col), hp in self.bricks.items():
            role = BRICK_ROLES[r % len(BRICK_ROLES)]
            ch = GL.full if hp == 1 else GL.dense
            c.put(iy + self.top + r, ix + self.bx0 + col * self.BW, ch * (self.BW - 1), A(role) if hp == 1 else A("hi"))
        c.put(iy + self.fh - 2, ix + self.px, GL.hbot * self.pw if GL.mode == "fancy" else "=" * self.pw, A("acc2"))
        ball = "●" if GL.mode == "fancy" else "O"
        bx, by = int(self.x), int(self.y)
        if 0 <= by < self.fh:
            c.put(iy + by, ix + min(self.fw - 1, bx), ball, A("hi"))
        mx = oy + self.fh // 2 + 2
        if self.over:
            c.center(mx, "  GAME OVER - score %d  " % self.score, A("sel"))
            c.center(mx + 1, " Space: play again ", A("norm"))
        elif self.paused:
            c.center(mx, "  PAUSED  ", A("selbar"))
        elif self.stuck:
            c.center(mx, " Space to launch ", A("dim"))


# =========================================================================== Four in a Row
FR_COLS, FR_ROWS = 7, 6
FR_ORDER = [3, 2, 4, 1, 5, 0, 6]


def _fr_windows():
    wins = []
    for col in range(FR_COLS):
        for row in range(FR_ROWS):
            for dc, dr in ((1, 0), (0, 1), (1, 1), (1, -1)):
                cells = [(col + dc * k, row + dr * k) for k in range(4)]
                if all(0 <= cc < FR_COLS and 0 <= rr < FR_ROWS for cc, rr in cells):
                    m = 0
                    for cc, rr in cells:
                        m |= 1 << (cc * 7 + rr)
                    wins.append(m)
    return wins


FR_WINDOWS = _fr_windows()
FR_CENTER = sum(1 << (3 * 7 + r) for r in range(FR_ROWS))
FR_SCORE = {1: 1, 2: 8, 3: 60}


def fr_won(b):
    for s in (1, 7, 6, 8):
        m = b & (b >> s)
        if m & (m >> (2 * s)):
            return True
    return False


class _Timeout(Exception):
    pass


class FourAI:
    WIN = 100000

    def __init__(self, deadline):
        self.deadline = deadline
        self.nodes = 0

    def evaluate(self, me, opp):
        s = 0
        for m in FR_WINDOWS:
            a = me & m
            b = opp & m
            if a:
                if not b:
                    s += FR_SCORE.get(bin(a).count("1"), 0)
            elif b:
                s -= FR_SCORE.get(bin(b).count("1"), 0)
        s += 3 * (bin(me & FR_CENTER).count("1") - bin(opp & FR_CENTER).count("1"))
        return s

    def negamax(self, me, opp, heights, depth, alpha, beta):
        self.nodes += 1
        if self.nodes & 255 == 0 and time.time() > self.deadline:
            raise _Timeout()
        moves = [c for c in FR_ORDER if heights[c] < FR_ROWS]
        if not moves:
            return 0
        for c in moves:
            if fr_won(me | (1 << (c * 7 + heights[c]))):
                return self.WIN + depth
        if depth == 0:
            return self.evaluate(me, opp)
        best_v = -10 * self.WIN
        for c in moves:
            bit = 1 << (c * 7 + heights[c])
            heights[c] += 1
            v = -self.negamax(opp, me | bit, heights, depth - 1, -beta, -alpha)
            heights[c] -= 1
            if v > best_v:
                best_v = v
            if v > alpha:
                alpha = v
            if alpha >= beta:
                break
        return best_v

    def choose(self, me, opp, heights, max_depth):
        moves = [c for c in FR_ORDER if heights[c] < FR_ROWS]
        best_move = moves[0]
        for c in moves:  # immediate win / forced block first
            if fr_won(me | (1 << (c * 7 + heights[c]))):
                return c
        for c in moves:
            if fr_won(opp | (1 << (c * 7 + heights[c]))):
                return c
        try:
            for depth in range(1, max_depth + 1):
                scores = {}
                alpha = -10 * self.WIN
                order = [best_move] + [m for m in moves if m != best_move]
                for c in order:
                    bit = 1 << (c * 7 + heights[c])
                    heights[c] += 1
                    try:
                        v = -self.negamax(opp, me | bit, heights, depth - 1, -10 * self.WIN, -alpha)
                    finally:
                        heights[c] -= 1
                    scores[c] = v
                    if v > alpha:
                        alpha = v
                top = max(scores.values())
                cands = [m for m in order if scores[m] == top]
                best_move = cands[0]
                if top >= self.WIN or top <= -self.WIN:
                    break
        except _Timeout:
            pass
        return best_move


class FourInRow(App):
    name = "Four in a Row"
    icon = ("│O│ │", "│O│X│")
    cat = "Fun"
    desc = "Drop discs, connect four. Versus CPU or a friend"
    interval = 1.0
    hints = (("Left/Right", "Column"), ("Enter", "Drop"), ("1-7", "Drop in column"), ("n", "New/mode"))
    MODES = [("vs CPU - easy", 2, 0.3), ("vs CPU - normal", 5, 0.8), ("vs CPU - hard", 9, 1.6), ("2 players", 0, 0)]
    ROLES = ("err", "warn")

    def __init__(self, os_):
        super().__init__(os_)
        self.mode = 1
        self.first = 0
        self.tally = [0, 0, 0]
        self.reset()

    def reset(self):
        self.pos = [0, 0]
        self.heights = [0] * FR_COLS
        self.turn = self.first
        self.cursor = 3
        self.winner = None
        self.win_cells = set()
        self.anim = None
        self.thinking = False
        self.moves = 0
        self.last_move = None
        if self.cpu_turn():
            self.thinking = True
        self.set_iv()

    def cpu_turn(self):
        return self.MODES[self.mode][1] > 0 and self.turn == 1 and self.winner is None

    def set_iv(self):
        self.interval = 0.03 if self.anim else 0.05 if self.thinking else 1.0

    def drop(self, col):
        if self.winner is not None or self.anim or self.thinking:
            return
        if self.cpu_turn() or self.heights[col] >= FR_ROWS:
            return
        self.cursor = col
        self.start_anim(col)

    def start_anim(self, col):
        self.anim = (col, self.heights[col], self.turn, time.time())
        self.set_iv()

    def commit(self):
        col, row, p, _ = self.anim
        self.anim = None
        self.pos[p] |= 1 << (col * 7 + row)
        self.heights[col] += 1
        self.moves += 1
        self.last_move = (col, row)
        if fr_won(self.pos[p]):
            self.winner = p
            self.win_cells = self.find_win(self.pos[p])
            self.tally[p] += 1
            if self.MODES[self.mode][1] and p == 0:
                record("fourrow_wins", best("fourrow_wins") + 1)
            self.first = 1 - self.first
        elif self.moves == FR_COLS * FR_ROWS:
            self.winner = -1
            self.tally[2] += 1
            self.first = 1 - self.first
        else:
            self.turn = 1 - self.turn
            if self.cpu_turn():
                self.thinking = True
        self.set_iv()

    def find_win(self, b):
        cells = set()
        for m in FR_WINDOWS:
            if b & m == m:
                for i in range(49):
                    if m >> i & 1:
                        cells.add((i // 7, i % 7))
        return cells

    def tick(self):
        if self.anim:
            col, row, p, t0 = self.anim
            if time.time() - t0 >= 0.035 * (FR_ROWS - row):
                self.commit()
            return True
        if self.thinking:
            self.thinking = False
            _, depth, budget = self.MODES[self.mode]
            ai = FourAI(time.time() + budget)
            if depth <= 2 and random.random() < 0.25:
                col = random.choice([c for c in range(FR_COLS) if self.heights[c] < FR_ROWS])
            else:
                col = ai.choose(self.pos[1], self.pos[0], list(self.heights), depth)
            self.start_anim(col)
            return True
        return False

    def key(self, k):
        if k in (curses.KEY_LEFT, "a", "h"):
            self.cursor = (self.cursor - 1) % FR_COLS
        elif k in (curses.KEY_RIGHT, "d", "l"):
            self.cursor = (self.cursor + 1) % FR_COLS
        elif is_enter(k) or k in (" ", curses.KEY_DOWN, "s", "j"):
            if self.winner is not None:
                self.reset()
            else:
                self.drop(self.cursor)
        elif is_char(k) and k in "1234567":
            self.drop(int(k) - 1)
        elif k == "n":
            idx = self.os.choose("New game", [m[0] for m in self.MODES], self.mode)
            if idx is not None:
                if idx != self.mode:
                    self.tally = [0, 0, 0]
                self.mode = idx
                self.reset()
        else:
            return False
        return True

    def click_col(self, col):
        if self.winner is not None:
            self.reset()
        else:
            self.drop(col)

    def draw(self, c):
        A = self.A
        tall = c.h >= 19
        ch = 2 if tall else 1
        cw = 4
        bw = FR_COLS * cw + 2
        bh = FR_ROWS * ch + 2
        ox = max(0, (c.w - bw - 24) // 2)
        oy = max(1, (c.h - bh - 2) // 2 + 1)
        disc = GL.full * 2
        # header with cursor and numbers
        for col in range(FR_COLS):
            x = ox + 1 + col * cw
            if col == self.cursor and self.winner is None and not self.cpu_turn():
                c.put(oy - 1, x + 1, disc, A(self.ROLES[self.turn]))
            else:
                c.put(oy - 1, x + 1, " %d" % (col + 1), A("dim"))
            c.hit(oy - 1, x, bh + 1, cw, ("call", lambda col=col: self.click_col(col)))
        c.box(oy, ox, bh, bw, A("box"))
        anim_cell = None
        if self.anim:
            col, row, p, t0 = self.anim
            fell = int((time.time() - t0) / 0.035)
            anim_cell = (col, max(row, FR_ROWS - 1 - fell), p)
        for col in range(FR_COLS):
            for row in range(FR_ROWS):
                bit = 1 << (col * 7 + row)
                y = oy + 1 + (FR_ROWS - 1 - row) * ch
                x = ox + 1 + col * cw
                owner = 0 if self.pos[0] & bit else 1 if self.pos[1] & bit else None
                if anim_cell and anim_cell[0] == col and anim_cell[1] == row:
                    owner = anim_cell[2]
                if owner is None:
                    c.put(y, x + 1, GL.dot * 2 if col != self.cursor else GL.light * 2, A("box"))
                    if tall:
                        c.put(y + 1, x + 1, "  ", A("box"))
                    continue
                role = self.ROLES[owner]
                attr = A(role)
                if (col, row) in self.win_cells:
                    attr = A("hi")
                for dy in range(ch):
                    c.put(y + dy, x + 1, disc, attr)
                if self.last_move == (col, row) and self.winner is None:
                    c.put(y + ch - 1, x + 3, "'", A("dim"))
        sx = ox + bw + 3
        names = ("You", "CPU") if self.MODES[self.mode][1] else ("Red", "Yellow")
        if self.MODES[self.mode][1]:
            names = (names[0] + " (red)", names[1] + " (yellow)")
        c.put(oy, sx, self.MODES[self.mode][0], A("acc2"))
        for p in (0, 1):
            c.put(oy + 2 + p, sx, disc, A(self.ROLES[p]))
            c.put(oy + 2 + p, sx + 3, "%-14s %d" % (names[p], self.tally[p]), A("hi") if self.turn == p else A("norm"))
        c.put(oy + 4, sx + 3, "%-14s %d" % ("Draws", self.tally[2]), A("dim"))
        if self.winner is None:
            if self.thinking or (self.anim and self.cpu_turn()):
                msg, role = "CPU is thinking...", "warn"
            else:
                msg, role = "%s to move" % names[self.turn].split(" ")[0], self.ROLES[self.turn]
        elif self.winner == -1:
            msg, role = "Draw! Enter: again", "acc"
        else:
            msg, role = "%s wins! Enter: again" % names[self.winner].split(" ")[0], "ok"
        c.put(oy + 6, sx, msg, A(role))
        c.put(oy + 8, sx, "CPU games won: %d" % best("fourrow_wins"), A("dim"))


# =========================================================================== Memory
MEM_SYMBOLS = "AB#$%&@*+=?!XO<>^~"
MEM_ROLES = ["acc", "acc2", "ok", "warn", "err", "title", "hi"]


class Memory(App):
    name = "Memory"
    icon = ("[?][A]", "[A][?]")
    cat = "Fun"
    desc = "Flip cards and find all the matching pairs"
    interval = 1.0
    hints = (("Arrows", "Move"), ("Enter", "Flip"), ("1/2/3", "Board size"), ("r", "New game"))
    SIZES = [(4, 4), (4, 5), (6, 6)]

    def __init__(self, os_):
        super().__init__(os_)
        self.size = 0
        self.reset()

    def reset(self):
        self.R, self.C = self.SIZES[self.size]
        n = self.R * self.C // 2
        syms = random.sample(range(len(MEM_SYMBOLS)), n) * 2
        random.shuffle(syms)
        self.cards = syms
        self.matched = set()
        self.up = []
        self.hide_at = None
        self.moves = 0
        self.cur = 0
        self.t0 = None
        self.t1 = None
        self.done = False
        self.interval = 1.0

    def flip(self, i):
        if self.done:
            return
        if self.hide_at:
            self.up = []
            self.hide_at = None
        if i in self.matched or i in self.up:
            return
        if self.t0 is None:
            self.t0 = time.time()
        self.up.append(i)
        if len(self.up) == 2:
            self.moves += 1
            a, b = self.up
            if self.cards[a] == self.cards[b]:
                self.matched.update(self.up)
                self.up = []
                if len(self.matched) == len(self.cards):
                    self.done = True
                    self.t1 = time.time()
                    if record_min("memory%d" % self.size, self.moves):
                        self.toast("New best: %d moves" % self.moves, "ok")
            else:
                self.hide_at = time.time() + 0.9
                self.interval = 0.1

    def tick(self):
        if self.hide_at and time.time() >= self.hide_at:
            self.hide_at = None
            self.up = []
            self.interval = 1.0
            return True
        return False

    def click(self, i):
        self.cur = i
        self.flip(i)

    def key(self, k):
        if k in DIRS:
            dy, dx = DIRS[k]
            r, col = divmod(self.cur, self.C)
            self.cur = ((r + dy) % self.R) * self.C + (col + dx) % self.C
        elif is_enter(k) or k == " ":
            if self.done:
                self.reset()
            else:
                self.flip(self.cur)
        elif is_char(k) and k in "123":
            self.size = int(k) - 1
            self.reset()
        elif k == "r":
            self.reset()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        cardw = 5
        gap = 1
        tall = self.R * 4 + 2 <= c.h
        cardh = 3 if tall else 1
        rowh = cardh + (1 if tall else 0)
        gw = self.C * (cardw + gap) - gap
        gh = self.R * rowh
        ox = max(0, (c.w - gw - 20) // 2)
        oy = max(0, (c.h - gh) // 2)
        for i, sym in enumerate(self.cards):
            r, col = divmod(i, self.C)
            y, x = oy + r * rowh, ox + col * (cardw + gap)
            shown = i in self.up or i in self.matched or self.done
            cur = i == self.cur
            ch = MEM_SYMBOLS[sym]
            role = MEM_ROLES[sym % len(MEM_ROLES)]
            frame = A("sel") if cur else A("ok") if i in self.matched else A("acc") if shown else A("box")
            if tall:
                c.box(y, x, 3, cardw, frame)
                if shown:
                    c.put(y + 1, x + 1, " %s " % ch, A(role) if i not in self.matched else A("dim"))
                else:
                    c.put(y + 1, x + 1, GL.light * 3, A("sel") if cur else A("box"))
            else:
                txt = "[ %s ]" % ch if shown else "[%s]" % (GL.light * 3)
                c.put(y, x, txt, frame if cur or not shown else A(role))
            c.hit(y, x, cardh, cardw, ("call", lambda i=i: self.click(i)))
        sx = ox + gw + 3
        el = int((self.t1 or time.time()) - self.t0) if self.t0 else 0
        bm = best_min("memory%d" % self.size)
        info = [("BOARD", "%dx%d" % (self.R, self.C), "acc2"), ("MOVES", str(self.moves), "acc"),
                ("PAIRS", "%d/%d" % (len(self.matched) // 2, len(self.cards) // 2), "norm"),
                ("TIME", fmt_mmss(el), "norm"), ("BEST", str(bm) if bm is not None else "-", "dim")]
        for j, (k, v, role) in enumerate(info):
            c.put(oy + j * 2, sx, k, A("dim"))
            c.put(oy + j * 2 + 1, sx, v, A(role))
        if self.done:
            c.put(oy + 11, sx, " ALL PAIRS! ", A("sel"))
            c.put(oy + 12, sx, "Enter: again", A("dim"))


# =========================================================================== Maze
class Maze(App):
    name = "Maze"
    icon = ("┌─┐ │", "│ └─┘")
    cat = "Fun"
    desc = "Find your way out of a random maze"
    interval = 1.0
    hints = (("Arrows", "Walk"), ("s", "Show solution"), ("n", "New maze"))

    def __init__(self, os_):
        super().__init__(os_)
        self.size = None
        self.grid = None

    def generate(self, mh, mw):
        self.mh, self.mw = mh, mw
        H, W = 2 * mh + 1, 2 * mw + 1
        g = [[1] * W for _ in range(H)]
        stack = [(0, 0)]
        seen = {(0, 0)}
        g[1][1] = 0
        while stack:
            cy, cx = stack[-1]
            nbrs = [(cy + dy, cx + dx, dy, dx) for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1))
                    if 0 <= cy + dy < mh and 0 <= cx + dx < mw and (cy + dy, cx + dx) not in seen]
            if not nbrs:
                stack.pop()
                continue
            ny, nx, dy, dx = random.choice(nbrs)
            g[2 * cy + 1 + dy][2 * cx + 1 + dx] = 0
            g[2 * ny + 1][2 * nx + 1] = 0
            seen.add((ny, nx))
            stack.append((ny, nx))
        g[H - 2][W - 1] = 0  # exit
        self.grid = g
        self.py, self.px = 1, 1
        self.exit = (H - 2, W - 1)
        self.trail = {(1, 1)}
        self.t0 = self.t1 = None
        self.won = False
        self.sol = []
        self.sol_shown = 0
        self.show_sol = False
        self.sol_t = 0
        self.interval = 1.0
        self.rows_cache = None

    def solve(self):
        start = (self.py, self.px)
        prev = {start: None}
        q = deque([start])
        g = self.grid
        while q:
            p = q.popleft()
            if p == self.exit:
                break
            y, x = p
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                n = (y + dy, x + dx)
                if 0 <= n[0] < len(g) and 0 <= n[1] < len(g[0]) and not g[n[0]][n[1]] and n not in prev:
                    prev[n] = p
                    q.append(n)
        path = []
        p = self.exit
        while p is not None and p in prev:
            path.append(p)
            p = prev[p]
        path.reverse()
        return path

    def tick(self):
        if self.grid is None:
            return False
        if self.show_sol and self.sol_shown < len(self.sol):
            now = time.time()
            self.sol_shown = min(len(self.sol), self.sol_shown + max(1, int((now - self.sol_t) * 80)))
            self.sol_t = now
            if self.sol_shown >= len(self.sol):
                self.interval = 1.0
            return True
        return False

    def key(self, k):
        if self.grid is None:
            return False
        if k in DIRS and k != "s":
            if self.won:
                return True
            dy, dx = DIRS[k]
            y, x = self.py + dy, self.px + dx
            g = self.grid
            if 0 <= y < len(g) and 0 <= x < len(g[0]) and not g[y][x]:
                if self.t0 is None:
                    self.t0 = time.time()
                self.trail.add((y, x))
                if (y, x) == self.exit:
                    self.py, self.px = y, x
                    self.finish()
                    return True
                y2, x2 = y + dy, x + dx
                self.trail.add((y2, x2))
                self.py, self.px = y2, x2
                if self.show_sol:
                    self.sol = self.solve()
                    self.sol_shown = len(self.sol)
        elif k == "s":
            self.show_sol = not self.show_sol
            if self.show_sol:
                self.sol = self.solve()
                self.sol_shown = 0
                self.sol_t = time.time()
                self.interval = 0.03
            else:
                self.interval = 1.0
        elif k == "n" or (self.won and (is_enter(k) or k == " ")):
            self.size = None
        else:
            return False
        return True

    def finish(self):
        self.won = True
        self.t1 = time.time()
        secs = int(self.t1 - self.t0)
        key = "maze_%dx%d" % (self.mh, self.mw)
        if record_min(key, secs):
            self.toast("New best time for this size: %s" % fmt_mmss(secs), "ok")

    def build_rows(self):
        wall = GL.full
        rows = []
        for gy, row in enumerate(self.grid):
            parts = []
            for gx, v in enumerate(row):
                w = 1 if gx % 2 == 0 else 2
                parts.append(wall * w if v else " " * w)
            rows.append("".join(parts))
        self.rows_cache = (GL.mode, rows)

    @staticmethod
    def sx(gx):
        return (gx // 2) * 3 + (gx % 2)

    def draw(self, c):
        A = self.A
        avail_h = c.h - 1
        mh = max(3, (avail_h - 1) // 2)
        mw = max(3, (c.w - 1) // 3)
        mw = min(mw, 40)
        mh = min(mh, 20)
        if self.size != (mh, mw) and (self.grid is None or self.t0 is None or self.won or self.size is None):
            self.size = (mh, mw)
            self.generate(mh, mw)
        if not self.rows_cache or self.rows_cache[0] != GL.mode:
            self.build_rows()
        rows = self.rows_cache[1]
        W = self.mw * 3 + 1
        ox = max(0, (c.w - W) // 2)
        oy = 1
        for gy, line in enumerate(rows):
            c.put(oy + gy, ox, line, A("box"))
        dot = GL.dot * 2
        for (y, x) in self.trail:
            w = 1 if x % 2 == 0 else 2
            c.put(oy + y, ox + self.sx(x), dot[:w], A("dim"))
        if self.show_sol:
            for (y, x) in self.sol[:self.sol_shown]:
                w = 1 if x % 2 == 0 else 2
                c.put(oy + y, ox + self.sx(x), (GL.light * 2)[:w], A("warn"))
        ey, ex = self.exit
        c.put(oy + ey, ox + self.sx(ex), ">", A("ok"))
        w = 1 if self.px % 2 == 0 else 2
        c.put(oy + self.py, ox + self.sx(self.px), "@@"[:w], A("sel"))
        el = int((self.t1 or time.time()) - self.t0) if self.t0 else 0
        bt = best_min("maze_%dx%d" % (self.mh, self.mw))
        c.put(0, ox, "TIME %s" % fmt_mmss(el), A("acc"))
        c.right(0, "%dx%d  BEST %s" % (self.mw, self.mh, fmt_mmss(bt) if bt is not None else "-"), A("dim"),
                max(0, c.w - ox - W))
        if self.won:
            c.center(oy + len(rows) // 2, "  ESCAPED in %s!  Enter: new maze  " % fmt_mmss(el), A("sel"))


# =========================================================================== Dodge
class Dodge(App):
    name = "Dodge"
    icon = (" ▓ ▓ ", "  A  ")
    cat = "Fun"
    desc = "Dodge the falling blocks. It only gets faster"
    interval = 1.0
    hints = (("Left/Right", "Move"), ("Space", "Start"), ("p", "Pause"))
    PW = 3

    def __init__(self, os_):
        super().__init__(os_)
        self.fw, self.fh = 50, 18
        self.state = "ready"
        self.score = 0.0
        self.obs = []
        self.px = (self.fw - self.PW) // 2

    def start(self):
        self.obs = []
        self.score = 0.0
        self.px = (self.fw - self.PW) // 2
        self.spawn_acc = 0.0
        self.state = "play"
        self.last = time.time()
        self.interval = 0.05

    def tick(self):
        if self.state != "play":
            return False
        now = time.time()
        dt = min(0.1, now - self.last)
        self.last = now
        self.score += dt
        t = self.score
        speed = 7.0 + t * 0.45
        rate = (2.5 + t * 0.22) * self.fw / 50.0
        self.spawn_acc += rate * dt
        while self.spawn_acc >= 1:
            self.spawn_acc -= 1
            w = random.choice((1, 2, 2, 3, 4))
            self.obs.append([random.randrange(0, max(1, self.fw - w + 1)), -random.random(), w,
                             random.choice(("err", "warn", "acc", "acc2", "title"))])
        prow = self.fh - 1
        keep = []
        for o in self.obs:
            old = int(o[1])
            o[1] += speed * dt
            new = int(o[1])
            if old <= prow <= new and o[0] < self.px + self.PW and self.px < o[0] + o[2]:
                o[1] = float(prow)
                new = prow
                self.state = "over"
                self.interval = 1.0
                tenths = int(self.score * 10)
                if tenths > best("dodge"):
                    record("dodge", tenths)
                    self.toast("New best: %.1fs" % self.score, "ok")
            if new <= prow:
                keep.append(o)
        self.obs = keep
        return True

    def key(self, k):
        if k in (curses.KEY_LEFT, "a", "h"):
            if self.state == "play":
                self.px = max(0, self.px - 2)
        elif k in (curses.KEY_RIGHT, "d", "l"):
            if self.state == "play":
                self.px = min(self.fw - self.PW, self.px + 2)
        elif k == " " or is_enter(k):
            if self.state in ("ready", "over"):
                self.start()
            elif self.state == "pause":
                self.state = "play"
                self.last = time.time()
                self.interval = 0.05
        elif k == "p":
            if self.state == "play":
                self.state = "pause"
                self.interval = 1.0
            elif self.state == "pause":
                self.state = "play"
                self.last = time.time()
                self.interval = 0.05
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        fw = max(20, min(60, c.w - 2))
        fh = max(8, min(30, c.h - 3))
        if (fw, fh) != (self.fw, self.fh) and self.state != "play":
            self.fw, self.fh = fw, fh
            self.px = min(self.px, fw - self.PW)
        ox = max(0, (c.w - self.fw - 2) // 2)
        oy = 1
        c.box(oy, ox, self.fh + 2, self.fw + 2, A("box"))
        c.put(0, ox, "TIME %.1fs" % self.score, A("acc"))
        bt = best("dodge") / 10.0
        c.right(0, "BEST %.1fs" % max(bt, self.score if self.state == "over" else 0), A("dim"),
                max(0, c.w - ox - self.fw - 2))
        blk = GL.dense
        for x, y, w, role in self.obs:
            yy = int(y)
            if 0 <= yy < self.fh:
                c.put(oy + 1 + yy, ox + 1 + x, blk * w, A(role))
        ship = "/A\\" if GL.mode != "fancy" else "▄█▄"
        c.put(oy + self.fh, ox + 1 + self.px, ship, A("err") if self.state == "over" else A("hi"))
        mid = oy + self.fh // 2
        if self.state == "ready":
            c.center(mid, " Space to start ", A("sel"))
        elif self.state == "over":
            c.center(mid, "  CRASHED after %.1fs  " % self.score, A("sel"))
            c.center(mid + 1, " Space: try again ", A("norm"))
        elif self.state == "pause":
            c.center(mid, "  PAUSED  ", A("selbar"))


# =========================================================================== Reaction
class Reaction(App):
    name = "Reaction"
    icon = ("░▒▓█ ", " GO! ")
    cat = "Fun"
    desc = "How fast are your reflexes? Average of 5 tries"
    interval = 1.0
    hints = (("Space", "Start / React"), ("r", "Reset"))
    TRIES = 5

    def __init__(self, os_):
        super().__init__(os_)
        self.reset()

    def reset(self):
        self.state = "idle"
        self.times = []
        self.last = None
        self.interval = 1.0

    def arm(self):
        self.state = "wait"
        self.t_go = time.time() + random.uniform(1.5, 4.5)
        self.interval = 0.01

    def tick(self):
        if self.state == "wait" and time.time() >= self.t_go:
            self.state = "go"
            self.t_shown = time.time()
            self.interval = 1.0
            return True
        return False

    def press(self):
        now = time.time()
        if self.state in ("idle", "result", "false"):
            self.arm()
        elif self.state == "done":
            self.times = []
            self.arm()
        elif self.state == "wait":
            self.state = "false"
            self.interval = 1.0
        elif self.state == "go":
            ms = int((now - self.t_shown) * 1000)
            self.last = ms
            self.times.append(ms)
            if len(self.times) >= self.TRIES:
                self.state = "done"
                avg = sum(self.times) // len(self.times)
                if record_min("reaction_ms", avg):
                    self.toast("New best average: %d ms" % avg, "ok")
            else:
                self.state = "result"

    def key(self, k):
        if k == " " or is_enter(k):
            self.press()
        elif k == "r":
            self.reset()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        st = self.state
        role = {"wait": "err", "go": "ok", "false": "warn"}.get(st)
        ph = max(3, c.h - 6)
        if role:
            line = GL.full * c.w
            for y in range(ph):
                c.put(y, 0, line, A(role))
        else:
            c.box(0, 0, ph, c.w, A("box"))
        c.hit(0, 0, ph, c.w, ("call", self.press))
        mid = ph // 2
        avg = sum(self.times) // len(self.times) if self.times else None
        msgs = {
            "idle": ["REACTION TEST", "When the screen turns green, press Space as fast as you can.",
                     "Press Space to begin"],
            "wait": ["  WAIT FOR GREEN...  "],
            "go": ["  PRESS SPACE!  "],
            "false": ["  TOO SOON!  ", "  False start - this try does not count. Space to retry.  "],
            "result": ["%d ms" % (self.last or 0), "Try %d of %d - Space for the next one" % (len(self.times), self.TRIES)],
            "done": ["Average: %d ms" % (avg or 0), "Space to go again"],
        }[st]
        for i, m in enumerate(msgs):
            attr = A("sel") if role else (A("acc2") if i == 0 else A("norm"))
            c.center(mid - len(msgs) // 2 + i * 2 - (1 if len(msgs) > 1 else 0), m, attr)
        # stats strip
        y = ph + 1
        c.put(y, 2, "Tries:", A("dim"))
        x = 9
        for i in range(self.TRIES):
            v = self.times[i] if i < len(self.times) else None
            txt = ("%4d ms" % v) if v is not None else "   -   "
            role2 = "ok" if v is not None and v < 250 else "warn" if v is not None and v < 400 else "err" if v else "dim"
            c.put(y, x, txt, A(role2))
            x += 9
        bm = best_min("reaction_ms")
        c.put(y + 2, 2, "Average: %s" % ("%d ms" % avg if avg else "-"), A("acc"))
        c.put(y + 2, 24, "Best average: %s" % ("%d ms" % bm if bm else "-"), A("dim"))
        if self.times:
            c.put(y + 3, 2, "Fastest: %d ms" % min(self.times), A("dim"))


# =========================================================================== Scramble
class Scramble(App):
    name = "Scramble"
    icon = ("R D W ", "WORD ")
    cat = "Fun"
    desc = "Unscramble as many words as you can in 90 seconds"
    interval = 1.0
    hints = (("Enter", "Submit/Start"), ("Tab", "Hint"), ("Down", "Shuffle"), ("Up", "Skip"))
    ROUND = 90
    POOL = [w for w in ALL_WORDS if 4 <= len(w) <= 8]

    def __init__(self, os_):
        super().__init__(os_)
        self.state = "ready"
        self.score = 0
        self.solved = 0
        self.ed = LineEdit("", maxlen=12)
        self.word = ""
        self.letters = ""
        self.hint = 0
        self.flash = None
        self.history = []

    def start(self):
        self.state = "play"
        self.score = 0
        self.solved = 0
        self.history = []
        self.t_end = time.time() + self.ROUND
        self.next_word()

    def next_word(self):
        self.word = random.choice(self.POOL)
        letters = list(self.word)
        for _ in range(10):
            random.shuffle(letters)
            if "".join(letters) != self.word:
                break
        self.letters = "".join(letters)
        self.hint = 0
        self.ed = LineEdit("", maxlen=12)

    def remaining(self):
        return max(0, self.t_end - time.time())

    def tick(self):
        if self.state == "play" and self.remaining() <= 0:
            self.state = "over"
            self.history.append((self.word, False))
            if self.score > best("scramble"):
                record("scramble", self.score)
                self.toast("New high score: %d" % self.score, "ok")
            return True
        return False

    def submit(self):
        guess = self.ed.text.strip().lower()
        if not guess:
            return
        if guess == self.word or (sorted(guess) == sorted(self.word) and guess in ALL_WORDS):
            pts = max(2, len(self.word) * 10 - self.hint * 8)
            self.score += pts
            self.solved += 1
            self.history.append((self.word, True))
            self.flash = ("+%d  %s" % (pts, self.word.upper()), "ok")
            self.next_word()
        else:
            self.flash = ("Nope, try again", "err")
            self.ed = LineEdit("", maxlen=12)

    def key(self, k):
        if self.state != "play":
            if is_enter(k) or k == " ":
                self.start()
                return True
            return False
        if is_enter(k):
            self.submit()
        elif k == 9:
            if self.hint < len(self.word) - 1:
                self.hint += 1
                self.ed = LineEdit(self.word[:self.hint], maxlen=12)
        elif k == curses.KEY_DOWN:
            letters = list(self.letters)
            random.shuffle(letters)
            self.letters = "".join(letters)
        elif k == curses.KEY_UP:
            self.history.append((self.word, False))
            self.flash = ("Skipped: %s" % self.word.upper(), "warn")
            self.score = max(0, self.score - 5)
            self.next_word()
        elif (is_char(k) and k.isalpha()) or is_back(k) or k in (curses.KEY_LEFT, curses.KEY_RIGHT):
            self.ed.key(k.lower() if is_char(k) else k)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        ox = max(0, (c.w - 60) // 2)
        oy = max(0, (c.h - 16) // 2)
        rem = self.remaining() if self.state == "play" else 0
        c.put(oy, ox, "SCORE %d" % self.score, A("acc"))
        c.put(oy, ox + 14, "SOLVED %d" % self.solved, A("norm"))
        c.put(oy, ox + 28, "BEST %d" % max(best("scramble"), self.score), A("dim"))
        if self.state == "play":
            c.put(oy, ox + 42, "TIME %s" % fmt_mmss(rem + 0.99), A("err") if rem < 10 else A("acc2"))
            c.bar(oy + 1, ox, 58, rem / self.ROUND, A("err") if rem < 10 else A("acc"), A("box"))
        if self.state == "ready":
            c.center(oy + 5, "Unscramble the letters to make a word.", A("hi"))
            c.center(oy + 7, "Tab reveals a letter (costs points). Down reshuffles. Up skips.", A("dim"))
            c.center(oy + 9, " Press Enter to start ", A("sel"))
            return
        if self.state == "play":
            tiles_w = len(self.letters) * 4
            tx = ox + (58 - tiles_w) // 2
            for i, ch in enumerate(self.letters):
                c.box(oy + 3, tx + i * 4, 3, 3, A("box"))
                c.put(oy + 4, tx + i * 4 + 1, ch.upper(), A("acc2"))
            c.put(oy + 7, ox + 14, "Answer:", A("dim"))
            self.ed.draw(c, oy + 7, ox + 22, 20, A("input"), A("sel"))
            c.put(oy + 8, ox + 22, "%d letters" % len(self.word), A("dim"))
            if self.flash:
                c.center(oy + 10, self.flash[0], A(self.flash[1]))
        else:
            c.center(oy + 4, "  TIME'S UP!  Final score: %d  " % self.score, A("sel"))
            c.center(oy + 6, "The last word was %s" % self.word.upper(), A("norm"))
            c.center(oy + 8, " Enter to play again ", A("acc"))
        recent = self.history[-6:]
        x = ox
        for w, ok in recent:
            c.put(oy + 13, x, w.upper(), A("ok") if ok else A("err"))
            x += len(w) + 2


# =========================================================================== Guess
class Guess(App):
    name = "Guess"
    icon = ("  ??  ", "1-100")
    cat = "Fun"
    desc = "Guess the secret number with hot/cold clues"
    interval = 1.0
    hints = (("0-9", "Type"), ("Enter", "Guess"), ("r", "Range"), ("n", "New game"))

    def __init__(self, os_):
        super().__init__(os_)
        self.lo, self.hi = 1, 100
        self.new()

    def new(self):
        self.secret = random.randint(self.lo, self.hi)
        self.guesses = []
        self.ed = LineEdit("", maxlen=7)
        self.plo, self.phi = self.lo, self.hi
        self.msg = ("Guess a number between %d and %d" % (self.lo, self.hi), "norm")
        self.won = False

    def heat(self, g):
        d = abs(g - self.secret) / float(self.hi - self.lo + 1)
        for lim, word, role in ((0.02, "Scorching!", "err"), (0.05, "Hot", "err"), (0.10, "Warm", "warn"),
                                (0.20, "Cool", "acc2"), (0.40, "Cold", "acc")):
            if d <= lim:
                return word, role
        return "Freezing", "dim"

    def guess(self):
        try:
            g = int(self.ed.text)
        except ValueError:
            return
        self.ed = LineEdit("", maxlen=7)
        if not self.lo <= g <= self.hi:
            self.msg = ("Out of range (%d-%d)" % (self.lo, self.hi), "err")
            return
        prev = self.guesses[-1] if self.guesses else None
        self.guesses.append(g)
        if g == self.secret:
            self.won = True
            n = len(self.guesses)
            self.msg = ("Correct! %d is the number. %d guesses. Enter: play again" % (g, n), "ok")
            if (self.lo, self.hi) == (1, 100) and record_min("guess100", n):
                self.toast("New best: %d guesses" % n, "ok")
            return
        word, role = self.heat(g)
        if g < self.secret:
            self.plo = max(self.plo, g + 1)
            way = "higher"
        else:
            self.phi = min(self.phi, g - 1)
            way = "lower"
        trend = ""
        if prev is not None and prev != self.secret:
            dp, dg = abs(prev - self.secret), abs(g - self.secret)
            trend = " - warmer" if dg < dp else " - colder" if dg > dp else " - same"
        self.msg = ("%s! Go %s%s" % (word, way, trend), role)

    def set_range(self):
        v = self.os.prompt("Highest number (10 - 1000000)", str(self.hi))
        if v is None:
            return
        try:
            hi = int(v)
        except ValueError:
            self.toast("Not a number", "err")
            return
        self.hi = max(10, min(1000000, hi))
        self.new()

    def key(self, k):
        if self.won and (is_enter(k) or k == " "):
            self.new()
        elif is_char(k) and k.isdigit():
            if not self.won:
                self.ed.key(k)
        elif is_back(k):
            self.ed.key(k)
        elif is_enter(k):
            self.guess()
        elif k == "r":
            self.set_range()
        elif k == "n":
            self.new()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        ox = 2
        c.put(0, ox, "Range %d - %d" % (self.lo, self.hi), A("dim"))
        bm = best_min("guess100")
        c.right(0, "Best (1-100): %s" % (bm if bm else "-"), A("dim"), 2)
        c.put(2, ox, "Your guess:", A("hi"))
        self.ed.draw(c, 2, ox + 12, 9, A("input"), A("sel"), not self.won)
        c.put(2, ox + 24, "Attempts: %d" % len(self.guesses), A("acc"))
        c.put(4, ox, self.msg[0], A(self.msg[1]))
        # number line
        lw = max(10, c.w - 2 * ox - 2)
        span = float(self.hi - self.lo) or 1.0

        def pos(v):
            return int((v - self.lo) / span * (lw - 1))

        c.put(6, ox, GL.light * lw, A("box"))
        a, b = pos(self.plo), pos(self.phi)
        if not self.won:
            c.put(6, ox + a, GL.full * max(1, b - a + 1), A("acc"))
        for g in self.guesses:
            word, role = self.heat(g)
            c.put(6, ox + pos(g), "|", A(role))
        c.put(7, ox, str(self.lo), A("dim"))
        c.right(7, str(self.hi), A("dim"), c.w - ox - lw)
        if self.won:
            c.put(6, ox + pos(self.secret), GL.diamond, A("ok"))
        # attempts history graph: each guess as a column, height = value
        gh = c.h - 11
        if gh < 3 or not self.guesses:
            return
        c.put(9, ox, "History", A("title"))
        gy = 10
        n = len(self.guesses)
        colw = max(2, min(6, (lw - 8) // max(1, n)))
        shown = self.guesses[-max(1, (lw - 8) // colw):]
        c.vline(gy, ox + 7, gh, A("box"))
        c.put(gy, ox, ("%d" % self.hi).rjust(6), A("dim"))
        c.put(gy + gh - 1, ox, ("%d" % self.lo).rjust(6), A("dim"))

        def row(v):
            return gy + gh - 1 - int((v - self.lo) / span * (gh - 1))

        if self.won:
            c.put(row(self.secret), ox + 8, GL.dot * (len(shown) * colw), A("ok"))
        for i, g in enumerate(shown):
            word, role = self.heat(g)
            x = ox + 8 + i * colw
            y = row(g)
            for yy in range(y, gy + gh):
                c.put(yy, x, GL.full * (colw - 1), A(role) if yy == y else A("box"))
            c.put(y, x, GL.full * (colw - 1), A(role))


# =========================================================================== RPS
RPS_NAMES = ["Rock", "Paper", "Scissors"]
RPS_ART = [
    ["   ____   ", "  /####\\  ", " |######| ", " |######| ", "  \\____/  "],
    ["  ______  ", " |      | ", " |      | ", " |      | ", " |______| "],
    [" O     /  ", "  \\   /   ", "   \\ /    ", "   / \\    ", " O     \\  "],
]


class RPS(App):
    name = "RPS"
    icon = ("R P S", " vs ")
    cat = "Fun"
    desc = "Rock, paper, scissors vs a CPU that learns you"
    interval = 1.0
    hints = (("r/p/s", "Throw"), ("1/2/3", "Throw"), ("n", "Reset scores"))

    def __init__(self, os_):
        super().__init__(os_)
        self.reset()

    def reset(self):
        self.hist = []
        self.score = [0, 0, 0]  # you, cpu, draws
        self.last = None
        self.streak = 0
        self.predicted = None

    def predict(self):
        h = self.hist
        for order in (3, 2, 1):
            if len(h) <= order:
                continue
            ctx = tuple(h[-order:])
            counts = [0, 0, 0]
            for i in range(order, len(h)):
                if tuple(h[i - order:i]) == ctx:
                    counts[h[i]] += 1
            if sum(counts) >= 2:
                top = max(counts)
                return random.choice([m for m in range(3) if counts[m] == top])
        if h:
            counts = [h.count(m) for m in range(3)]
            top = max(counts)
            return random.choice([m for m in range(3) if counts[m] == top])
        return None

    def play(self, me):
        pred = self.predict()
        self.predicted = pred
        if pred is None or random.random() < 0.12:
            cpu = random.randrange(3)
        else:
            cpu = (pred + 1) % 3
        self.hist.append(me)
        res = (me - cpu) % 3  # 0 draw, 1 win, 2 loss
        if res == 1:
            self.score[0] += 1
            self.streak += 1
            if self.streak > best("rps_streak"):
                record("rps_streak", self.streak)
        elif res == 2:
            self.score[1] += 1
            self.streak = 0
        else:
            self.score[2] += 1
        self.last = (me, cpu, res)

    def key(self, k):
        m = {"r": 0, "p": 1, "s": 2, "1": 0, "2": 1, "3": 2}.get(k) if is_char(k) else None
        if m is not None:
            self.play(m)
        elif k == "n":
            self.reset()
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        ox = max(0, (c.w - 56) // 2)
        oy = max(0, (c.h - 17) // 2)
        c.put(oy, ox, "YOU %d" % self.score[0], A("acc"))
        mid = "draws %d" % self.score[2]
        c.put(oy, ox + (56 - len(mid)) // 2, mid, A("dim"))
        cs = "CPU %d" % self.score[1]
        c.put(oy, ox + 56 - len(cs), cs, A("acc2"))
        if self.last:
            me, cpu, res = self.last
            for i, line in enumerate(RPS_ART[me]):
                c.put(oy + 2 + i, ox + 2, line, A("acc"))
            for i, line in enumerate(RPS_ART[cpu]):
                c.put(oy + 2 + i, ox + 44, line, A("acc2"))
            c.put(oy + 8, ox + 2, RPS_NAMES[me].center(10), A("hi"))
            c.put(oy + 8, ox + 44, RPS_NAMES[cpu].center(10), A("hi"))
            txt, role = [("DRAW", "warn"), ("YOU WIN", "ok"), ("CPU WINS", "err")][res]
            c.put(oy + 4, ox + 28 - len(txt) // 2 - 1, " %s " % txt, A("sel") if res == 1 else A(role))
            c.put(oy + 5, ox + 26, "vs", A("dim"))
        else:
            c.center(oy + 4, "Throw with r (rock), p (paper) or s (scissors)", A("hi"))
            c.center(oy + 5, "The CPU watches your habits and adapts...", A("dim"))
        # buttons
        bx = ox + 6
        for i, nm in enumerate(RPS_NAMES):
            lab = "[%s] %s" % ("rps"[i], nm)
            c.put(oy + 10, bx, lab, A("norm"))
            c.hit(oy + 10, bx, 1, len(lab), ("call", lambda i=i: self.play(i)))
            bx += len(lab) + 4
        n = sum(self.score)
        if n:
            c.put(oy + 12, ox, "Win rate", A("dim"))
            c.bar(oy + 12, ox + 10, 30, self.score[0] / float(n), A("ok"), A("box"))
            c.put(oy + 12, ox + 42, "%3d%%" % (100 * self.score[0] // n), A("ok"))
        c.put(oy + 13, ox, "Streak %d   Best streak %d" % (self.streak, best("rps_streak")), A("acc"))
        tail = "".join("RPS"[m] for m in self.hist[-30:])
        c.put(oy + 14, ox, "Your throws: " + (tail or "-"), A("dim"))
        if self.predicted is not None and self.last:
            c.put(oy + 15, ox, "CPU expected: %s" % RPS_NAMES[self.predicted], A("dim"))


# =========================================================================== Fire
class Fire(App):
    name = "Fire"
    icon = (" ░▒░ ", "▒▓█▓▒")
    cat = "Fun"
    desc = "Demoscene fire effect (also a screensaver)"
    interval = 0.08
    hints = (("+/-", "Intensity"), ("Space", "Douse/ignite"), ("w", "Wind"))
    MAXH = 63

    def __init__(self, os_):
        super().__init__(os_)
        self.saver_mode = False
        self.size = None
        self.power = 1.0
        self.lit = True
        self.wind = 0
        self.lut = None

    def init(self, w, h):
        self.size = (w, h)
        self.fw = max(4, min(60, w // 2))
        self.fh = max(4, min(26, h))
        self.rows = [[0] * self.fw for _ in range(self.fh)]
        self.noise = [random.randrange(4) for _ in range(self.fw * 4 + 7)]
        self.build_lut()

    def build_lut(self):
        if GL.mode == "fancy":
            ramp = [(" ", "dim"), ("·", "err"), (":", "err"), ("░", "err"), ("▒", "err"), ("▓", "err"),
                    ("▒", "warn"), ("▓", "warn"), ("█", "warn"), ("▓", "hi"), ("█", "hi")]
        else:
            ramp = [(" ", "dim"), (".", "err"), (":", "err"), ("░", "err"), ("▒", "err"), ("▓", "err"),
                    ("▒", "warn"), ("▓", "warn"), ("█", "warn"), ("▓", "hi"), ("█", "hi")]
        n = len(ramp)
        lut_ch, lut_role = [], []
        for v in range(self.MAXH + 1):
            idx = min(n - 1, int((v / float(self.MAXH)) ** 0.8 * n))
            ch, role = ramp[idx]
            lut_ch.append(ch * 2)
            lut_role.append(role)
        self.lut = (GL.mode, lut_ch, lut_role)

    def tick(self):
        if not self.size:
            return False
        fw, fh = self.fw, self.fh
        rows = self.rows
        # heat source
        hot = int(self.MAXH * min(1.0, self.power))
        if self.lit:
            rnd = random.random
            rows[-1] = [hot if rnd() < 0.6 else hot // 3 for _ in range(fw)]
        else:
            rows[-1] = [v // 2 for v in rows[-1]]
        decay = max(2, int(170.0 / fh))
        noise = self.noise
        nl = len(noise) - fw - 2
        wind = self.wind
        for y in range(fh - 1):
            b = rows[y + 1]
            b2 = rows[y + 2] if y + 2 < fh else b
            left = [b[0]] + b[:-1]
            right = b[1:] + [b[-1]]
            o = random.randrange(nl)
            nz = noise[o:o + fw]
            new = [(l + m + r + d - n * decay) >> 2 for l, m, r, d, n in zip(left, b, right, b2, nz)]
            if wind:
                new = new[1:] + new[:1] if wind > 0 else new[-1:] + new[:-1]
            rows[y] = [v if v > 0 else 0 for v in new]
        return True

    def key(self, k):
        if k in ("+", "="):
            self.power = min(1.0, self.power + 0.1)
        elif k == "-":
            self.power = max(0.3, self.power - 0.1)
        elif k == " ":
            self.lit = not self.lit
        elif k == "w":
            self.wind = {0: 1, 1: -1, -1: 0}[self.wind]
            self.toast("Wind: %s" % {0: "calm", 1: "left", -1: "right"}[self.wind])
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        if self.size != (c.w, c.h):
            self.init(c.w, c.h)
        if self.lut[0] != GL.mode:
            self.build_lut()
        _, lut_ch, lut_role = self.lut
        ox = (c.w - self.fw * 2) // 2
        oy = c.h - self.fh
        cache = {}
        for y, row in enumerate(self.rows[:-1]):
            if not any(row):
                continue
            x = ox
            for role, grp in itertools.groupby(row, lut_role.__getitem__):
                seg = "".join([lut_ch[v] for v in grp])
                if role != "dim":
                    attr = cache.get(role)
                    if attr is None:
                        attr = cache[role] = A(role)
                    c.put(oy + y, x, seg, attr)
                x += len(seg)
        if self.saver_mode:
            t = datetime.datetime.now().strftime("%H:%M")
            c.put(1, c.w - len(t) - 3, t, A("dim"))


# =========================================================================== Aquarium
MIRROR = str.maketrans("<>()[]{}/\\`'", "><)(][}{\\/'`")
FISH = [  # drawn facing right; mirrored for left-swimmers
    (["><>"], 1.0),
    (["><(((o>"], 0.8),
    (["  __", "\\/ o\\", "/\\__/"], 0.6),
    (["  ,--.", "><  o )", "  `--'"], 0.5),
    (["   ___", "\\_/  o\\", "/ \\___/"], 0.45),
    ([" ,", "}=(=o>", " '"], 0.9),
]


def _flip_fish(lines):
    w = max(len(ln) for ln in lines)
    return [ln.ljust(w)[::-1].translate(MIRROR) for ln in lines]


class Aquarium(App):
    name = "Aquarium"
    icon = ("><> ~ ", " o <><")
    cat = "Fun"
    desc = "Relaxing ASCII fish tank (screensaver style)"
    interval = 0.1
    hints = (("Space", "Add fish"), ("f", "Feed"), ("r", "Restock"))

    def __init__(self, os_):
        super().__init__(os_)
        self.saver_mode = False
        self.size = None
        self.fish = []
        self.bubbles = []
        self.food = []
        self.sand = None
        self.last = time.time()

    def new_fish(self, w, h, anywhere=False):
        kind = random.randrange(len(FISH))
        art, spd = FISH[kind]
        right = random.random() < 0.5
        lines = [ln for ln in art] if right else _flip_fish(art)
        fw = max(len(ln) for ln in lines)
        y = random.randint(1, max(1, h - len(lines) - 4))
        if anywhere:
            x = random.uniform(0, max(1, w - fw))
        else:
            x = -fw if right else w
        speed = spd * random.uniform(4, 9) * (1 if right else -1)
        role = random.choice(("acc", "acc2", "warn", "ok", "err", "title", "hi"))
        return {"lines": lines, "x": x, "y": float(y), "vx": speed, "w": fw, "role": role, "bob": random.random() * 6}

    def stock(self, w, h):
        self.size = (w, h)
        n = max(3, min(10, w * h // 260))
        self.fish = [self.new_fish(w, h, True) for _ in range(n)]
        self.bubbles = []
        self.food = []
        self.weeds = [(random.randrange(1, max(2, w - 1)), random.randint(2, max(3, h // 3)),
                       random.choice(("ok", "acc"))) for _ in range(max(2, w // 12))]

    def tick(self):
        if not self.size:
            return False
        w, h = self.size
        now = time.time()
        dt = min(0.3, now - self.last)
        self.last = now
        for i, f in enumerate(self.fish):
            target = None
            if self.food:
                target = min(self.food, key=lambda p: abs(p[0] - f["x"]) + abs(p[1] - f["y"]))
                dx = target[0] - (f["x"] + f["w"] / 2.0)
                if (dx > 0) != (f["vx"] > 0) and abs(dx) > 3:
                    f["vx"] = -f["vx"]
                    f["lines"] = _flip_fish(f["lines"])
                f["y"] += max(-1.0, min(1.0, target[1] - f["y"])) * dt * 3
            f["x"] += f["vx"] * dt
            f["bob"] += dt
            if f["x"] > w + 2 or f["x"] < -f["w"] - 2:
                self.fish[i] = self.new_fish(w, h)
            elif random.random() < 0.02:
                mouth = f["x"] + (f["w"] if f["vx"] > 0 else -1)
                self.bubbles.append([mouth, f["y"], random.choice(".oO" if GL.mode != "fancy" else ".o°")])
        if random.random() < 0.15:
            self.bubbles.append([random.randrange(w), h - 2.0, "."])
        nb = []
        for b in self.bubbles:
            b[1] -= dt * 4
            if b[1] > 0.5:
                if b[1] < h / 2 and b[2] == ".":
                    b[2] = "o"
                nb.append(b)
        self.bubbles = nb[-80:]
        nf = []
        for p in self.food:
            p[1] = min(h - 2.0, p[1] + dt * 1.5)
            eaten = any(abs(f["x"] + f["w"] / 2.0 - p[0]) < f["w"] / 2.0 + 0.5 and abs(f["y"] - p[1]) < 1.2
                        for f in self.fish)
            if not eaten and now - p[2] < 25:
                nf.append(p)
        self.food = nf
        return True

    def key(self, k):
        if not self.size:
            return False
        w, h = self.size
        if k == " ":
            if len(self.fish) < 25:
                self.fish.append(self.new_fish(w, h))
        elif k == "f":
            for _ in range(5):
                self.food.append([random.uniform(2, w - 2), 1.0, time.time()])
        elif k == "r":
            self.stock(w, h)
        else:
            return False
        return True

    def draw(self, c):
        A = self.A
        if self.size != (c.w, c.h):
            self.stock(c.w, c.h)
        w, h = c.w, c.h
        c.put(0, 0, ("~" * w), A("acc"))
        phase = int(time.time() * 2)
        for x, ht, role in self.weeds:
            for j in range(ht):
                sway = ((j + phase) % 2)
                c.put(h - 2 - j, x + sway, "(" if sway else ")", A(role))
        if self.sand is None or len(self.sand) != w:
            rnd = random.Random(7)
            self.sand = "".join(rnd.choice("._,.  ") for _ in range(w))
        sand = self.sand
        c.put(h - 1, 0, sand, A("warn"))
        for p in self.food:
            c.put(int(p[1]), int(p[0]), "*", A("warn"))
        for bx, by, ch in self.bubbles:
            c.put(int(by), int(bx), ch, A("acc2"))
        for f in self.fish:
            x = int(f["x"])
            y = max(1, int(f["y"] + (0.5 * math.sin(f["bob"] * 1.5) if f["w"] > 4 else 0)))
            role = A(f["role"])
            for j, ln in enumerate(f["lines"]):
                s = ln.rstrip()
                lead = len(s) - len(s.lstrip())
                s = s.lstrip()
                if s:
                    c.put(y + j, x + lead, s, role)
        if self.saver_mode:
            t = datetime.datetime.now().strftime("%H:%M")
            c.put(1, c.w - len(t) - 3, t, A("dim"))


APPS = [Sudoku, Hangman, Bricks, FourInRow, Memory, Maze, Dodge, Reaction, Scramble, Guess, RPS, Fire, Aquarium]
