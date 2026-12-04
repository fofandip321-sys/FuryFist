"""FURY FIST - an old-school 2D fighting game (pygame).

Runs on desktop (python main.py) and on Android (built with Buildozer).

Desktop controls: Arrows / WASD move, Z or J = punch, X or K = kick,
hold BACK to block, hold DOWN to crouch, F1 = show hitboxes.
Touch controls: on-screen buttons (shown automatically on Android).
"""
import math
import os
import random
import sys
from array import array

import pygame

ANDROID = "ANDROID_ARGUMENT" in os.environ or hasattr(sys, "getandroidapilevel")

W, H = 800, 450          # logical resolution; scaled to fit any screen
FPS = 60
GROUND = 385             # y of the floor (fighters' feet)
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

# ----------------------------------------------------------------------------
# Sound (synthesised, so there are no asset files to ship)
# ----------------------------------------------------------------------------
SND = {}


def make_sound(freq, ms, noise=0.0, vol=0.5, sweep=0.0):
    rate = 22050
    n = int(rate * ms / 1000)
    buf = array("h")
    phase = 0.0
    for i in range(n):
        env = (1 - i / n) ** 2
        phase += 2 * math.pi * (freq + sweep * i / n) / rate
        s = math.sin(phase) * (1 - noise) + random.uniform(-1, 1) * noise
        buf.append(int(s * env * vol * 32767))
    return pygame.mixer.Sound(buffer=buf.tobytes())


def init_sound():
    try:
        SND["whoosh"] = make_sound(500, 90, noise=0.9, vol=0.25, sweep=-300)
        SND["hit"] = make_sound(150, 130, noise=0.6, vol=0.6, sweep=-80)
        SND["block"] = make_sound(320, 70, noise=0.2, vol=0.4)
        SND["ko"] = make_sound(120, 500, noise=0.3, vol=0.6, sweep=-90)
        SND["fight"] = make_sound(660, 160, vol=0.4)
    except Exception as exc:  # no audio device etc. - the game still works
        print("sound disabled:", exc)


def play(name):
    snd = SND.get(name)
    if snd:
        snd.play()


# ----------------------------------------------------------------------------
# Input
# ----------------------------------------------------------------------------
class Pad:
    """A set of held buttons plus the ones newly pressed this frame."""

    def __init__(self):
        self.held = set()
        self.pressed = set()


def to_logical(px, py):
    """Window pixel -> logical (800x450) coordinates, accounting for letterboxing."""
    ww, wh = pygame.display.get_surface().get_size()
    sc = min(ww / W, wh / H)
    ox, oy = (ww - W * sc) / 2, (wh - H * sc) / 2
    return ((px - ox) / sc, (py - oy) / sc)


