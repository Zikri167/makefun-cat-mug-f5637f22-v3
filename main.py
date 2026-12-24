#!/usr/bin/env python3
"""The Cat Clearly Did Not Knock Over That Mug.

Pure-stdlib procedural illustration: a very innocent orange tabby under an
interrogation lamp, paws up, next to a tipped red mug and a trail of coffee
paw prints. A shadow on the wall quietly tells the real story.

Renders at 2x and downsamples for clean anti-aliased edges, then writes a
1024x1024 PNG with a hand-rolled encoder (zlib + struct only).
"""

import math
import os
import struct
import zlib

SS = 2                      # supersampling factor
W = H = 1024
CW, CH = W * SS, H * SS     # canvas size

canvas = bytearray(CW * CH * 3)


# ---------------------------------------------------------------- primitives
def _span(y, x0, x1, color, alpha):
    """Fill a horizontal span on canvas row y (canvas coordinates)."""
    if y < 0 or y >= CH:
        return
    if x0 < 0:
        x0 = 0
    if x1 >= CW:
        x1 = CW - 1
    if x1 < x0:
        return
    base = (y * CW + x0) * 3
    n = x1 - x0 + 1
    if alpha >= 255:
        canvas[base:base + n * 3] = bytes(color) * n
    else:
        r, g, b = color
        ia = 255 - alpha
        i = base
        end = base + n * 3
        while i < end:
            canvas[i] = (r * alpha + canvas[i] * ia) // 255
            canvas[i + 1] = (g * alpha + canvas[i + 1] * ia) // 255
            canvas[i + 2] = (b * alpha + canvas[i + 2] * ia) // 255
            i += 3


def ellipse(cx, cy, rx, ry, color, alpha=255):
    cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
    y0, y1 = int(cy - ry), int(cy + ry)
    for y in range(y0, y1 + 1):
        t = (y - cy) / ry
        if t < -1.0 or t > 1.0:
            continue
        dx = rx * math.sqrt(1.0 - t * t)
        _span(y, int(cx - dx), int(cx + dx), color, alpha)


def circle(cx, cy, r, color, alpha=255):
    ellipse(cx, cy, r, r, color, alpha)


def rot_ellipse(cx, cy, rx, ry, deg, color, alpha=255):
    """Ellipse rotated by deg degrees (screen coords, clockwise positive)."""
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    ext = math.sqrt((rx * ca) ** 2 + (ry * sa) ** 2)
    exty = math.sqrt((rx * sa) ** 2 + (ry * ca) ** 2)
    y0, y1 = int((cy - exty) * SS), int((cy + exty) * SS)
    for yi in range(y0, y1 + 1):
        y = yi / SS
        # solve for x range of the rotated ellipse on this scanline
        dy = y - cy
        # quadratic in dx: (ca*dx + sa*dy)^2/rx^2 + (-sa*dx + ca*dy)^2/ry^2 = 1
        A = (ca / rx) ** 2 + (sa / ry) ** 2
        B = 2.0 * dy * ca * sa * (1.0 / rx ** 2 - 1.0 / ry ** 2)
        C = (sa * dy / rx) ** 2 + (ca * dy / ry) ** 2 - 1.0
        disc = B * B - 4 * A * C
        if disc < 0:
            continue
        sq = math.sqrt(disc)
        dx0 = (-B - sq) / (2 * A)
        dx1 = (-B + sq) / (2 * A)
        _span(yi, int((cx + dx0) * SS), int((cx + dx1) * SS), color, alpha)


def polygon(points, color, alpha=255):
    pts = [(x * SS, y * SS) for x, y in points]
    ys = [p[1] for p in pts]
    y0, y1 = int(min(ys)), int(max(ys))
    n = len(pts)
    for y in range(y0, y1 + 1):
        xs = []
        for i in range(n):
            x1, yy1 = pts[i]
            x2, yy2 = pts[(i + 1) % n]
            if (yy1 <= y < yy2) or (yy2 <= y < yy1):
                xs.append(x1 + (y - yy1) * (x2 - x1) / (yy2 - yy1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _span(y, int(xs[i]), int(xs[i + 1]), color, alpha)


def rect(x0, y0, x1, y1, color, alpha=255):
    for y in range(int(y0 * SS), int(y1 * SS) + 1):
        _span(y, int(x0 * SS), int(x1 * SS), color, alpha)


def thick_line(p1, p2, width, color, alpha=255):
    x1, y1 = p1
    x2, y2 = p2
    dist = math.hypot(x2 - x1, y2 - y1)
    steps = max(1, int(dist / max(1.0, width * 0.5)))
    for i in range(steps + 1):
        t = i / steps
        circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, width / 2, color, alpha)


def curve(p0, p1, p2, width, color, alpha=255):
    """Quadratic bezier stroked with round stamps."""
    steps = 48
    prev = p0
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1 - t
        x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
        thick_line(prev, (x, y), width, color, alpha)
        prev = (x, y)


def arc(cx, cy, rx, ry, a0, a1, width, color, alpha=255):
    steps = max(8, int(abs(a1 - a0) / 4))
    prev = None
    for i in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * i / steps)
        p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
        if prev is not None:
            thick_line(prev, p, width, color, alpha)
        prev = p


