"""FURY FIST - an old-school 2D fighting game (Kivy).

Runs on desktop (python main.py) and on Android (built with Buildozer).

Desktop controls: Arrows / WASD move, Z or J = punch, X or K = kick,
hold BACK to block, hold DOWN to crouch, F1 = show hitboxes.
Touch controls: on-screen buttons (shown automatically on Android).
"""
import math
import os
import random
import wave
from array import array

from kivy.config import Config
from kivy.utils import platform

ANDROID = platform == "android"
if not ANDROID:                       # must be set before the window is created
    Config.set("graphics", "width", "960")
    Config.set("graphics", "height", "540")
    Config.set("graphics", "resizable", "1")
    Config.set("input", "mouse", "mouse,disable_multitouch")

from kivy.app import App  # noqa: E402
from kivy.clock import Clock  # noqa: E402
from kivy.core.audio import SoundLoader  # noqa: E402
from kivy.core.text import Label as CoreLabel  # noqa: E402
from kivy.core.window import Window  # noqa: E402
from kivy.graphics import (Color, Ellipse, InstructionGroup, Line, Rectangle,  # noqa: E402
                           RoundedRectangle, Triangle)
from kivy.uix.widget import Widget  # noqa: E402

W, H = 800, 450          # logical resolution; scaled to fit any screen
FPS = 60
GROUND = 385             # y of the floor (fighters' feet); y grows downwards
MAX_HP = 100
SPEED = 3.6
JUMP_V = -14.5
GRAV = 0.75
ROUND_SECONDS = 60
WINS_NEEDED = 2

# y0/y1 are relative to the attacker's feet (negative = up).
# Punches are high (a crouching opponent ducks them); kicks are low (you can jump them).
MOVES = {
    "punch": dict(startup=4, active=4, recover=9, dmg=6, reach=58,
                  y0=-100, y1=-74, hitstun=15, blockstun=8, knock=4.0),
    "kick": dict(startup=7, active=5, recover=14, dmg=11, reach=76,
                 y0=-64, y1=-24, hitstun=21, blockstun=11, knock=7.0),
}

SKIN = (238, 196, 150)
OUTLINE = (20, 15, 25)
SHADOW = (35, 28, 45)


class Rect:
    """Tiny axis-aligned rectangle (y grows downwards)."""
    __slots__ = ("x", "y", "w", "h")

    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = x, y, w, h

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    def colliderect(self, o):
        return self.x < o.right and o.x < self.right and self.y < o.bottom and o.y < self.bottom

    def collidepoint(self, p):
        return self.x <= p[0] < self.right and self.y <= p[1] < self.bottom

    def inflate(self, dx, dy):
        return Rect(self.x - dx / 2, self.y - dy / 2, self.w + dx, self.h + dy)


# ----------------------------------------------------------------------------
# Drawing: logical 800x450 (y down) -> Kivy canvas (y up) with letterboxing
# ----------------------------------------------------------------------------
QUAL = 2   # text textures are rendered at 2x for sharpness


