#!/usr/bin/env python3
"""The Cat Clearly Did Not Knock Over That Mug.

A deterministic, stdlib-only flat illustration rendered pixel by pixel.
Every shape is drawn with a signed-distance field so edges get clean
one-pixel anti-aliasing without any imaging library.  The program writes
one square 1024x1024 PNG to /output/entry.png (falling back to
./output/entry.png when /output is not writable, e.g. on a laptop).
"""

import math
import os
import struct
import sys
import zlib

W = H = 1024


def hx(code):
    """'#rrggbb' -> (r, g, b) tuple of ints."""
    return (int(code[1:3], 16), int(code[3:5], 16), int(code[5:7], 16))


# ---------------------------------------------------------------- palette
CREAM = hx("#fff3df")
WALL_TOP = hx("#f9e7c8")
WALL_BOT = hx("#f3cf9f")
SAGE = hx("#9db89a")
SAGE_DK = hx("#7fa07c")
WOOD = hx("#c07c4a")
WOOD_DK = hx("#9a5c31")
WOOD_LT = hx("#d99a63")
CAT = hx("#ec8f3c")
CAT_DK = hx("#cf6f24")
CAT_STRIPE = hx("#b85a1b")
CAT_CREAM = hx("#ffe8c9")
PINK = hx("#f2a0a0")
PINK_DK = hx("#dd7d84")
INK = hx("#3a2a20")
TEAL = hx("#1e7d80")
TEAL_DK = hx("#145c60")
TEAL_LT = hx("#3aa0a2")
COFFEE = hx("#4a2a16")
COFFEE_LT = hx("#6f4423")
COFFEE_HI = hx("#96633a")
GOLD = hx("#f4c542")
GOLD_DK = hx("#d99e22")
WHITE = hx("#ffffff")
LEAF = hx("#5d9261")
LEAF_DK = hx("#41704a")