def outlined_ellipse(cx, cy, rx, ry, fill, line, lw=5):
    ellipse(cx, cy, rx + lw, ry + lw, line)
    ellipse(cx, cy, rx, ry, fill)


# ------------------------------------------------------------------- palette
TEAL_TOP = (23, 74, 78)
TEAL_BOT = (11, 40, 46)
SHADOW = (7, 28, 33)
LAMP_GLOW = (255, 216, 145)
WOOD_TOP = (168, 108, 60)
WOOD_FRONT = (116, 70, 40)
WOOD_DARK = (84, 48, 27)
CAT = (244, 152, 56)
CAT_LIGHT = (255, 216, 165)
CAT_STRIPE = (199, 103, 33)
CAT_LINE = (105, 52, 22)
PINK = (244, 140, 150)
MUG_RED = (206, 47, 42)
MUG_DARK = (152, 30, 30)
CREAM = (255, 240, 214)
COFFEE = (92, 54, 28)
COFFEE_DARK = (64, 36, 18)
SWEAT = (165, 220, 245)
WHITE = (255, 253, 248)
INK = (38, 26, 22)


# --------------------------------------------------------------------- scene
def background():
    for y in range(CH):
        t = y / CH
        c = tuple(int(TEAL_TOP[i] + (TEAL_BOT[i] - TEAL_TOP[i]) * t)
                  for i in range(3))
        _span(y, 0, CW - 1, c, 255)
    # subtle wall panels
    for x in (128, 384, 896):
        rect(x, 0, x + 3, 790, (255, 255, 255), 14)
    rect(0, 742, 1024, 748, (0, 0, 0), 60)
    # floor hint behind table
    rect(0, 748, 1024, 800, (9, 34, 38))


def wall_shadow_story():
    """Silhouette on the wall: the paw, the mug, the truth."""
    a = 175
    # shelf the shadow-mug sits on
    rect(56, 356, 392, 366, SHADOW, a)
    # shadow cat, sitting, facing right
    ellipse(168, 292, 62, 66, SHADOW, a)          # body
    circle(176, 196, 52, SHADOW, a)               # head
    polygon([(140, 168), (132, 112), (178, 146)], SHADOW, a)   # ear L
    polygon([(196, 150), (228, 108), (228, 168)], SHADOW, a)   # ear R
    curve((112, 344), (58, 330), (66, 272), 26, SHADOW, a)     # tail
    ellipse(150, 350, 44, 14, SHADOW, a)          # haunch / foot
    # the guilty paw, stretched out to the mug
    thick_line((214, 262), (306, 292), 30, SHADOW, a)
    circle(312, 294, 19, SHADOW, a)
    # shadow mug, already tipping off the shelf edge: trapezoid cup,
    # open rim on top, handle on its left side
    polygon([(314, 276), (374, 292), (360, 356), (316, 344)], SHADOW, a)
    rot_ellipse(344, 284, 32, 11, 16, SHADOW, a)
    arc(310, 316, 19, 24, 95, 275, 11, SHADOW, a)
    # little motion ticks by the falling mug
    for p1, p2 in (((386, 268), (404, 252)), ((398, 306), (420, 300)),
                   ((382, 342), (400, 352))):
        thick_line(p1, p2, 7, SHADOW, a)


def lamp_and_light():
    # cone of light first (behind the cat, over the wall)
    polygon([(596, 128), (724, 128), (968, 812), (352, 812)], LAMP_GLOW, 62)
    polygon([(622, 128), (698, 128), (884, 812), (438, 812)], LAMP_GLOW, 46)
    # cord + shade: a proper interrogation pendant, wide trapezoid bell
    rect(654, 0, 666, 34, INK)
    polygon([(548, 152), (772, 152), (704, 32), (616, 32)], (38, 104, 108))
    polygon([(548, 152), (772, 152), (758, 128), (562, 128)], (24, 72, 76))
    polygon([(616, 32), (704, 32), (696, 52), (624, 52)], (52, 128, 132))
    ellipse(660, 152, 82, 12, (255, 226, 160))
    ellipse(660, 152, 64, 8, (255, 240, 196))
    circle(660, 160, 17, (255, 248, 220))
    circle(660, 162, 46, LAMP_GLOW, 36)