class Gfx:
    def __init__(self):
        self.g = None
        self.sc, self.ox, self.oy = 1.0, 0.0, 0.0
        self._col = None
        self.tex = {}

    def begin(self, group, sc, ox, oy):
        self.g, self.sc, self.ox, self.oy = group, sc, ox, oy
        self._col = None
        group.clear()

    def X(self, x):
        return self.ox + x * self.sc

    def Y(self, y):
        return self.oy + (H - y) * self.sc

    def color(self, c):
        if c != self._col:
            a = c[3] if len(c) > 3 else 255
            self.g.add(Color(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0, a / 255.0))
            self._col = c

    def rect(self, c, x, y, w, h, radius=0):
        self.color(c)
        pos, size = (self.X(x), self.Y(y + h)), (max(0.0, w) * self.sc, max(0.0, h) * self.sc)
        if radius:
            self.g.add(RoundedRectangle(pos=pos, size=size, radius=[radius * self.sc]))
        else:
            self.g.add(Rectangle(pos=pos, size=size))

    def outline(self, c, x, y, w, h, width=2, radius=0):
        self.color(c)
        if radius:
            self.g.add(Line(rounded_rectangle=(self.X(x), self.Y(y + h), w * self.sc, h * self.sc,
                                               radius * self.sc), width=width * self.sc))
        else:
            self.g.add(Line(rectangle=(self.X(x), self.Y(y + h), w * self.sc, h * self.sc),
                            width=width * self.sc))

    def ellipse(self, c, x, y, w, h):
        self.color(c)
        self.g.add(Ellipse(pos=(self.X(x), self.Y(y + h)), size=(w * self.sc, h * self.sc)))

    def circle(self, c, cx, cy, r, width=0):
        self.color(c)
        if width:
            self.g.add(Line(circle=(self.X(cx), self.Y(cy), r * self.sc), width=width * self.sc))
        else:
            self.g.add(Ellipse(pos=(self.X(cx - r), self.Y(cy + r)), size=(2 * r * self.sc, 2 * r * self.sc)))

    def line(self, c, a, b, w=1):
        self.color(c)
        self.g.add(Line(points=[self.X(a[0]), self.Y(a[1]), self.X(b[0]), self.Y(b[1])],
                        width=max(1.0, w * self.sc), cap="round"))

    def tri(self, c, p1, p2, p3):
        self.color(c)
        self.g.add(Triangle(points=[self.X(p1[0]), self.Y(p1[1]), self.X(p2[0]), self.Y(p2[1]),
                                    self.X(p3[0]), self.Y(p3[1])]))

    def text(self, s, size, pos, color=(255, 255, 255), anchor="center"):
        if not s:
            return
        key = (s, size)
        tex = self.tex.get(key)
        if tex is None:
            lab = CoreLabel(text=s, font_size=size * 0.75 * QUAL)
            lab.refresh()
            tex = self.tex[key] = lab.texture
        tw, th = tex.width / QUAL, tex.height / QUAL
        x0 = pos[0] - (tw / 2 if anchor == "center" else tw if anchor == "midright" else 0)
        y0 = pos[1] - th / 2
        for dx, dy, col in ((-2, 0, (0, 0, 0)), (2, 0, (0, 0, 0)), (0, -2, (0, 0, 0)),
                            (0, 2, (0, 0, 0)), (0, 0, color)):
            self.color(col)
            self.g.add(Rectangle(texture=tex, pos=(self.X(x0 + dx), self.Y(y0 + dy + th)),
                                 size=(tw * self.sc, th * self.sc)))


# ----------------------------------------------------------------------------
# Sound (synthesised into small WAV files at startup, so there are no assets)
# ----------------------------------------------------------------------------
SND = {}


def write_wav(path, freq, ms, noise=0.0, vol=0.5, sweep=0.0):
    rate = 22050
    n = int(rate * ms / 1000)
    buf = array("h")
    phase = 0.0
    for i in range(n):
        env = (1 - i / n) ** 2
        phase += 2 * math.pi * (freq + sweep * i / n) / rate
        s = math.sin(phase) * (1 - noise) + random.uniform(-1, 1) * noise
        buf.append(int(s * env * vol * 32767))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(buf.tobytes())


def init_sound(folder):
    specs = {
        "whoosh": (500, 90, 0.9, 0.25, -300),
        "hit": (150, 130, 0.6, 0.6, -80),
        "block": (320, 70, 0.2, 0.4, 0),
        "ko": (120, 500, 0.3, 0.6, -90),
        "fight": (660, 160, 0.0, 0.4, 0),
    }
    try:
        os.makedirs(folder, exist_ok=True)
        for name, args in specs.items():
            path = os.path.join(folder, name + ".wav")
            write_wav(path, *args)
            snd = SoundLoader.load(path)
            if snd:
                SND[name] = snd
    except Exception as exc:  # no audio etc. - the game still works
        print("sound disabled:", exc)


def play(name):
    snd = SND.get(name)
    if snd:
        try:
            snd.stop()
            snd.play()
        except Exception:
            pass


# ----------------------------------------------------------------------------
# Input
# ----------------------------------------------------------------------------
class Pad:
    """A set of held buttons plus the ones newly pressed this frame."""

    def __init__(self):
        self.held = set()
        self.pressed = set()