class Canvas:
    """RGB framebuffer with SDF-anti-aliased shape primitives."""

    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    # -- low level ------------------------------------------------------
    def blend(self, x, y, color, alpha):
        if alpha <= 0.0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        if alpha > 1.0:
            alpha = 1.0
        i = (y * self.w + x) * 3
        keep = 1.0 - alpha
        self.px[i] = int(color[0] * alpha + self.px[i] * keep)
        self.px[i + 1] = int(color[1] * alpha + self.px[i + 1] * keep)
        self.px[i + 2] = int(color[2] * alpha + self.px[i + 2] * keep)

    def _fill_bbox(self, x0, y0, x1, y1, sdf, color, alpha=1.0):
        """Fill every pixel whose signed distance sdf(x, y) <= 0."""
        x0 = max(0, int(math.floor(x0)))
        y0 = max(0, int(math.floor(y0)))
        x1 = min(self.w - 1, int(math.ceil(x1)))
        y1 = min(self.h - 1, int(math.ceil(y1)))
        px, w = self.px, self.w
        r, g, b = color
        for y in range(y0, y1 + 1):
            base = y * w * 3
            for x in range(x0, x1 + 1):
                cov = 0.5 - sdf(x + 0.5, y + 0.5)
                if cov <= 0.0:
                    continue
                a = alpha if cov >= 1.0 else alpha * cov
                i = base + x * 3
                keep = 1.0 - a
                px[i] = int(r * a + px[i] * keep)
                px[i + 1] = int(g * a + px[i + 1] * keep)
                px[i + 2] = int(b * a + px[i + 2] * keep)

    # -- shapes ---------------------------------------------------------
    def gradient(self, y0, y1, top, bot):
        """Vertical gradient band spanning the full width."""
        for y in range(max(0, y0), min(self.h, y1)):
            t = (y - y0) / max(1, (y1 - y0 - 1))
            row = bytes((
                int(top[0] + (bot[0] - top[0]) * t),
                int(top[1] + (bot[1] - top[1]) * t),
                int(top[2] + (bot[2] - top[2]) * t),
            )) * self.w
            start = y * self.w * 3
            self.px[start:start + self.w * 3] = row

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0, rot=0.0):
        cosr, sinr = math.cos(rot), math.sin(rot)
        reach = max(rx, ry) + 2
        m = min(rx, ry)

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            if rot:
                dx, dy = dx * cosr + dy * sinr, -dx * sinr + dy * cosr
            q = math.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
            return (q - 1.0) * m

        self._fill_bbox(cx - reach, cy - reach, cx + reach, cy + reach,
                        sdf, color, alpha)

    def circle(self, cx, cy, r, color, alpha=1.0):
        self.ellipse(cx, cy, r, r, color, alpha)

    def ring(self, cx, cy, rx, ry, width, color, alpha=1.0, rot=0.0,
             a0=None, a1=None):
        """Ellipse outline; optionally only the arc from a0 to a1 radians."""
        cosr, sinr = math.cos(rot), math.sin(rot)
        reach = max(rx, ry) + width + 2
        m = min(rx, ry)

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            if rot:
                dx, dy = dx * cosr + dy * sinr, -dx * sinr + dy * cosr
            if a0 is not None:
                ang = math.atan2(dy / ry, dx / rx)
                # normalise into [a0, a0 + 2pi) and test against span
                rel = (ang - a0) % (2 * math.pi)
                if rel > (a1 - a0):
                    # distance to the nearer arc end, roughly
                    ex = rx * math.cos(a0 if rel > math.pi else a1)
                    ey = ry * math.sin(a0 if rel > math.pi else a1)
                    return math.hypot(dx - ex, dy - ey) - width / 2
            # true distance approx: implicit f over |grad f|, so the
            # band keeps an even width even on a very flat ellipse
            f = (dx / rx) ** 2 + (dy / ry) ** 2 - 1.0
            grad = 2.0 * math.hypot(dx / (rx * rx), dy / (ry * ry)) or 1.0
            return abs(f / grad) - width / 2

        self._fill_bbox(cx - reach, cy - reach, cx + reach, cy + reach,
                        sdf, color, alpha)

    def capsule(self, x1, y1, x2, y2, width, color, alpha=1.0):
        """Thick line segment with round caps."""
        vx, vy = x2 - x1, y2 - y1
        length2 = vx * vx + vy * vy or 1.0
        r = width / 2

        def sdf(x, y):
            t = ((x - x1) * vx + (y - y1) * vy) / length2
            t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
            return math.hypot(x - (x1 + t * vx), y - (y1 + t * vy)) - r

        pad = r + 2
        self._fill_bbox(min(x1, x2) - pad, min(y1, y2) - pad,
                        max(x1, x2) + pad, max(y1, y2) + pad,
                        sdf, color, alpha)

    def polygon(self, points, color, alpha=1.0):
        edges = []
        n = len(points)
        for i in range(n):
            x1, y1 = points[i]
            x2, y2 = points[(i + 1) % n]
            edges.append((x1, y1, x2 - x1, y2 - y1))

        def sdf(x, y):
            inside = False
            best = 1e18
            for x1, y1, vx, vy in edges:
                if (y1 > y) != (y1 + vy > y):
                    if x < x1 + (y - y1) * vx / vy:
                        inside = not inside
                t = ((x - x1) * vx + (y - y1) * vy) / (vx * vx + vy * vy or 1)
                t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                d = (x - (x1 + t * vx)) ** 2 + (y - (y1 + t * vy)) ** 2
                if d < best:
                    best = d
            dist = math.sqrt(best)
            return -dist if inside else dist

        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        self._fill_bbox(min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2,
                        sdf, color, alpha)

    def rounded_rect(self, x0, y0, x1, y1, radius, color, alpha=1.0):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hx_ = (x1 - x0) / 2 - radius
        hy_ = (y1 - y0) / 2 - radius

        def sdf(x, y):
            dx = abs(x - cx) - hx_
            dy = abs(y - cy) - hy_
            ax, ay = max(dx, 0.0), max(dy, 0.0)
            return math.hypot(ax, ay) + min(max(dx, dy), 0.0) - radius

        self._fill_bbox(x0 - 2, y0 - 2, x1 + 2, y1 + 2, sdf, color, alpha)

    def bezier(self, p0, p1, p2, p3, width, color, alpha=1.0, steps=48):
        """Cubic bezier stroke, stamped as overlapping round dots."""
        prev = None
        for i in range(steps + 1):
            t = i / steps
            mt = 1 - t
            x = (mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0]
                 + 3 * mt * t * t * p2[0] + t ** 3 * p3[0])
            y = (mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1]
                 + 3 * mt * t * t * p2[1] + t ** 3 * p3[1])
            if prev is not None:
                self.capsule(prev[0], prev[1], x, y, width, color, alpha)
            prev = (x, y)

    def speckle(self, seed, count, x0, y0, x1, y1, color, alpha):
        """Deterministic grain: tiny dots from a tiny LCG."""
        state = seed
        for _ in range(count):
            state = (state * 1103515245 + 12345) & 0x7FFFFFFF
            x = x0 + state % max(1, (x1 - x0))
            state = (state * 1103515245 + 12345) & 0x7FFFFFFF
            y = y0 + state % max(1, (y1 - y0))
            self.blend(x, y, color, alpha)
            self.blend(x + 1, y, color, alpha * 0.6)

    def vignette(self, strength=0.16):
        cx = cy = self.w / 2
        maxd = math.hypot(cx, cy)
        px = self.px
        for y in range(self.h):
            base = y * self.w * 3
            dy = y - cy
            for x in range(self.w):
                d = math.hypot(x - cx, dy) / maxd
                if d < 0.55:
                    continue
                f = 1.0 - strength * ((d - 0.55) / 0.45) ** 2
                i = base + x * 3
                px[i] = int(px[i] * f)
                px[i + 1] = int(px[i + 1] * f)
                px[i + 2] = int(px[i + 2] * f)

    # -- output ---------------------------------------------------------
    def save_png(self, path):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)  # filter: none
            raw.extend(self.px[y * stride:(y + 1) * stride])

        def chunk(tag, data):
            body = tag + data
            return (struct.pack(">I", len(data)) + body
                    + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h,
                                            8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + chunk(b"IEND", b""))
        with open(path, "wb") as fh:
            fh.write(png)
        return len(png)