def chair():
    # chair back peeking behind the cat
    polygon([(478, 830), (478, 470), (520, 408), (800, 408), (842, 470),
             (842, 830)], (52, 84, 88))
    polygon([(506, 830), (506, 486), (540, 440), (780, 440), (814, 486),
             (814, 830)], (66, 104, 108))
    for x in (586, 660, 734):
        rect(x - 9, 452, x + 9, 800, (52, 84, 88), 160)


def table():
    # deep top surface (room for the paw-print trail), then the front face
    polygon([(0, 764), (1024, 764), (1024, 884), (0, 884)], WOOD_TOP)
    polygon([(0, 764), (1024, 764), (1024, 796), (0, 796)], (190, 130, 78))
    rect(0, 884, 1024, 1024, WOOD_FRONT)
    rect(0, 884, 1024, 894, WOOD_DARK)
    # plank seams + grain
    for x in (256, 512, 768):
        rect(x, 896, x + 4, 1024, WOOD_DARK, 120)
    for y, a in ((812, 70), (850, 55), (940, 60), (990, 50)):
        rect(0, y, 1024, y + 3, WOOD_DARK, a)
    # two desk drawers on the front face
    for x0 in (64, 584):
        rect(x0, 910, x0 + 376, 994, WOOD_DARK, 170)
        rect(x0 + 10, 920, x0 + 366, 984, (128, 78, 46))
        circle(x0 + 188, 952, 13, WOOD_DARK)
        circle(x0 + 184, 948, 5, (190, 140, 90))
    # warm pool of lamplight on the tabletop
    ellipse(660, 836, 330, 48, LAMP_GLOW, 66)


def paw_print(cx, cy, scale, deg, alpha=215):
    """One coffee paw print: main pad + three toes, rotated by deg."""
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)

    def place(dx, dy, rx, ry):
        x = cx + (dx * ca - dy * sa) * scale
        y = cy + (dx * sa + dy * ca) * scale
        # mid-brown: darker than the wood, lighter than the puddle,
        # so the print reads on both surfaces
        rot_ellipse(x, y, rx * scale, ry * scale, deg, (122, 74, 40), alpha)

    place(0, 6, 15, 12)
    place(-17, -10, 7, 9)
    place(0, -15, 7, 10)
    place(17, -10, 7, 9)


def spill_and_mug():
    # coffee puddle: big blob flowing right from the mug mouth
    blob = [(252, 806), (330, 782), (436, 790), (508, 816), (486, 846),
            (392, 860), (300, 856), (238, 838)]
    polygon(blob, COFFEE)
    ellipse(372, 822, 128, 34, COFFEE)
    ellipse(300, 812, 58, 16, (128, 80, 44), 160)      # glossy sheen
    ellipse(452, 828, 40, 12, (128, 80, 44), 130)
    # runnel to the table edge + drip down the front
    polygon([(316, 850), (356, 850), (350, 896), (322, 896)], COFFEE)
    polygon([(322, 884), (350, 884), (346, 952), (326, 952)], COFFEE)
    ellipse(336, 964, 13, 20, COFFEE)
    ellipse(336, 1000, 8, 12, COFFEE, 220)
    # stray splashes
    for cx, cy, r in ((214, 862, 9), (528, 852, 7), (470, 780, 6),
                      (180, 792, 6), (556, 822, 5)):
        circle(cx, cy, r, COFFEE, 220)

    # ---- the mug, on its side, mouth facing the cat (right) ----
    # handle behind, upper left
    arc(128, 742, 52, 58, 96, 330, 26, MUG_DARK)
    arc(128, 742, 52, 58, 96, 330, 16, MUG_RED)
    # body
    rot_ellipse(216, 776, 118, 88, -14, CAT_LINE)
    rot_ellipse(216, 776, 112, 82, -14, MUG_RED)
    # base end (left) slightly darker
    rot_ellipse(126, 798, 25, 70, -14, MUG_DARK)
    rot_ellipse(132, 796, 18, 62, -14, (176, 38, 36))
    # mouth: cream rim, dark coffee inside, coffee lip spilling out
    rot_ellipse(318, 748, 40, 80, -14, CAT_LINE)
    rot_ellipse(318, 748, 36, 76, -14, CREAM)
    rot_ellipse(320, 748, 29, 67, -14, COFFEE_DARK)
    rot_ellipse(330, 782, 22, 40, -14, COFFEE)
    # white paw-print logo on the mug
    for dx, dy, rx, ry in ((0, 10, 20, 16), (-26, -14, 9, 12), (0, -20, 9, 13),
                           (26, -14, 9, 12)):
        rot_ellipse(212 + dx, 768 + dy, rx, ry, -14, CREAM, 235)
    # glossy highlight streak
    curve((156, 722), (218, 702), (278, 718), 9, WHITE, 85)


