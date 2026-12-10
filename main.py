"""FURY FIST - an old-school 2D fighting game (Kivy), with pixel-art fighters.

Runs on desktop (python main.py) and on Android (built with Buildozer).

Desktop controls: Arrows / WASD move, Z or J = light slash, X or K = heavy slash,
hold BACK to block, hold DOWN to crouch, F1 = show hitboxes.
Touch controls: on-screen buttons (shown automatically on Android).

Sprites live in assets/<character>/*.png (horizontal strips of equal-sized frames).
If they are missing the game falls back to simple drawn fighters.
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
from kivy.core.image import Image as CoreImage  # noqa: E402
from kivy.core.text import Label as CoreLabel  # noqa: E402
from kivy.core.window import Window  # noqa: E402
from kivy.graphics import (Color, Ellipse, InstructionGroup, Line, PopMatrix,  # noqa: E402
                           PushMatrix, Rectangle, Rotate, RoundedRectangle, Triangle)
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

SKIN = (238, 196, 150)
OUTLINE = (20, 15, 25)
SHADOW = (35, 28, 45)
ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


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
# Characters: sprite sheets + move data
# ----------------------------------------------------------------------------
def move(anim, n, ticks, first, nact, hold=0, **stats):
    """A move built from an animation of n frames.

    ticks  = game frames each sprite frame is shown for
    first  = first sprite frame that can hurt (the slash appears here)
    nact   = number of sprite frames that can hurt
    hold   = extra game frames spent recovering on the last frame
    """
    d = dict(anim=anim, ticks=ticks, startup=first * ticks, active=nact * ticks,
             recover=(n - first - nact) * ticks + hold)
    d.update(stats)
    return d


# anims: name -> (file, number of frames, game frames per sprite frame)
CHAR_DEFS = {
    "samurai": dict(
        name="SAMURAI", folder="samurai", fw=96, fh=96, feet=81, cx=47.3, scale=3.3,
        body=(200, 40, 40), accent=(255, 255, 255),
        anims={
            "idle": ("idle.png", 10, 6),
            "walk": ("run.png", 16, 2),
            "hurt": ("hurt.png", 4, 3),
            "attack": ("attack1.png", 7, 2),
        },
        air_frame=("walk", 4),          # no jump art: hold a mid-stride run frame
        # x of the feet in every attack frame, so the body stays under its hitbox
        pin={"attack": [52.8, 52.8, 52.5, 52.5, 59.8, 56.2, 56.2]},
        moves={
            "light": move("attack", 7, 2, 4, 2, hold=6, dmg=6, reach=80, y0=-100, y1=-60,
                          hitstun=15, blockstun=8, knock=4.0, lunge=3.0),
            "heavy": move("attack", 7, 3, 4, 2, hold=10, dmg=12, reach=90, y0=-75, y1=-15,
                          hitstun=21, blockstun=11, knock=7.0, lunge=5.0),
        },
    ),
    "knight": dict(
        name="KNIGHT", folder="knight", fw=112, fh=96, feet=84, cx=53.3, scale=3.3,
        body=(60, 110, 210), accent=(255, 200, 60),
        anims={
            "idle": ("idle.png", 14, 5),
            "walk": ("walk.png", 8, 3),
            "hurt": ("hurt.png", 8, 2),
            "block": ("block.png", 6, 2),
            "death": ("death.png", 15, 5),
            "jump_start": ("jump_start.png", 3, 5),
            "jump_mid": ("jump_transition.png", 3, 5),
            "jump_fall": ("jump_fall.png", 3, 5),
            "attack1": ("attack1.png", 8, 2),
            "attack2": ("attack2.png", 9, 2),
            "attack3": ("attack3.png", 11, 3),
        },
        pin={
            "attack1": [53.2, 55.2, 53.9, 60.7, 60.6, 59.1, 58.9, 57.0],
            "attack2": [55.4, 54.0, 54.5, 54.9, 55.6, 54.7, 56.9, 57.1, 57.4],
            "attack3": [56.9, 54.5, 52.8, 54.0, 69.9, 68.8, 62.4, 61.6, 59.0, 56.8, 57.9],
        },
        moves={
            "light": move("attack1", 8, 2, 3, 2, hold=4, dmg=6, reach=70, y0=-95, y1=-55,
                          hitstun=15, blockstun=8, knock=4.0, lunge=3.0),
            "heavy": move("attack3", 11, 3, 4, 2, dmg=13, reach=58, y0=-140, y1=-30,
                          hitstun=21, blockstun=11, knock=7.0, lunge=6.0),
            "air_light": move("attack2", 9, 2, 4, 2, dmg=7, reach=70, y0=-80, y1=35,
                              hitstun=15, blockstun=8, knock=4.0),
            "air_heavy": move("attack2", 9, 3, 4, 2, dmg=11, reach=78, y0=-80, y1=40,
                              hitstun=20, blockstun=10, knock=6.0),
        },
    ),
}
CHAR_ORDER = ["samurai", "knight"]


class Strip:
    """One animation: a horizontal strip of equal-sized frames, plus mirrored copies."""

    def __init__(self, path, n, fw, fh):
        tex = CoreImage(path).texture
        if tex.width < n * fw or tex.height < fh:
            raise ValueError("%s is smaller than expected" % path)
        tex.mag_filter = "nearest"          # crisp pixel art
        tex.min_filter = "nearest"
        self.n = n
        self.right = [tex.get_region(i * fw, 0, fw, fh) for i in range(n)]
        self.left = []
        for i in range(n):
            r = tex.get_region(i * fw, 0, fw, fh)
            r.flip_horizontal()
            self.left.append(r)


class Char:
    def __init__(self, key, d):
        self.key, self.name = key, d["name"]
        self.folder, self.fw, self.fh = d["folder"], d["fw"], d["fh"]
        self.feet, self.cx, self.scale = d["feet"], d["cx"], d["scale"]
        self.body, self.accent = d["body"], d["accent"]
        self.anims = d["anims"]
        self.air_frame = d.get("air_frame")
        self.pin = d.get("pin", {})
        self.moves = dict(d["moves"])
        for n in ("light", "heavy"):    # characters without special air art reuse the ground move
            self.moves.setdefault("air_" + n, dict(self.moves[n], y1=max(self.moves[n]["y1"], 30)))
        self.strips = None

    def load(self):
        try:
            self.strips = {name: Strip(os.path.join(ASSET_DIR, self.folder, f), n, self.fw, self.fh)
                           for name, (f, n, _t) in self.anims.items()}
        except Exception as exc:          # missing/odd files: use drawn placeholder fighters
            print("sprites unavailable for", self.key, "-", exc)
            self.strips = None

    def blit(self, g, anim, idx, x, y, facing, sy=1.0, tint=(255, 255, 255), angle=0, scale=None):
        """Draw frame idx of anim with the feet at (x, y)."""
        strip = self.strips[anim]
        tex = (strip.right if facing == 1 else strip.left)[idx % strip.n]
        s = scale or self.scale
        pin = self.pin.get(anim)
        cx = pin[idx % len(pin)] if pin else self.cx
        off = cx if facing == 1 else self.fw - cx
        g.image(tex, x - off * s, y - self.feet * s * sy, self.fw * s, self.fh * s * sy,
                tint, angle, (x, y - 15))

    def idle_frame(self, tick):
        _f, n, ticks = self.anims["idle"]
        return (tick // ticks) % n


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

    def image(self, tex, x, y, w, h, tint=(255, 255, 255), angle=0, origin=None):
        """Draw a texture with its top-left corner at logical (x, y)."""
        self.color(tint)
        if angle:
            self.g.add(PushMatrix())
            self.g.add(Rotate(angle=angle, origin=(self.X(origin[0]), self.Y(origin[1]))))
        self.g.add(Rectangle(texture=tex, pos=(self.X(x), self.Y(y + h)), size=(w * self.sc, h * self.sc)))
        if angle:
            self.g.add(PopMatrix())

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
        "light": (122, 106),  # z, j
        "heavy": (120, 107),  # x, k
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
            "light": Rect(W - 205, 345, 90, 90),
            "heavy": Rect(W - 100, 300, 90, 90),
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
            if name in ("light", "heavy"):
                g.text(name.upper(), 26, (cx, cy))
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
        if foe.state == "attack" and dist < 125 and r < 0.6:
            self.mode = "block"
        elif dist > 210:
            self.mode = "approach" if r < .7 else "jump" if r < .82 else "wait"
        elif dist > 110:
            self.mode = ("approach" if r < .3 else "heavy" if r < .55 else
                         "wait" if r < .75 else "retreat" if r < .88 else "jump")
        else:
            self.mode = ("light" if r < .35 else "heavy" if r < .52 else
                         "block" if r < .7 else "retreat" if r < .85 else "crouch")
        self.t = random.randint(10, 28)
        self.fresh = True

    def think(self, me, foe):
        pad = Pad()
        dist = abs(foe.x - me.x)
        toward, away = ("right", "left") if foe.x > me.x else ("left", "right")
        if self.t <= 0 or (foe.state == "attack" and dist < 125 and self.mode != "block"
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
            if m == "light":
                pad.pressed.add("light")
            elif m in ("heavy", "crouch"):
                pad.pressed.add("heavy")
        self.fresh = False
        return pad


# ----------------------------------------------------------------------------
# Fighter
# ----------------------------------------------------------------------------
def limb(g, color, a, b, w):
    g.line(color, a, b, w)


class Fighter:
    def __init__(self, x, facing, char):
        self.sx, self.sf = x, facing
        self.wins = 0
        self.set_char(char)
        self.reset()

    def set_char(self, char):
        self.char = char
        self.name, self.body, self.accent = char.name, char.body, char.accent

    def reset(self):
        self.x, self.y = float(self.sx), float(GROUND)
        self.vx = self.vy = 0.0
        self.facing = self.sf
        self.hp = MAX_HP
        self.shown_hp = float(MAX_HP)
        self.state = "idle"      # idle | attack | hit | block | ko
        self.t = 0
        self.stun = self.stun_total = 0
        self.ko_t = 0
        self.move = None         # "light" / "heavy" while attacking
        self.cur = None          # the move data of the current attack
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
        m = self.cur
        a = self.x + self.facing * 15
        b = self.x + self.facing * (20 + m["reach"])
        left, right = min(a, b), max(a, b)
        return Rect(left, self.y + m["y0"], right - left, m["y1"] - m["y0"])

    def start(self, name):
        self.cur = self.char.moves[name if self.grounded else "air_" + name]
        self.state, self.move, self.t, self.landed = "attack", name, 0, False
        self.vx = self.facing * self.cur.get("lunge", 0.0) if self.grounded else self.vx
        play("whoosh")

    def hurt(self, dmg, direction, stun, knock, blocked):
        self.stun = self.stun_total = stun
        if blocked:
            self.hp = max(1, self.hp - max(1, dmg // 4))   # chip damage can't KO
            self.state = "block"
            self.vx = direction * knock * 0.8
            return
        self.hp -= dmg
        self.state, self.move, self.cur = "hit", None, None
        self.crouch = False
        self.vx = direction * knock
        if not self.grounded:
            self.vy = -5.0
        if self.hp <= 0:
            self.hp = 0
            self.state = "ko"
            self.ko_t = 0
            self.vx = direction * 6.0
            self.vy = -9.0

    def update(self, pad, foe):
        self.anim += 1
        if self.state == "idle" and self.grounded:
            self.facing = 1 if foe.x >= self.x else -1
        back = "left" if self.facing == 1 else "right"
        self.back_held = back in pad.held

        if self.state == "ko":
            self.ko_t += 1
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
            m = self.cur
            if self.t >= m["startup"] + m["active"] + m["recover"]:
                self.state, self.move, self.cur = "idle", None, None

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
            if "light" in pad.pressed:
                self.start("light")
            elif "heavy" in pad.pressed:
                self.start("heavy")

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
        sw = max(16, 60 - int((GROUND - self.y) / 3))
        g.ellipse(SHADOW, self.x - sw / 2, GROUND - 5, sw, 10)
        if self.char.strips is None:
            self.draw_placeholder(g)
            return
        c, a, f = self.char, self.char.anims, self.facing
        sy, tint, angle = 1.0, (255, 255, 255), 0
        if self.state == "ko":
            if "death" in a:
                anim = "death"
                idx = min(a[anim][1] - 1, self.ko_t // a[anim][2])
            elif self.grounded:                       # no death art: lie down
                anim, idx, angle = "hurt", a["hurt"][1] - 1, (90 if f == 1 else -90)
            else:
                anim, idx = "hurt", 1
        elif self.state == "hit":
            anim, n = "hurt", a["hurt"][1]
            idx = min(n - 1, int(n * (1 - self.stun / max(1, self.stun_total))))
        elif self.state == "block":
            if "block" in a:
                anim, n = "block", a["block"][1]
                idx = min(n - 1, int(n * (1 - self.stun / max(1, self.stun_total))))
            else:                                      # no block art: tint the idle pose
                anim, idx, tint = "idle", 0, (150, 180, 255)
        elif self.state == "attack":
            anim = self.cur["anim"]
            idx = min(a[anim][1] - 1, self.t // self.cur["ticks"])
        elif not self.grounded:
            if "jump_start" in a:
                anim = "jump_start" if self.vy < -5 else "jump_mid" if self.vy < 4 else "jump_fall"
                idx = (self.anim // a[anim][2]) % a[anim][1]
            else:
                anim, idx = c.air_frame
        elif self.crouch:
            anim, idx, sy = "idle", 0, 0.78                # no crouch art: squash the idle pose
        else:
            anim = "walk" if abs(self.vx) > 0.1 else "idle"
            idx = (self.anim // a[anim][2]) % a[anim][1]
        c.blit(g, anim, idx, self.x, self.y, f, sy, tint, angle)

    def draw_placeholder(self, g):
        """Simple drawn fighter, used only if the sprite files are missing."""
        f = self.facing
        x, y = self.x, self.y
        pants = tuple(int(v * 0.55) for v in self.body)
        flash = self.state in ("hit", "ko") and (self.anim // 3) % 2 == 0
        gi = (255, 255, 255) if flash else self.body
        if self.state == "ko" and self.grounded:
            def seg(a, b, color, th):
                x0, x1 = sorted((x + f * a, x + f * b))
                g.rect(color, x0, y - th, x1 - x0, th, 5)
            seg(-40, 8, gi, 22)
            seg(8, 46, pants, 18)
            g.circle(SKIN, x - f * 52, y - 14, 13)
            return
        crouch = self.crouch and self.grounded
        h = 72 if crouch else 108
        hip_y, sh_y = y - h * 0.42, y - h * 0.78
        m = self.cur
        ext = 0.0
        if self.state == "attack" and m:
            su, ac = m["startup"], m["active"]
            ext = (0.3 + 0.7 * self.t / su) if self.t < su else 1.0 if self.t < su + ac else \
                max(0.0, 1 - (self.t - su - ac) / max(1, m["recover"]))
        foot_b, foot_f = (x - f * 16, y), (x + f * 16, y)
        g.line(pants, (x, hip_y), foot_b, 13)
        g.rect(gi, x - 17, y - h + 26, 34, hip_y - (y - h + 26), 6)
        g.line(pants, (x, hip_y), foot_f, 13)
        g.circle(SKIN, x, y - h + 13, 13)
        g.rect(self.accent, x - 13, y - h + 9, 26, 5)
        fist = (x + f * (18 + (m["reach"] * 0.7 if m else 0) * ext), sh_y + (0 if m else 12))
        g.line(SKIN, (x, sh_y), fist, 10)
        g.circle(self.accent, fist[0], fist[1], 7)


# ----------------------------------------------------------------------------
# Game
# ----------------------------------------------------------------------------
class Game:
    def __init__(self):
        self.ctl = Controls()
        self.show_touch = ANDROID
        self.debug = False
        self.chars = {k: Char(k, d) for k, d in CHAR_DEFS.items()}
        for ch in self.chars.values():
            ch.load()
        self.ai = AI()
        self.p1 = Fighter(230, 1, self.chars["samurai"])
        self.p2 = Fighter(570, -1, self.chars["knight"])
        self.cards = [Rect(90, 105, 260, 275), Rect(450, 105, 260, 275)]
        self.sel = 0
        self.mode, self.t = "title", 0
        self.round, self.timer = 1, ROUND_SECONDS * FPS
        self.shake = self.hitstop = 0
        self.fx = []
        self.msg = ""

    # -- flow ----------------------------------------------------------------
    def to_title(self):
        self.p1.set_char(self.chars["samurai"])
        self.p2.set_char(self.chars["knight"])
        self.p1.reset()
        self.p2.reset()
        self.mode, self.t = "title", 0

    def start_match(self):
        mine, theirs = CHAR_ORDER[self.sel], CHAR_ORDER[1 - self.sel]
        self.p1.set_char(self.chars[mine])
        self.p2.set_char(self.chars[theirs])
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
        m = att.cur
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

    def step(self, tap, tap_pos=None):
        self.t += 1
        if self.mode in ("title", "select"):
            self.p1.anim += 1
            self.p2.anim += 1
        if self.mode == "title":
            if tap:
                self.mode, self.t = "select", 0
            return
        if self.mode == "select":
            if "left" in self.ctl.pressed:
                self.sel = 0
            if "right" in self.ctl.pressed:
                self.sel = 1
            if tap_pos is not None:
                for i, r in enumerate(self.cards):
                    if r.collidepoint(tap_pos):
                        self.sel = i
                        self.start_match()
                        return
            elif tap:
                self.start_match()
            return
        if self.mode == "match_end":
            if self.t > 60 and tap:
                self.to_title()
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

    def render_select(self, g):
        g.text("CHOOSE YOUR FIGHTER", 56, (W // 2, 55))
        for i, key in enumerate(CHAR_ORDER):
            r, ch = self.cards[i], self.chars[key]
            chosen = i == self.sel
            g.rect((10, 8, 25, 170), r.x, r.y, r.w, r.h, 12)
            g.outline((255, 220, 60) if chosen else (255, 255, 255, 110), r.x, r.y, r.w, r.h,
                      5 if chosen else 2, 12)
            cx = r.x + r.w / 2
            g.ellipse(SHADOW, cx - 50, r.bottom - 62, 100, 18)
            if ch.strips:
                ch.blit(g, "idle", ch.idle_frame(self.t), cx, r.bottom - 53, 1, scale=3.4)
            g.text(ch.name, 38, (cx, r.y + 32), (255, 220, 60) if chosen else (255, 255, 255))
        g.text("TAP A FIGHTER  /  ARROWS + ENTER", 26, (W // 2, 415), (230, 230, 230))

    def render(self, g):
        if self.mode == "select":
            self.render_select(g)
            return
        self.p2.draw(g)
        self.p1.draw(g)
        if self.mode == "title":
            g.text("FURY FIST", 120, (W // 2, 120), (255, 220, 60))
            g.text("OLD-SCHOOL 2D FIGHTER", 34, (W // 2, 190))
            if (self.t // 30) % 2 == 0:
                g.text("TAP / PRESS ENTER TO START", 40, (W // 2, 262))
            g.text("Arrows/WASD move   Z light   X heavy   hold BACK to block",
                   22, (W // 2, 425), (230, 230, 230))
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
        init_sound(os.path.join(App.get_running_app().user_data_dir, "sfx"))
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
        self.tap_pos = None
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
        pos = self.logical(touch)
        self.ctl.fingers[touch.uid] = pos
        self.tap, self.tap_pos = True, pos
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
            self.tap, self.tap_pos = True, None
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
            tap, pos = self.tap, self.tap_pos
            self.tap, self.tap_pos = False, None
            self.game.step(tap, pos)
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