# ------------------------------------------------------------------- scene
def draw_background(c):
    c.gradient(0, 730, WALL_TOP, WALL_BOT)
    # soft morning sun glow, top left
    c.circle(150, 130, 210, hx("#ffe9b8"), 0.55)
    c.circle(150, 130, 130, hx("#fff3cf"), 0.7)
    # window light slanting across the wall
    c.polygon([(60, 0), (430, 0), (760, 730), (300, 730)],
              hx("#ffedbe"), 0.28)
    # sage tile backsplash
    c.gradient(545, 730, SAGE, SAGE_DK)
    for x in range(0, W + 1, 128):
        c.capsule(x, 548, x, 728, 5, hx("#cfe0c8"), 0.65)
    c.capsule(0, 637, W, 637, 5, hx("#cfe0c8"), 0.65)
    c.capsule(0, 545, W, 545, 8, hx("#e8f0dc"), 0.9)
    # hanging plant, top left
    c.capsule(120, 0, 120, 92, 6, WOOD_DK)
    c.polygon([(72, 92), (168, 92), (150, 158), (90, 158)], hx("#c96f4a"))
    c.rounded_rect(64, 82, 176, 104, 10, hx("#a9552f"))
    for dx, dy, rot in ((-52, 30, -0.7), (-28, 62, -0.35), (0, 76, 0.0),
                        (30, 62, 0.35), (54, 28, 0.7), (-40, -6, -1.0),
                        (42, -8, 1.0)):
        c.ellipse(120 + dx, 96 + dy, 17, 42, LEAF, 0.95, rot=rot)
        c.ellipse(120 + dx, 96 + dy, 9, 30, LEAF_DK, 0.55, rot=rot)
    # crooked picture frame with a fish, top right -- knocked askew, somehow
    c.polygon([(742, 66), (958, 96), (934, 292), (718, 262)], WOOD_DK)
    c.polygon([(762, 88), (936, 112), (918, 270), (740, 244)], CREAM)
    c.ellipse(838, 182, 62, 30, TEAL_LT, 1.0, rot=0.14)
    c.polygon([(892, 166), (928, 140), (922, 196)], TEAL)
    c.circle(806, 174, 7, INK)
    c.capsule(770, 226, 900, 240, 6, SAGE, 0.8)
    # shelf with jars, mid right
    c.rounded_rect(690, 408, 992, 428, 8, WOOD_DK)
    for jx, jw, jh, col in ((716, 58, 92, hx("#e8b04b")),
                            (792, 48, 70, hx("#c96f4a")),
                            (858, 64, 104, TEAL_LT),
                            (938, 44, 62, hx("#e5d3ae"))):
        c.rounded_rect(jx, 408 - jh, jx + jw, 410, 12, col)
        c.rounded_rect(jx + 4, 408 - jh - 14, jx + jw - 4, 408 - jh + 4,
                       7, WOOD_DK)
        c.rounded_rect(jx + 8, 408 - jh + 16, jx + 18, 396, 5, WHITE, 0.35)
    # table top
    c.gradient(722, 952, WOOD_LT, WOOD)
    c.gradient(952, H, WOOD_DK, hx("#7e4a26"))
    c.capsule(0, 722, W, 722, 7, hx("#eec493"), 0.95)
    for y, a in ((782, 0.35), (848, 0.3), (916, 0.3)):
        c.capsule(0, y, W, y + 14, 5, WOOD_DK, a)
    for x in (140, 430, 720):
        c.capsule(x, 726, x - 90, 950, 5, WOOD_DK, 0.22)
    c.speckle(12345, 900, 0, 730, W, 1000, WOOD_DK, 0.16)
    c.speckle(6789, 500, 0, 0, W, 540, hx("#e0aa6e"), 0.14)