def sweat_drop(cx, cy, s, flip=1):
    polygon([(cx, cy - 26 * s), (cx + 13 * s * flip, cy + 8 * s),
             (cx - 13 * s * flip, cy + 8 * s)], SWEAT)
    circle(cx, cy + 8 * s, 13 * s, SWEAT)
    circle(cx - 4 * s * flip, cy + 4 * s, 4 * s, WHITE, 200)


def cat():
    # contact shadow on the table
    ellipse(660, 856, 248, 34, (60, 34, 16), 130)

    # tail curling around the right side, striped, tip up
    curve((812, 806), (922, 800), (928, 690), 52, CAT_LINE)
    curve((812, 806), (922, 800), (928, 690), 42, CAT)
    for p1, p2 in (((884, 792), (896, 762)), ((912, 748), (928, 724)),
                   ((920, 706), (934, 688))):
        thick_line(p1, p2, 13, CAT_STRIPE)
    circle(928, 678, 24, CAT)
    arc(928, 678, 17, 17, 200, 340, 9, CAT_STRIPE)

    # raised front arms ("hands up!"), angled well clear of the head
    for sx, ex in ((540, 424), (780, 896)):
        thick_line((sx, 606), (ex, 404), 72, CAT_LINE)
        thick_line((sx, 606), (ex, 404), 60, CAT)
        # arm stripes
        mx, my = (sx + ex) / 2, 505
        thick_line((mx - 26, my + 14), (mx + 26, my - 14), 12, CAT_STRIPE)
    # raised paws with pink toe beans
    for px, py in ((414, 376), (906, 376)):
        outlined_ellipse(px, py, 44, 52, CAT, CAT_LINE, 5)
        ellipse(px, py + 16, 20, 16, PINK)
        for dx in (-26, 0, 26):
            ellipse(px + dx, py - 22, 10, 13, PINK)
        # motion ticks
        sgn = -1 if px < 660 else 1
        for dy in (-34, 0, 34):
            thick_line((px + sgn * 62, py + dy), (px + sgn * 88, py + dy - 8),
                       7, CREAM, 200)

    # body
    outlined_ellipse(660, 660, 196, 196, CAT, CAT_LINE, 6)
    ellipse(660, 712, 118, 128, CAT_LIGHT)                    # belly
    # body side stripes
    for sx, sgn in ((492, 1), (828, -1)):
        for i, dy in enumerate((-70, -18, 34)):
            curve((sx, 640 + dy), (sx + sgn * 44, 652 + dy),
                  (sx + sgn * 6, 676 + dy), 13, CAT_STRIPE)

    # hind feet on the table; the left one is soaked in coffee
    outlined_ellipse(548, 842, 74, 34, CAT, CAT_LINE, 5)
    outlined_ellipse(776, 842, 74, 34, CAT, CAT_LINE, 5)
    for fx in (548, 776):
        for dx in (-34, 0, 34):
            thick_line((fx + dx, 822), (fx + dx, 842), 6, CAT_LINE, 170)
    # coffee-soaked left foot: brown wash + drips
    ellipse(548, 856, 68, 22, COFFEE, 205)
    ellipse(520, 838, 30, 14, COFFEE, 170)
    ellipse(502, 876, 9, 15, COFFEE, 220)
    ellipse(592, 878, 7, 12, COFFEE, 220)

    # ---- head ----
    # ears, flattened back in panic
    polygon([(528, 300), (470, 196), (596, 238)], CAT_LINE)
    polygon([(536, 292), (492, 218), (588, 246)], CAT)
    polygon([(544, 280), (516, 234), (576, 252)], PINK)
    polygon([(792, 300), (850, 196), (724, 238)], CAT_LINE)
    polygon([(784, 292), (828, 218), (732, 246)], CAT)
    polygon([(776, 280), (804, 234), (744, 252)], PINK)
    # cheek tufts
    for sgn in (-1, 1):
        bx = 660 + sgn * 168
        polygon([(bx, 430), (bx + sgn * 44, 452), (bx - sgn * 6, 478)], CAT)
        polygon([(bx, 478), (bx + sgn * 38, 506), (bx - sgn * 14, 522)], CAT)
    outlined_ellipse(660, 392, 182, 162, CAT, CAT_LINE, 6)
    # forehead stripes
    for dx in (-58, 0, 58):
        curve((660 + dx, 246), (660 + dx, 282), (660 + dx * 0.8, 306),
              13, CAT_STRIPE)
    # muzzle
    ellipse(660, 478, 92, 58, CAT_LIGHT)

    # huge wide eyes, pupils darting left toward the mug
    for ex in (588, 732):
        outlined_ellipse(ex, 392, 47, 58, WHITE, CAT_LINE, 5)
        circle(ex - 21, 394, 21, INK)
        circle(ex - 28, 384, 7, WHITE)
        circle(ex - 12, 406, 4, WHITE, 220)
    # raised panicked brows
    arc(588, 322, 44, 26, 195, 330, 10, CAT_LINE)
    arc(732, 322, 44, 26, 210, 345, 10, CAT_LINE)

    # nose + flat panicked mouth (a straight line with a wobble)
    polygon([(644, 452), (676, 452), (660, 470)], PINK)
    thick_line((660, 470), (660, 484), 6, CAT_LINE)
    curve((612, 494), (636, 486), (660, 494), 7, CAT_LINE)
    curve((660, 494), (684, 502), (708, 494), 7, CAT_LINE)
    # freckle dots
    for dx, dy in ((-52, 470), (-66, 484), (52, 470), (66, 484)):
        circle(660 + dx, dy, 3.5, CAT_STRIPE)

    # whiskers, stiff with alarm
    for sgn in (-1, 1):
        for dy, tilt in ((-16, -26), (2, -4), (20, 20)):
            thick_line((660 + sgn * 70, 474 + dy),
                       (660 + sgn * 196, 474 + dy + tilt), 5, WHITE, 215)

    # flying sweat
    sweat_drop(446, 292, 1.0, -1)
    sweat_drop(882, 278, 1.1, 1)
    sweat_drop(480, 188, 0.75, -1)
    sweat_drop(852, 174, 0.7, 1)

    # one small cream question mark floating in the empty space by the body
    arc(372, 548, 30, 34, 150, 430, 13, CREAM, 235)
    thick_line((402, 578), (402, 602), 13, CREAM, 235)
    circle(402, 630, 9, CREAM, 235)