class Controls(Pad):
    """Keyboard + on-screen touch buttons merged into one Pad."""

    KEYS = {
        "left": (pygame.K_LEFT, pygame.K_a),
        "right": (pygame.K_RIGHT, pygame.K_d),
        "up": (pygame.K_UP, pygame.K_w),
        "down": (pygame.K_DOWN, pygame.K_s),
        "punch": (pygame.K_z, pygame.K_j),
        "kick": (pygame.K_x, pygame.K_k),
    }

    def __init__(self):
        super().__init__()
        self.fingers = {}        # finger id -> logical position
        cx, cy, s, g = 125, 332, 68, 8
        self.buttons = {
            "up": pygame.Rect(cx - s // 2, cy - s // 2 - s - g, s, s),
            "down": pygame.Rect(cx - s // 2, cy - s // 2 + s + g, s, s),
            "left": pygame.Rect(cx - s // 2 - s - g, cy - s // 2, s, s),
            "right": pygame.Rect(cx - s // 2 + s + g, cy - s // 2, s, s),
            "punch": pygame.Rect(W - 205, 345, 90, 90),
            "kick": pygame.Rect(W - 100, 300, 90, 90),
        }
        self.skins = {}

    def update(self):
        keys = pygame.key.get_pressed()
        held = {n for n, ks in self.KEYS.items() if any(keys[k] for k in ks)}
        for pos in self.fingers.values():
            for name, rect in self.buttons.items():
                if rect.inflate(10, 10).collidepoint(pos):
                    held.add(name)
        self.pressed = held - self.held
        self.held = held

    def build_skins(self, font):
        for name, r in self.buttons.items():
            pair = []
            for pressed in (False, True):
                sf = pygame.Surface(r.size, pygame.SRCALPHA)
                box = sf.get_rect()
                pygame.draw.rect(sf, (255, 255, 255, 120 if pressed else 50), box, border_radius=14)
                pygame.draw.rect(sf, (255, 255, 255, 170), box, 3, border_radius=14)
                cx, cy, w, h = r.w // 2, r.h // 2, r.w, r.h
                if name in ("punch", "kick"):
                    img = font.render("P" if name == "punch" else "K", True, (255, 255, 255))
                    sf.blit(img, img.get_rect(center=(cx, cy)))
                else:
                    pts = {
                        "up": [(cx, 14), (cx - 18, h - 18), (cx + 18, h - 18)],
                        "down": [(cx, h - 14), (cx - 18, 18), (cx + 18, 18)],
                        "left": [(14, cy), (w - 18, cy - 18), (w - 18, cy + 18)],
                        "right": [(w - 14, cy), (18, cy - 18), (18, cy + 18)],
                    }[name]
                    pygame.draw.polygon(sf, (255, 255, 255, 210), pts)
                pair.append(sf)
            self.skins[name] = pair

    def draw(self, surf):
        for name, rect in self.buttons.items():
            surf.blit(self.skins[name][name in self.held], rect)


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
def limb(surf, color, a, b, w):
    a = (int(a[0]), int(a[1]))
    b = (int(b[0]), int(b[1]))
    pygame.draw.line(surf, color, a, b, w)
    pygame.draw.circle(surf, color, a, w // 2)
    pygame.draw.circle(surf, color, b, w // 2)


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
            return pygame.Rect(int(self.x - 45), int(self.y - 22), 90, 22)
        h = 70 if (self.crouch and self.grounded) else (110 if self.grounded else 100)
        return pygame.Rect(int(self.x - 20), int(self.y - h), 40, h)

    def attack_rect(self):
        m = MOVES[self.move]
        a = self.x + self.facing * 15
        b = self.x + self.facing * (20 + m["reach"])
        left, right = min(a, b), max(a, b)
        return pygame.Rect(int(left), int(self.y + m["y0"]), int(right - left), m["y1"] - m["y0"])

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
    def draw(self, s):
        f = self.facing
        x, y = self.x, self.y
        sw = max(16, 60 - int((GROUND - y) / 3))
        pygame.draw.ellipse(s, SHADOW, (int(x - sw / 2), GROUND - 5, sw, 10))
        pants = tuple(int(v * 0.55) for v in self.body)
        flash = self.state in ("hit", "ko") and (self.anim // 3) % 2 == 0
        gi = (255, 255, 255) if flash else self.body

        if self.state == "ko" and self.grounded:      # lying on the floor
            def seg(a, b, color, th):
                x0, x1 = sorted((x + f * a, x + f * b))
                pygame.draw.rect(s, color, (int(x0), int(y - th), int(x1 - x0), th), border_radius=5)
            seg(-40, 8, gi, 22)
            seg(8, 46, pants, 18)
            head = (int(x - f * 52), int(y - 14))
            pygame.draw.circle(s, SKIN, head, 13)
            pygame.draw.rect(s, self.accent, (head[0] - 3, head[1] - 13, 6, 26))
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
        head = (int(x + lean), int(y - h + 13))

        if not self.grounded:
            back_foot, front_foot = (x - f * 12, y - 16), (x + f * 14, y - 8)
        elif crouch:
            back_foot, front_foot = (x - f * 22, y), (x + f * 22, y)
        else:
            back_foot, front_foot = (x - f * 16 - walk, y), (x + f * 16 + walk, y)
        if self.state == "attack" and self.move == "kick":
            front_foot = (x + f * (20 + m["reach"] * 0.9 * ext), hip_y + 2)

        # back arm + back leg
        limb(s, SKIN, shoulder, (x + f * 8 + lean, sh_y + 16), 9)
        limb(s, pants, hip, back_foot, 13)
        # torso
        top = int(y - h + 26)
        torso = pygame.Rect(0, 0, 34, max(10, int(hip_y - top)))
        torso.midtop = (int(x + lean * 0.7), top)
        pygame.draw.rect(s, gi, torso, border_radius=6)
        pygame.draw.rect(s, OUTLINE, torso, 2, border_radius=6)
        pygame.draw.rect(s, self.accent, (torso.x, torso.bottom - 8, torso.w, 6))
        # front leg + feet
        limb(s, pants, hip, front_foot, 13)
        for ft in (back_foot, front_foot):
            pygame.draw.ellipse(s, OUTLINE, (int(ft[0] - 9), int(ft[1] - 5), 18, 9))
        # head
        pygame.draw.circle(s, SKIN, head, 13)
        pygame.draw.ellipse(s, (25, 20, 20), (head[0] - 13, head[1] - 16, 26, 13))
        pygame.draw.rect(s, self.accent, (head[0] - 13, head[1] - 4, 26, 5))
        tail_end = (head[0] - f * 26, head[1] - 2 + math.sin(self.anim * 0.3) * 4)
        pygame.draw.line(s, self.accent, (head[0] - f * 12, head[1] - 2), tail_end, 4)
        pygame.draw.circle(s, OUTLINE, (int(head[0] + f * 6), head[1] + 1), 2)
        # front arm
        if self.state == "attack" and self.move == "punch":
            fist = (x + f * (18 + m["reach"] * ext), sh_y)
        elif self.state == "block":
            fist = (x + f * 16 + lean, y - h + 24)
        else:
            fist = (x + f * 20 + lean, sh_y + 12)
        limb(s, SKIN, shoulder, fist, 10)
        pygame.draw.circle(s, self.accent, (int(fist[0]), int(fist[1])), 7)


# ----------------------------------------------------------------------------
# Background
# ----------------------------------------------------------------------------
def make_background():
    s = pygame.Surface((W, H))
    top, bot = (45, 20, 95), (255, 150, 90)
    for y in range(GROUND):
        t = y / GROUND
        pygame.draw.line(s, tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)), (0, y), (W, y))
    pygame.draw.circle(s, (255, 225, 130), (W // 2, 270), 80)
    rnd = random.Random(7)
    x = 0
    while x < W:                                   # skyline
        bw, bh = rnd.randint(40, 90), rnd.randint(60, 190)
        pygame.draw.rect(s, (32, 20, 52), (x, GROUND - bh, bw, bh))
        for wy in range(GROUND - bh + 10, GROUND - 10, 18):
            for wx in range(x + 8, x + bw - 8, 14):
                if rnd.random() < 0.35:
                    pygame.draw.rect(s, (255, 210, 110), (wx, wy, 6, 8))
        x += bw
    pygame.draw.rect(s, (62, 46, 74), (0, GROUND, W, H - GROUND))      # floor
    pygame.draw.rect(s, (95, 70, 100), (0, GROUND, W, 4))
    for i in range(1, 6):
        yy = GROUND + i * i * 2 + 4
        pygame.draw.line(s, (80, 60, 90), (0, yy), (W, yy))
    for xx in range(-400, W + 400, 80):
        pygame.draw.line(s, (80, 60, 90), (xx, GROUND + 4), (W // 2 + (xx - W // 2) * 3, H))
    return s


# ----------------------------------------------------------------------------
# Game
# ----------------------------------------------------------------------------
class Game:
    def __init__(self):
        pygame.mixer.pre_init(22050, -16, 1, 512)
        pygame.init()
        pygame.display.set_caption("FURY FIST")
        if ANDROID:
            self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        else:
            self.screen = pygame.display.set_mode((960, 540), pygame.RESIZABLE)
        init_sound()
        self.canvas = pygame.Surface((W, H))
        self.clock = pygame.time.Clock()
        self.bg = make_background()
        self._fonts = {}
        self.ctl = Controls()
        self.ctl.build_skins(self.font(40))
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

    # -- helpers -------------------------------------------------------------
    def font(self, size):
        if size not in self._fonts:
            self._fonts[size] = pygame.font.Font(None, size)
        return self._fonts[size]

    def text(self, c, s, size, pos, color=(255, 255, 255), anchor="center"):
        font = self.font(size)
        img, out = font.render(s, True, color), font.render(s, True, (0, 0, 0))
        r = img.get_rect()
        setattr(r, anchor, pos)
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            c.blit(out, r.move(dx, dy))
        c.blit(img, r)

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
        if a.hp > b.hp:
            winner = a
        elif b.hp > a.hp:
            winner = b
        else:
            winner = None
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
                overlap = min(ra.right, rb.right) - max(ra.left, rb.left)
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
    def draw_hud(self, c):
        bw, bh, top = 330, 20, 20
        for f, left in ((self.p1, True), (self.p2, False)):
            bx = 28 if left else W - 28 - bw
            pygame.draw.rect(c, (15, 15, 25), (bx - 4, top - 4, bw + 8, bh + 8), border_radius=3)
            pygame.draw.rect(c, (90, 20, 20), (bx, top, bw, bh))
            lag, cur = int(bw * f.shown_hp / MAX_HP), int(bw * f.hp / MAX_HP)
            pygame.draw.rect(c, (235, 120, 30), (bx if left else bx + bw - lag, top, lag, bh))
            pygame.draw.rect(c, (250, 225, 50), (bx if left else bx + bw - cur, top, cur, bh))
            pygame.draw.rect(c, (255, 255, 255), (bx - 4, top - 4, bw + 8, bh + 8), 2, border_radius=3)
            self.text(c, f.name, 24, (bx, top + bh + 18) if left else (bx + bw, top + bh + 18),
                      anchor="midleft" if left else "midright")
            for i in range(WINS_NEEDED):
                px = bx + 8 + i * 18 if left else bx + bw - 8 - i * 18
                pygame.draw.circle(c, (255, 220, 0), (px, top + bh + 42), 6, 0 if i < f.wins else 2)
        pygame.draw.rect(c, (15, 15, 25), (W // 2 - 36, 14, 72, 46), border_radius=4)
        secs = max(0, math.ceil(self.timer / FPS))
        self.text(c, str(secs), 46, (W // 2, 38), (255, 80, 60) if secs <= 10 else (255, 235, 90))

    def draw_fx(self, c):
        for x, y, t, blocked in self.fx:
            r = 6 + t * 3
            col = (130, 200, 255) if blocked else (255, 240, 120)
            for k in range(8):
                ang = k * math.pi / 4
                p1 = (x + math.cos(ang) * r * 0.45, y + math.sin(ang) * r * 0.45)
                p2 = (x + math.cos(ang) * r, y + math.sin(ang) * r)
                pygame.draw.line(c, col, p1, p2, 3)

    def draw_debug(self, c):
        for f in (self.p1, self.p2):
            pygame.draw.rect(c, (0, 255, 0), f.hurtbox(), 1)
            if f.state == "attack":
                pygame.draw.rect(c, (255, 0, 0), f.attack_rect(), 1)

    def render(self):
        c = self.canvas
        c.blit(self.bg, (0, 0))
        self.p2.draw(c)
        self.p1.draw(c)
        if self.mode == "title":
            self.text(c, "FURY FIST", 120, (W // 2, 130), (255, 220, 60))
            self.text(c, "OLD-SCHOOL 2D FIGHTER", 34, (W // 2, 200), (255, 255, 255))
            if (self.t // 30) % 2 == 0:
                self.text(c, "TAP / PRESS ENTER TO START", 40, (W // 2, 290), (255, 255, 255))
            self.text(c, "Arrows/WASD move   Z punch   X kick   hold BACK to block",
                      24, (W // 2, 340), (230, 230, 230))
        else:
            self.draw_fx(c)
            if self.debug:
                self.draw_debug(c)
            self.draw_hud(c)
            if self.mode == "intro":
                if self.t < 60:
                    self.text(c, "ROUND %d" % self.round, 80, (W // 2, 180))
                elif self.t < 100:
                    self.text(c, "FIGHT!", 100, (W // 2, 180), (255, 220, 60))
            elif self.mode == "ko_wait":
                self.text(c, self.msg, 110, (W // 2, 180), (255, 80, 60))
            elif self.mode == "match_end":
                self.text(c, self.msg, 110, (W // 2, 170), (255, 220, 60))
                if (self.t // 30) % 2 == 0:
                    self.text(c, "TAP / PRESS ENTER", 36, (W // 2, 250))
            if self.show_touch and self.mode in ("fight", "intro"):
                self.ctl.draw(c)

        win = pygame.display.get_surface()
        ww, wh = win.get_size()
        sc = min(ww / W, wh / H)
        size = (max(1, int(W * sc)), max(1, int(H * sc)))
        sx = random.randint(-self.shake, self.shake) if self.shake else 0
        sy = random.randint(-self.shake, self.shake) if self.shake else 0
        win.fill((0, 0, 0))
        win.blit(pygame.transform.scale(c, size), ((ww - size[0]) // 2 + sx, (wh - size[1]) // 2 + sy))
        pygame.display.flip()

    # -- main loop -------------------------------------------------------------
    def quit(self):
        pygame.quit()
        sys.exit()

    def wait_foreground(self):
        """Android: sleep while the app is in the background."""
        while True:
            e = pygame.event.wait()
            if e.type == pygame.QUIT:
                self.quit()
            if e.type == getattr(pygame, "APP_DIDENTERFOREGROUND", -2):
                return

    def events(self):
        tap = False
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                self.quit()
            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE and not ANDROID:
                    self.quit()
                elif e.key in (pygame.K_RETURN, pygame.K_SPACE):
                    tap = True
                elif e.key == pygame.K_F1:
                    self.debug = not self.debug
            elif e.type == getattr(pygame, "APP_WILLENTERBACKGROUND", -1):
                self.wait_foreground()
            elif e.type in (pygame.FINGERDOWN, pygame.FINGERMOTION):
                ww, wh = pygame.display.get_surface().get_size()
                self.show_touch = True
                self.ctl.fingers[e.finger_id] = to_logical(e.x * ww, e.y * wh)
                tap = tap or e.type == pygame.FINGERDOWN
            elif e.type == pygame.FINGERUP:
                self.ctl.fingers.pop(e.finger_id, None)
            elif not ANDROID and e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                self.ctl.fingers["mouse"] = to_logical(*e.pos)
                tap = True
            elif not ANDROID and e.type == pygame.MOUSEMOTION and e.buttons[0]:
                self.ctl.fingers["mouse"] = to_logical(*e.pos)
            elif not ANDROID and e.type == pygame.MOUSEBUTTONUP and e.button == 1:
                self.ctl.fingers.pop("mouse", None)
        return tap

    def run(self):
        while True:
            tap = self.events()
            self.ctl.update()
            self.step(tap)
            self.render()
            self.clock.tick(FPS)


if __name__ == "__main__":
    Game().run()