def draw_puddle(c):
    """The evidence: a glossy coffee spill with paw prints in it."""
    c.ellipse(760, 872, 255, 74, COFFEE, 0.96)
    c.ellipse(618, 838, 130, 46, COFFEE, 0.96)
    c.ellipse(902, 826, 118, 44, COFFEE, 0.96)
    c.ellipse(760, 866, 225, 60, COFFEE_LT, 0.85)
    c.ellipse(700, 850, 120, 34, COFFEE_LT, 0.7)
    # glossy highlights
    c.ring(742, 862, 180, 46, 10, COFFEE_HI, 0.75,
           a0=math.pi * 1.08, a1=math.pi * 1.62)
    c.ring(880, 820, 74, 26, 8, COFFEE_HI, 0.7,
           a0=math.pi * 1.05, a1=math.pi * 1.7)
    c.capsule(596, 826, 668, 818, 9, COFFEE_HI, 0.65)
    # splash droplets flung clear of the puddle
    for x, y, r in ((512, 884, 11), (548, 916, 8), (980, 900, 12),
                    (952, 946, 8), (660, 946, 9), (872, 770, 8),
                    (936, 782, 6), (596, 788, 7)):
        c.circle(x, y, r, COFFEE, 0.92)
        c.circle(x - r * 0.3, y - r * 0.3, r * 0.32, COFFEE_HI, 0.9)
    # paw prints IN the spill, lighter where the pad pressed through
    for x, y, s, rot in ((676, 884, 1.0, -0.5), (770, 908, 0.92, -0.35),
                         (858, 862, 0.85, -0.6)):
        draw_pawprint(c, x, y, s, rot, COFFEE_HI, 0.95)
    # ...and one last print escaping the puddle toward the cat
    draw_pawprint(c, 578, 902, 0.9, -0.5, COFFEE, 0.9)