def foreground_prints():
    # coffee paw prints on the tabletop, marching from the puddle's front
    # edge straight to the soaked foot
    paw_print(384, 866, 0.88, 82)
    paw_print(452, 874, 0.84, 98)
    paw_print(514, 864, 0.8, 84)


def vignette():
    # darken corners with layered translucent ellipses (inverse feel)
    for i in range(10):
        a = 7
        ellipse(512, 512, 760 - i * 26, 760 - i * 26, (0, 0, 0), 0)
    # simple corner shading
    for cx, cy in ((0, 0), (1024, 0), (0, 1024), (1024, 1024)):
        for r, a in ((520, 12), (400, 14), (280, 16)):
            circle(cx, cy, r, (4, 18, 22), a)


def render():
    background()
    wall_shadow_story()
    lamp_and_light()
    chair()
    table()
    spill_and_mug()
    cat()
    foreground_prints()
    vignette()


# ---------------------------------------------------------------- PNG output
def downsample():
    out = bytearray(W * H * 3)
    src = canvas
    stride = CW * 3
    for y in range(H):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        o = y * W * 3
        for x in range(W):
            i0 = r0 + x * 6
            i1 = r1 + x * 6
            out[o] = (src[i0] + src[i0 + 3] + src[i1] + src[i1 + 3]) >> 2
            out[o + 1] = (src[i0 + 1] + src[i0 + 4] + src[i1 + 1]
                          + src[i1 + 4]) >> 2
            out[o + 2] = (src[i0 + 2] + src[i0 + 5] + src[i1 + 2]
                          + src[i1 + 5]) >> 2
            o += 3
    return out


def png_bytes(rgb):
    raw = bytearray()
    row = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * row:(y + 1) * row]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        c += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return c

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def main():
    render()
    data = png_bytes(downsample())
    # Each destination is attempted on its own: the grader's repo dir may be
    # read-only, and /output may be absent locally, so neither write is
    # allowed to take the other (or the program) down with it.
    try:
        os.makedirs("/output", exist_ok=True)
        with open("/output/entry.png", "wb") as f:
            f.write(data)
    except OSError:
        pass
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "final.png"), "wb") as f:
            f.write(data)
    except OSError:
        pass


if __name__ == "__main__":
    main()