class Controls(Pad):
    """Keyboard + on-screen touch buttons merged into one Pad."""

    # Kivy/SDL key codes: arrows 273-276, letters = lowercase ASCII
    KEYS = {
        "left": (276, 97),    # left arrow, a
        "right": (275, 100),  # right arrow, d
        "up": (273, 119),     # up arrow, w
        "down": (274, 115),   # down arrow, s
        "punch": (122, 106),  # z, j
        "kick": (120, 107),   # x, k
    }

    def __init__(self):
        super().__init__()
        self.keys = set()
        self.fingers = {}        # touch uid -> logical position
        cx, cy, s, g = 125, 332, 68, 8
        self.buttons = {
            "up": Rect(cx - s // 2, cy - s // 2 - s - g, s, s),
            "down": Rect(cx - s // 2, cy - s // 2 + s + g, s, s),
            "left": Rect(cx - s // 2 - s - g, cy - s // 2, s, s),
            "right": Rect(cx - s // 2 + s + g, cy - s // 2, s, s),
            "punch": Rect(W - 205, 345, 90, 90),
            "kick": Rect(W - 100, 300, 90, 90),
        }

    def update(self):
        held = {n for n, ks in self.KEYS.items() if any(k in self.keys for k in ks)}
        for pos in self.fingers.values():
            for name, rect in self.buttons.items():
                if rect.inflate(10, 10).collidepoint(pos):
                    held.add(name)
        self.pressed = held - self.held
        self.held = held

    def draw(self, g):
        for name, r in self.buttons.items():
            on = name in self.held
            g.rect((255, 255, 255, 120 if on else 50), r.x, r.y, r.w, r.h, 14)
            g.outline((255, 255, 255, 170), r.x, r.y, r.w, r.h, 3, 14)
            cx, cy = r.x + r.w / 2, r.y + r.h / 2
            if name in ("punch", "kick"):
                g.text("P" if name == "punch" else "K", 40, (cx, cy))
                continue
            col = (255, 255, 255, 210)
            if name == "up":
                g.tri(col, (cx, r.y + 14), (cx - 18, r.bottom - 18), (cx + 18, r.bottom - 18))
            elif name == "down":
                g.tri(col, (cx, r.bottom - 14), (cx - 18, r.y + 18), (cx + 18, r.y + 18))
            elif name == "left":
                g.tri(col, (r.x + 14, cy), (r.right - 18, cy - 18), (r.right - 18, cy + 18))
            else:
                g.tri(col, (r.right - 14, cy), (r.x + 18, cy - 18), (r.x + 18, cy + 18))


# ----------------------------------------------------------------------------
# CPU opponent
# ----------------------------------------------------------------------------
class AI:
    def __init__(self):
        self.mode = "wait"
        self.t = 0
        self.fresh = False

    def pick(self, dist, foe):
        r = random.random()
        if foe.state == "attack" and dist < 115 and r < 0.6:
            self.mode = "block"
        elif dist > 190:
            self.mode = "approach" if r < .7 else "jump" if r < .82 else "wait"
        elif dist > 95:
            self.mode = ("approach" if r < .3 else "kick" if r < .55 else
                         "wait" if r < .75 else "retreat" if r < .88 else "jump")
        else:
            self.mode = ("punch" if r < .35 else "kick" if r < .52 else
                         "block" if r < .7 else "retreat" if r < .85 else "crouch")
        self.t = random.randint(10, 28)
        self.fresh = True

    def think(self, me, foe):
        pad = Pad()
        dist = abs(foe.x - me.x)
        toward, away = ("right", "left") if foe.x > me.x else ("left", "right")
        if self.t <= 0 or (foe.state == "attack" and dist < 115 and self.mode != "block"
                           and random.random() < 0.07):
            self.pick(dist, foe)
        self.t -= 1
        m = self.mode
        if m == "approach":
            pad.held.add(toward)
        elif m in ("retreat", "block"):
            pad.held.add(away)
        elif m == "crouch":
            pad.held.add("down")
        elif m == "jump":
            pad.held.update(("up", toward))
        if self.fresh:
            if m == "punch":
                pad.pressed.add("punch")
            elif m in ("kick", "crouch"):
                pad.pressed.add("kick")
        self.fresh = False
        return pad


# ----------------------------------------------------------------------------
# Fighter
# ----------------------------------------------------------------------------
class Fighter:
    def __init__(self, x, facing, body, accent, name):
        self.sx, self.sf = x, facing
        self.body, self.accent, self.name = body, accent, name
        self.wins = 0
        self.reset()

    def reset(self):
        self.x, self.y = float(self.sx), float(GROUND)
        self.vx = self.vy = 0.0
        self.facing = self.sf
        self.hp = MAX_HP
        self.shown_hp = float(MAX_HP)
        self.state = "idle"      # idle | attack | hit | block | ko
        self.t = 0
        self.stun = 0
        self.move = None
        self.landed = False      # current attack already connected
        self.crouch = False
        self.back_held = False
        self.anim = 0

    @property
    def grounded(self):
        return self.y >= GROUND

    def hurtbox(self):
        if self.state == "ko" and self.grounded:
            return Rect(self.x - 45, self.y - 22, 90, 22)
        h = 70 if (self.crouch and self.grounded) else (110 if self.grounded else 100)
        return Rect(self.x - 20, self.y - h, 40, h)

    def attack_rect(self):
        m = MOVES[self.move]
        a = self.x + self.facing * 15
        b = self.x + self.facing * (20 + m["reach"])
        left, right = min(a, b), max(a, b)
        return Rect(left, self.y + m["y0"], right - left, m["y1"] - m["y0"])

    def start(self, name):
        self.state, self.move, self.t, self.landed = "attack", name, 0, False
        if self.grounded:
            self.vx = 0.0
        play("whoosh")

    def hurt(self, dmg, direction, stun, knock, blocked):
        if blocked:
            self.hp = max(1, self.hp - max(1, dmg // 4))   # chip damage can't KO
            self.state, self.stun = "block", stun
            self.vx = direction * knock * 0.8
            return
        self.hp -= dmg
        self.state, self.stun, self.move = "hit", stun, None
        self.crouch = False
        self.vx = direction * knock
        if not self.grounded:
            self.vy = -5.0
        if self.hp <= 0:
            self.hp = 0
            self.state = "ko"
            self.vx = direction * 6.0
            self.vy = -9.0

    def update(self, pad, foe):
        self.anim += 1
        if self.state == "idle" and self.grounded:
            self.facing = 1 if foe.x >= self.x else -1
        back = "left" if self.facing == 1 else "right"
        self.back_held = back in pad.held

        if self.state == "ko":
            self.x += self.vx
            if self.grounded:
                self.vx *= 0.9
        elif self.state in ("hit", "block"):
            self.x += self.vx
            self.vx *= 0.82
            self.stun -= 1
            if self.stun <= 0:
                self.state = "idle"
        elif self.state == "attack":
            self.t += 1
            self.x += self.vx
            if self.grounded:
                self.vx *= 0.8
            m = MOVES[self.move]
            if self.t >= m["startup"] + m["active"] + m["recover"]:
                self.state, self.move = "idle", None

        if self.state == "idle":
            if self.grounded:
                self.crouch = "down" in pad.held
                if self.crouch:
                    self.vx = 0.0
                else:
                    d = ("right" in pad.held) - ("left" in pad.held)
                    self.vx = d * SPEED * (0.8 if d == -self.facing else 1.0)
                    if "up" in pad.held:
                        self.vy = JUMP_V
            self.x += self.vx
            if "punch" in pad.pressed:
                self.start("punch")
            elif "kick" in pad.pressed:
                self.start("kick")

        if self.y < GROUND or self.vy < 0:
            self.crouch = False if self.state != "block" else self.crouch
            self.vy += GRAV
            self.y += self.vy
            if self.y >= GROUND:
                self.y, self.vy = float(GROUND), 0.0
                if self.state in ("idle", "attack"):
                    self.vx = 0.0

        if self.shown_hp > self.hp:
            self.shown_hp = max(float(self.hp), self.shown_hp - 0.5)

    # -- drawing -------------------------------------------------------------
    def draw(self, g):
        f = self.facing
        x, y = self.x, self.y
        sw = max(16, 60 - int((GROUND - y) / 3))
        g.ellipse(SHADOW, x - sw / 2, GROUND - 5, sw, 10)
        pants = tuple(int(v * 0.55) for v in self.body)
        flash = self.state in ("hit", "ko") and (self.anim // 3) % 2 == 0
        gi = (255, 255, 255) if flash else self.body

        if self.state == "ko" and self.grounded:      # lying on the floor
            def seg(a, b, color, th):
                x0, x1 = sorted((x + f * a, x + f * b))
                g.rect(color, x0, y - th, x1 - x0, th, 5)
            seg(-40, 8, gi, 22)
            seg(8, 46, pants, 18)
            hx, hy = x - f * 52, y - 14
            g.circle(SKIN, hx, hy, 13)
            g.rect(self.accent, hx - 3, hy - 13, 6, 26)
            return

        crouch = self.crouch and self.grounded
        h = 72 if crouch else 108
        lean = -f * 6 if self.state == "hit" else 0
        walking = self.state == "idle" and self.grounded and abs(self.vx) > 0.1
        walk = math.sin(self.anim * 0.4) * 9 if walking else 0
        m = MOVES.get(self.move) if self.move else None
        ext = 0.0
        if self.state == "attack" and m:
            su, ac, rc = m["startup"], m["active"], m["recover"]
            if self.t < su:
                ext = 0.3 + 0.7 * self.t / su
            elif self.t < su + ac:
                ext = 1.0
            else:
                ext = max(0.0, 1 - (self.t - su - ac) / rc)

        hip_y = y - h * 0.42
        sh_y = y - h * 0.78
        hip = (x + lean * 0.5, hip_y)
        shoulder = (x + lean, sh_y)

        if not self.grounded:
            back_foot, front_foot = (x - f * 12, y - 16), (x + f * 14, y - 8)
        elif crouch:
            back_foot, front_foot = (x - f * 22, y), (x + f * 22, y)
        else:
            back_foot, front_foot = (x - f * 16 - walk, y), (x + f * 16 + walk, y)
        if self.state == "attack" and self.move == "kick":
            front_foot = (x + f * (20 + m["reach"] * 0.9 * ext), hip_y + 2)

        # back arm + back leg
        g.line(SKIN, shoulder, (x + f * 8 + lean, sh_y + 16), 9)
        g.line(pants, hip, back_foot, 13)
        # torso
        top = y - h + 26
        th = max(10.0, hip_y - top)
        tx = x + lean * 0.7 - 17
        g.rect(gi, tx, top, 34, th, 6)
        g.outline(OUTLINE, tx, top, 34, th, 2, 6)
        g.rect(self.accent, tx, top + th - 8, 34, 6)
        # front leg + feet
        g.line(pants, hip, front_foot, 13)
        for ft in (back_foot, front_foot):
            g.ellipse(OUTLINE, ft[0] - 9, ft[1] - 5, 18, 9)
        # head
        hx, hy = x + lean, y - h + 13
        g.circle(SKIN, hx, hy, 13)
        g.ellipse((25, 20, 20), hx - 13, hy - 16, 26, 13)
        g.rect(self.accent, hx - 13, hy - 4, 26, 5)
        g.line(self.accent, (hx - f * 12, hy - 2), (hx - f * 26, hy - 2 + math.sin(self.anim * 0.3) * 4), 4)
        g.circle(OUTLINE, hx + f * 6, hy + 1, 2)
        # front arm
        if self.state == "attack" and self.move == "punch":
            fist = (x + f * (18 + m["reach"] * ext), sh_y)
        elif self.state == "block":
            fist = (x + f * 16 + lean, y - h + 24)
        else:
            fist = (x + f * 20 + lean, sh_y + 12)
        g.line(SKIN, shoulder, fist, 10)
        g.circle(self.accent, fist[0], fist[1], 7)


# ----------------------------------------------------------------------------
# Game
# ----------------------------------------------------------------------------
class Game:
    def __init__(self):
        self.ctl = Controls()
        self.show_touch = ANDROID
        self.debug = False
        self.ai = AI()
        self.p1 = Fighter(230, 1, (200, 40, 40), (255, 255, 255), "KAGE")
        self.p2 = Fighter(570, -1, (40, 90, 200), (255, 220, 0), "RUSH")
        self.mode, self.t = "title", 0
        self.round, self.timer = 1, ROUND_SECONDS * FPS
        self.shake = self.hitstop = 0
        self.fx = []
        self.msg = ""

    # -- flow ----------------------------------------------------------------
    def start_match(self):
        self.p1.wins = self.p2.wins = 0
        self.round = 1
        self.new_round()

    def new_round(self):
        self.p1.reset()
        self.p2.reset()
        self.timer = ROUND_SECONDS * FPS
        self.fx.clear()
        self.shake = self.hitstop = 0
        self.mode, self.t = "intro", 0

    def end_round(self):
        a, b = self.p1, self.p2
        timeout = a.hp > 0 and b.hp > 0
        winner = a if a.hp > b.hp else b if b.hp > a.hp else None
        self.msg = "TIME UP" if timeout else "K.O.!"
        if winner is None:
            self.msg = "DRAW"
        else:
            winner.wins += 1
        if not timeout:
            play("ko")
        self.mode, self.t = "ko_wait", 0

    def separate(self):
        a, b = self.p1, self.p2
        if a.state != "ko" and b.state != "ko":
            ra, rb = a.hurtbox(), b.hurtbox()
            if ra.colliderect(rb):
                overlap = min(ra.right, rb.right) - max(ra.x, rb.x)
                d = 1 if a.x < b.x else -1
                a.x -= d * overlap / 2
                b.x += d * overlap / 2
        for f in (a, b):
            f.x = max(30.0, min(W - 30.0, f.x))

    def resolve(self, att, dfn):
        if att.state != "attack" or att.landed or dfn.state == "ko":
            return
        m = MOVES[att.move]
        if not (m["startup"] <= att.t < m["startup"] + m["active"]):
            return
        if not att.attack_rect().colliderect(dfn.hurtbox()):
            return
        att.landed = True
        blocked = dfn.grounded and dfn.back_held and dfn.state in ("idle", "block")
        dfn.hurt(m["dmg"], att.facing, m["blockstun"] if blocked else m["hitstun"], m["knock"], blocked)
        play("block" if blocked else "hit")
        hx = dfn.x - att.facing * 12
        hy = att.y + (m["y0"] + m["y1"]) / 2
        self.fx.append([hx, hy, 0, blocked])
        big = m["dmg"] >= 10
        self.hitstop = 3 if blocked else (9 if big else 6)
        self.shake = 0 if blocked else (8 if big else 4)
        if att.grounded and (blocked or dfn.x <= 31 or dfn.x >= W - 31):
            att.vx = -att.facing * (3.0 if not blocked else 2.0)   # pushback / corner pressure

    def step(self, tap):
        self.t += 1
        if self.mode == "title":
            if tap:
                self.start_match()
            return
        if self.mode == "match_end":
            if self.t > 60 and tap:
                self.mode, self.t = "title", 0
            return

        for fx in self.fx:
            fx[2] += 1
        self.fx = [fx for fx in self.fx if fx[2] <= 8]
        self.shake = max(0, self.shake - 1)
        if self.hitstop > 0:
            self.hitstop -= 1
            return

        fighting = self.mode == "fight"
        pad1 = self.ctl if fighting else Pad()
        pad2 = self.ai.think(self.p2, self.p1) if fighting else Pad()
        slowmo = self.mode == "ko_wait" and self.t < 70 and self.t % 2
        if not slowmo:
            self.p1.update(pad1, self.p2)
            self.p2.update(pad2, self.p1)
            self.separate()
            self.resolve(self.p1, self.p2)
            self.resolve(self.p2, self.p1)

        if self.mode == "intro":
            if self.t == 60:
                play("fight")
            if self.t >= 100:
                self.mode, self.t = "fight", 0
        elif fighting:
            self.timer -= 1
            if self.p1.hp <= 0 or self.p2.hp <= 0 or self.timer <= 0:
                self.end_round()
        elif self.mode == "ko_wait" and self.t >= 150:
            if self.p1.wins >= WINS_NEEDED or self.p2.wins >= WINS_NEEDED:
                self.msg = "YOU WIN!" if self.p1.wins >= WINS_NEEDED else "YOU LOSE"
                self.mode, self.t = "match_end", 0
            else:
                if self.p1.wins + self.p2.wins >= self.round:
                    self.round += 1
                self.new_round()

    # -- rendering -------------------------------------------------------------
    def draw_background(self, g):
        top, bot = (45, 20, 95), (255, 150, 90)
        band = 6
        for y in range(0, GROUND, band):
            t = y / GROUND
            g.rect(tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)), 0, y, W, band + 1)
        g.circle((255, 225, 130), W / 2, 270, 80)
        rnd = random.Random(7)
        x = 0
        while x < W:                                   # skyline
            bw, bh = rnd.randint(40, 90), rnd.randint(60, 190)
            g.rect((32, 20, 52), x, GROUND - bh, min(bw, W - x), bh)
            for wy in range(GROUND - bh + 10, GROUND - 10, 18):
                for wx in range(x + 8, x + bw - 8, 14):
                    if rnd.random() < 0.35 and wx + 6 <= W:
                        g.rect((255, 210, 110), wx, wy, 6, 8)
            x += bw
        g.rect((62, 46, 74), 0, GROUND, W, H - GROUND)      # floor
        g.rect((95, 70, 100), 0, GROUND, W, 4)
        for i in range(1, 6):
            yy = GROUND + i * i * 2 + 4
            g.line((80, 60, 90), (0, yy), (W, yy), 1)
        for xe in range(0, W + 1, 100):
            g.line((80, 60, 90), (W / 2 + (xe - W / 2) / 3.0, GROUND + 4), (xe, H), 1)

    def draw_hud(self, g):
        bw, bh, top = 330, 20, 20
        for f, left in ((self.p1, True), (self.p2, False)):
            bx = 28 if left else W - 28 - bw
            g.rect((15, 15, 25), bx - 4, top - 4, bw + 8, bh + 8, 3)
            g.rect((90, 20, 20), bx, top, bw, bh)
            lag, cur = bw * f.shown_hp / MAX_HP, bw * f.hp / MAX_HP
            g.rect((235, 120, 30), bx if left else bx + bw - lag, top, lag, bh)
            g.rect((250, 225, 50), bx if left else bx + bw - cur, top, cur, bh)
            g.outline((255, 255, 255), bx - 4, top - 4, bw + 8, bh + 8, 2)
            g.text(f.name, 24, (bx, top + bh + 18) if left else (bx + bw, top + bh + 18),
                   anchor="midleft" if left else "midright")
            for i in range(WINS_NEEDED):
                px = bx + 8 + i * 18 if left else bx + bw - 8 - i * 18
                g.circle((255, 220, 0), px, top + bh + 42, 6, 0 if i < f.wins else 2)
        g.rect((15, 15, 25), W / 2 - 36, 14, 72, 46, 4)
        secs = max(0, math.ceil(self.timer / FPS))
        g.text(str(secs), 46, (W / 2, 38), (255, 80, 60) if secs <= 10 else (255, 235, 90))

    def draw_fx(self, g):
        for x, y, t, blocked in self.fx:
            r = 6 + t * 3
            col = (130, 200, 255) if blocked else (255, 240, 120)
            for k in range(8):
                ang = k * math.pi / 4
                g.line(col, (x + math.cos(ang) * r * 0.45, y + math.sin(ang) * r * 0.45),
                       (x + math.cos(ang) * r, y + math.sin(ang) * r), 3)

    def draw_debug(self, g):
        for f in (self.p1, self.p2):
            r = f.hurtbox()
            g.outline((0, 255, 0), r.x, r.y, r.w, r.h, 1)
            if f.state == "attack":
                r = f.attack_rect()
                g.outline((255, 0, 0), r.x, r.y, r.w, r.h, 1)

    def render(self, g):
        self.p2.draw(g)
        self.p1.draw(g)
        if self.mode == "title":
            g.text("FURY FIST", 120, (W // 2, 130), (255, 220, 60))
            g.text("OLD-SCHOOL 2D FIGHTER", 34, (W // 2, 200))
            if (self.t // 30) % 2 == 0:
                g.text("TAP / PRESS ENTER TO START", 40, (W // 2, 290))
            g.text("Arrows/WASD move   Z punch   X kick   hold BACK to block",
                   24, (W // 2, 340), (230, 230, 230))
            return
        self.draw_fx(g)
        if self.debug:
            self.draw_debug(g)
        self.draw_hud(g)
        if self.mode == "intro":
            if self.t < 60:
                g.text("ROUND %d" % self.round, 80, (W // 2, 180))
            elif self.t < 100:
                g.text("FIGHT!", 100, (W // 2, 180), (255, 220, 60))
        elif self.mode == "ko_wait":
            g.text(self.msg, 110, (W // 2, 180), (255, 80, 60))
        elif self.mode == "match_end":
            g.text(self.msg, 110, (W // 2, 170), (255, 220, 60))
            if (self.t // 30) % 2 == 0:
                g.text("TAP / PRESS ENTER", 36, (W // 2, 250))
        if self.show_touch and self.mode in ("fight", "intro"):
            self.ctl.draw(g)


# ----------------------------------------------------------------------------
# Kivy glue
# ----------------------------------------------------------------------------
class GameWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.game = Game()
        self.ctl = self.game.ctl
        self.gfx = Gfx()
        self.static = InstructionGroup()     # background, rebuilt only when needed
        self.dyn = InstructionGroup()        # everything else, rebuilt every frame
        self.canvas.add(self.static)
        self.canvas.add(self.dyn)
        self.bg_key = None
        self.acc = 0.0
        self.tap = False
        init_sound(os.path.join(App.get_running_app().user_data_dir, "sfx"))
        Window.bind(on_key_down=self._key_down, on_key_up=self._key_up)
        Clock.schedule_interval(self.tick, 1.0 / FPS)

    # layout helpers
    def layout(self):
        w, h = float(self.width), float(self.height)
        sc = max(0.01, min(w / W, h / H))
        return sc, (w - W * sc) / 2, (h - H * sc) / 2

    def logical(self, touch):
        sc, ox, oy = self.layout()
        return ((touch.x - ox) / sc, H - (touch.y - oy) / sc)

    # input
    def on_touch_down(self, touch):
        self.ctl.fingers[touch.uid] = self.logical(touch)
        self.tap = True
        if getattr(touch, "device", "") != "mouse":
            self.game.show_touch = True
        return True

    def on_touch_move(self, touch):
        if touch.uid in self.ctl.fingers:
            self.ctl.fingers[touch.uid] = self.logical(touch)
        return True

    def on_touch_up(self, touch):
        self.ctl.fingers.pop(touch.uid, None)
        return True

    def _key_down(self, window, key, *args):
        self.ctl.keys.add(key)
        if key in (13, 271, 32):          # enter, keypad enter, space
            self.tap = True
        elif key == 282:                  # F1
            self.game.debug = not self.game.debug
        return False

    def _key_up(self, window, key, *args):
        self.ctl.keys.discard(key)
        return False

    # main loop: fixed 60 Hz logic, one draw per frame
    def tick(self, dt):
        self.acc = min(self.acc + dt, 0.25)
        step = 1.0 / FPS
        while self.acc >= step:
            self.acc -= step
            self.ctl.update()
            tap, self.tap = self.tap, False
            self.game.step(tap)
        self.draw()

    def draw(self):
        sc, ox, oy = self.layout()
        g = self.game
        s = g.shake
        sx = random.randint(-s, s) if s else 0
        sy = random.randint(-s, s) if s else 0
        ox, oy = ox + sx * sc, oy - sy * sc
        key = (self.width, self.height, sx, sy)
        if key != self.bg_key:
            self.bg_key = key
            self.gfx.begin(self.static, sc, ox, oy)
            g.draw_background(self.gfx)
        self.gfx.begin(self.dyn, sc, ox, oy)
        g.render(self.gfx)


class FuryFistApp(App):
    title = "Fury Fist"

    def build(self):
        Window.clearcolor = (0, 0, 0, 1)
        return GameWidget()

    def on_pause(self):
        return True       # keep the app alive when it goes to the background


if __name__ == "__main__":
    FuryFistApp().run()