def draw_pawprint(c, x, y, s, rot, color, alpha):
    cosr, sinr = math.cos(rot), math.sin(rot)

    def place(dx, dy):
        return x + (dx * cosr - dy * sinr) * s, y + (dx * sinr + dy * cosr) * s

    px, py = place(0, 10)
    c.ellipse(px, py, 17 * s, 13 * s, color, alpha, rot=rot)
    for dx, dy in ((-20, -8), (-7, -15), (7, -15), (20, -8)):
        tx, ty = place(dx, dy)
        c.ellipse(tx, ty, 7 * s, 9 * s, color, alpha, rot=rot)


def draw_mug(c):
    """A teal mug on its side, mouth to the right, still steaming."""
    # shadow
    c.ellipse(772, 800, 168, 30, hx("#6e3f1e"), 0.45)
    # handle, sticking up off the top side, half sunk behind the barrel
    c.ring(758, 606, 46, 44, 24, TEAL_DK, 1.0, rot=0.18)
    c.ring(758, 606, 46, 44, 14, TEAL, 1.0, rot=0.18)
    # body: tapered barrel lying on its side
    c.polygon([(676, 612), (852, 588), (852, 792), (676, 772)], TEAL)
    c.ellipse(676, 692, 34, 82, TEAL_DK)          # base cap
    c.ellipse(682, 692, 22, 64, TEAL)             # base inner shading
    # cream band + paw motif, rolled with the mug
    c.polygon([(718, 606), (788, 599), (788, 788), (718, 780)], CREAM)
    draw_pawprint(c, 753, 694, 1.25, -math.pi / 2, TEAL_DK, 0.92)
    # sheen along the top of the barrel
    c.capsule(692, 630, 838, 608, 20, TEAL_LT, 0.75)
    c.capsule(692, 754, 838, 776, 16, TEAL_DK, 0.55)
    # open mouth: rim, dark coffee inside, one drip escaping
    c.ellipse(854, 690, 42, 104, CREAM)
    c.ellipse(856, 690, 33, 93, TEAL_DK)
    c.ellipse(858, 692, 26, 82, COFFEE)
    c.ellipse(852, 652, 12, 34, COFFEE_LT, 0.9)
    c.capsule(858, 756, 848, 824, 17, COFFEE, 0.97)
    c.circle(847, 832, 13, COFFEE, 0.97)
    # steam curls off the spill and mug mouth; alpha stays tiny because
    # the bezier stamps overlap and their blending accumulates
    for x0, sway in ((828, 30), (902, -24)):
        c.bezier((x0, 756), (x0 + sway, 692), (x0 - sway, 640),
                 (x0 + sway * 0.5, 566), 13, WHITE, 0.045)
        c.bezier((x0, 756), (x0 + sway, 692), (x0 - sway, 640),
                 (x0 + sway * 0.5, 566), 6, WHITE, 0.06)


def draw_cat(c):
    """An orange tabby performing innocence at maximum volume."""
    # ground shadow
    c.ellipse(404, 902, 292, 50, hx("#6e3f1e"), 0.42)
    # tail curling round the front, tip twitching innocently
    c.bezier((580, 806), (716, 846), (688, 928), (520, 930),
             62, CAT)
    c.bezier((580, 806), (716, 846), (688, 928), (520, 930),
             62, CAT_DK, 0.0)
    for x, y, rot in ((648, 862, 0.9), (622, 904, 0.35), (566, 924, 0.05)):
        c.capsule(x - 26 * math.cos(rot), y - 26 * math.sin(rot),
                   x + 26 * math.cos(rot), y + 26 * math.sin(rot),
                   15, CAT_STRIPE, 0.85)
    c.ellipse(508, 928, 34, 26, CAT_CREAM, 1.0, rot=0.1)
    # haunches and pear-shaped body
    c.ellipse(238, 806, 104, 118, CAT)
    c.ellipse(566, 806, 104, 118, CAT)
    c.ellipse(402, 696, 218, 238, CAT)
    c.ellipse(402, 742, 132, 172, CAT_CREAM)
    # body stripes down the flanks
    for sx, sy, ex, ey in ((216, 640, 272, 664), (208, 712, 268, 728),
                           (588, 640, 532, 664), (596, 712, 536, 728)):
        c.capsule(sx, sy, ex, ey, 17, CAT_STRIPE, 0.8)
    # hind paws peeking out at the base
    for px in (252, 552):
        c.ellipse(px, 902, 66, 34, CAT)
        c.ellipse(px, 906, 48, 24, CAT_CREAM)
        for tx in (-24, 0, 24):
            c.capsule(px + tx, 890, px + tx, 906, 6, CAT_STRIPE, 0.7)
    # tail tip curled round the front paws, stripes and all
    c.bezier((612, 856), (660, 920), (560, 952), (452, 940), 46, CAT)
    for x, y, rot in ((606, 906, 0.65), (548, 934, 0.15)):
        c.capsule(x - 20 * math.cos(rot), y - 20 * math.sin(rot),
                   x + 20 * math.cos(rot), y + 20 * math.sin(rot),
                   13, CAT_STRIPE, 0.85)
    c.ellipse(442, 938, 30, 22, CAT_CREAM, 1.0, rot=0.08)
    # left front leg planted neatly, paw primly together with nothing
    c.capsule(348, 700, 344, 872, 74, CAT)
    c.ellipse(344, 890, 52, 32, CAT_CREAM)
    for tx in (-22, 0, 22):
        c.capsule(344 + tx, 872, 344 + tx, 892, 6, CAT_STRIPE, 0.7)
    # right front paw RAISED in surrender: "wasn't me"
    c.capsule(520, 664, 622, 548, 72, CAT)
    c.capsule(560, 612, 600, 566, 16, CAT_STRIPE, 0.75)
    c.ellipse(640, 516, 58, 66, CAT, 1.0, rot=-0.35)
    c.ellipse(640, 520, 46, 54, CAT_CREAM, 1.0, rot=-0.35)
    for dx, dy in ((-27, -30), (-9, -40), (11, -40), (29, -28)):
        c.ellipse(640 + dx, 516 + dy, 11, 15, PINK_DK, 0.95, rot=-0.35)
    c.ellipse(640, 532, 22, 17, PINK_DK, 0.95, rot=-0.35)
    # little motion arcs by the raised paw
    c.ring(640, 516, 92, 92, 8, INK, 0.4, a0=-1.15, a1=-0.25)
    c.ring(640, 516, 116, 116, 7, INK, 0.28, a0=-1.05, a1=-0.35)
    # collar and bell
    c.ring(402, 540, 148, 92, 30, TEAL, 1.0, a0=0.15, a1=math.pi - 0.15)
    c.circle(402, 624, 26, GOLD)
    c.circle(402, 624, 26, GOLD_DK, 0.0)
    c.capsule(384, 632, 420, 632, 7, GOLD_DK)
    c.circle(402, 644, 6, GOLD_DK)
    c.circle(392, 612, 8, hx("#ffe9a8"))

    # ---- head ----
    # ears first, behind the skull
    c.polygon([(238, 330), (262, 148), (392, 252)], CAT)
    c.polygon([(566, 330), (542, 148), (412, 252)], CAT)
    c.polygon([(268, 302), (282, 196), (356, 258)], PINK)
    c.polygon([(536, 302), (522, 196), (448, 258)], PINK)
    c.ellipse(402, 398, 222, 192, CAT)
    # forehead tabby stripes
    for sx, sy, ex, ey in ((402, 216, 402, 272), (336, 228, 348, 282),
                           (468, 228, 456, 282), (276, 262, 300, 306),
                           (528, 262, 504, 306)):
        c.capsule(sx, sy, ex, ey, 16, CAT_STRIPE, 0.85)
    # cheek stripes
    for sx, sy, ex, ey in ((196, 420, 256, 436), (202, 472, 258, 476),
                           (608, 420, 548, 436), (602, 472, 546, 476)):
        c.capsule(sx, sy, ex, ey, 14, CAT_STRIPE, 0.75)
    # cream muzzle
    c.ellipse(402, 486, 128, 84, CAT_CREAM)
    c.ellipse(340, 468, 66, 52, CAT_CREAM)
    c.ellipse(464, 468, 66, 52, CAT_CREAM)
    # blush: the only confession
    c.ellipse(258, 478, 42, 24, PINK, 0.55, rot=0.15)
    c.ellipse(546, 478, 42, 24, PINK, 0.55, rot=-0.15)
    # raised brows, high and hopeful
    c.ring(318, 330, 58, 40, 11, CAT_STRIPE, 0.9,
           a0=math.pi * 1.12, a1=math.pi * 1.88)
    c.ring(486, 330, 58, 40, 11, CAT_STRIPE, 0.9,
           a0=math.pi * 1.12, a1=math.pi * 1.88)
    # enormous eyes, pupils slid up and AWAY from the mug
    for ex in (318, 486):
        c.ellipse(ex, 398, 56, 68, WHITE)
        c.ring(ex, 398, 56, 68, 7, INK, 0.85)
        c.circle(ex - 22, 372, 25, hx("#5b3a1e"))
        c.circle(ex - 22, 372, 19, INK)
        c.circle(ex - 30, 362, 8, WHITE)
        c.circle(ex - 12, 384, 4, WHITE, 0.9)
        # upper lash line
        c.ring(ex, 398, 58, 70, 9, INK, 0.9,
               a0=math.pi * 1.08, a1=math.pi * 1.92)
    # nose and a tiny, flat, butter-wouldn't-melt mouth
    c.polygon([(380, 452), (424, 452), (402, 476)], PINK_DK)
    c.capsule(402, 476, 402, 492, 7, INK, 0.8)
    c.ring(382, 492, 21, 15, 7, INK, 0.85, a0=0.1, a1=math.pi - 0.2)
    c.ring(422, 492, 21, 15, 7, INK, 0.85, a0=0.2, a1=math.pi - 0.1)
    # whiskers, all perfectly still
    for sx, sy, ex, ey in ((300, 462, 168, 430), (298, 486, 162, 492),
                           (306, 508, 188, 548), (504, 462, 636, 430),
                           (506, 486, 600, 490), (498, 508, 586, 540)):
        c.capsule(sx, sy, ex, ey, 6, hx("#8a6a4a"), 0.75)
    # the halo, worn at a slightly guilty tilt: one clean golden ring
    c.ring(402, 116, 112, 30, 34, GOLD, 0.16, rot=-0.10)
    c.ring(402, 116, 112, 30, 15, GOLD, 1.0, rot=-0.10)
    c.ring(402, 116, 112, 30, 15, GOLD_DK, 0.55, rot=-0.10,
           a0=0.15, a1=math.pi - 0.15)
    for sx, sy in ((262, 82), (546, 64), (402, 42)):
        c.polygon([(sx, sy - 20), (sx + 6, sy - 6), (sx + 20, sy),
                   (sx + 6, sy + 6), (sx, sy + 20), (sx - 6, sy + 6),
                   (sx - 20, sy), (sx - 6, sy - 6)], GOLD, 0.9)


def main(argv):
    canvas = Canvas()
    draw_background(canvas)
    draw_puddle(canvas)
    draw_mug(canvas)
    draw_cat(canvas)
    canvas.vignette(0.15)

    if len(argv) > 1:
        target = argv[1]
    else:
        target = "/output/entry.png"
        try:
            os.makedirs("/output", exist_ok=True)
        except OSError:
            target = os.path.join("output", "entry.png")
            os.makedirs("output", exist_ok=True)
    size = canvas.save_png(target)
    print(f"wrote {target} ({W}x{H}, {size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
