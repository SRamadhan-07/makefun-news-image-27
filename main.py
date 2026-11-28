#!/usr/bin/env python3
"""The World in One Day - Friday 27 November 2026.

A standard-library-only Python program that composes one newspaper
front page summing up the world news of Friday 27 November 2026 and
writes it to /output/entry.png (or $MAKEFUN_OUTPUT_DIR/entry.png).

The page is built from four photographic panels shipped in assets/
(AI-generated artwork, prompted to carry no lettering at all) plus
type drawn by the hand-authored stroke font below, so every letter on
the page is set by this program and nothing can come out garbled.
The picture is rendered on a 2048x2048 canvas (2x supersampling),
averaged down to 1024x1024 and written as a 256-colour indexed PNG.
No network, no clock, no randomness: two runs write identical bytes.
"""

import os
import struct
import sys
import zlib

SS = 2                      # supersampling factor
PAGE_W = 1024               # final page size in pixels
PAGE_H = 1024
CAN_W = PAGE_W * SS         # canvas size while drawing
CAN_H = PAGE_H * SS

PAPER = (247, 243, 232)
INK = (22, 24, 29)
RED = (176, 32, 40)
GREY = (96, 99, 106)
WHITE = (252, 250, 244)

HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- PNG in

def read_png(path):
    """Decode a PNG file to (width, height, bytearray of RGB rows).

    Handles the colour types the asset pipeline produces (2 = RGB,
    6 = RGBA, 0 = grey), 8-bit, non-interlaced, all five filters.
    """
    with open(path, "rb") as fh:
        blob = fh.read()
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG: " + path)
    pos = 8
    idat = bytearray()
    width = height = None
    bit_depth = colour_type = None
    palette = None
    while pos < len(blob):
        (length,) = struct.unpack(">I", blob[pos:pos + 4])
        tag = blob[pos + 4:pos + 8]
        data = blob[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            (width, height, bit_depth, colour_type,
             _comp, _filt, interlace) = struct.unpack(">IIBBBBB", data)
            if bit_depth != 8 or interlace != 0:
                raise ValueError("unsupported PNG encoding in " + path)
        elif tag == b"PLTE":
            palette = data
        elif tag == b"IDAT":
            idat += data
        elif tag == b"IEND":
            break
        pos += 12 + length
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour_type]
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    rows = []
    prev = bytearray(stride)
    p = 0
    for _y in range(height):
        filt = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if filt == 1:                       # Sub
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif filt == 2:                     # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif filt == 3:                     # Average
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filt == 4:                     # Paeth
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        rows.append(line)
        prev = line
    rgb = bytearray(width * height * 3)
    if colour_type == 2:
        rgb[:] = b"".join(bytes(r) for r in rows)
    elif colour_type == 6:
        for y in range(height):
            src = rows[y]
            base = y * width * 3
            for x in range(width):
                rgb[base + 3 * x:base + 3 * x + 3] = src[4 * x:4 * x + 3]
    elif colour_type == 0:
        for y in range(height):
            src = rows[y]
            base = y * width * 3
            for x in range(width):
                g = src[x]
                rgb[base + 3 * x] = g
                rgb[base + 3 * x + 1] = g
                rgb[base + 3 * x + 2] = g
    elif colour_type == 3:
        for y in range(height):
            src = rows[y]
            base = y * width * 3
            for x in range(width):
                o = 3 * src[x]
                rgb[base + 3 * x:base + 3 * x + 3] = palette[o:o + 3]
    else:
        raise ValueError("unsupported colour type in " + path)
    return width, height, rgb


# ---------------------------------------------------------------- canvas

class Canvas:
    """Three channel planes at supersampled resolution."""

    def __init__(self, w, h, colour):
        self.w = w
        self.h = h
        n = w * h
        self.pl = [bytearray([colour[c]]) * n for c in range(3)]

    def fill_rect(self, x, y, w, h, colour):
        """Fill a rectangle given in final-page pixels."""
        x0, y0 = int(x * SS), int(y * SS)
        x1, y1 = int((x + w) * SS), int((y + h) * SS)
        x0 = max(0, x0)
        y0 = max(0, y0)
        x1 = min(self.w, x1)
        y1 = min(self.h, y1)
        if x1 <= x0 or y1 <= y0:
            return
        run = x1 - x0
        for c in range(3):
            strip = bytes([colour[c]]) * run
            plane = self.pl[c]
            for yy in range(y0, y1):
                o = yy * self.w + x0
                plane[o:o + run] = strip

    def paste(self, img, iw, ih, x, y):
        """Paste an image that is already exactly its display size on
        the supersampled canvas; x, y are final-page pixels of the
        box's top-left corner and the box is iw/SS by ih/SS of them."""
        x0, y0 = int(x * SS), int(y * SS)
        for c in range(3):
            plane = self.pl[c]
            for row in range(ih):
                src_o = row * iw * 3 + c
                dst_o = (y0 + row) * self.w + x0
                plane[dst_o:dst_o + iw] = img[src_o:src_o + iw * 3:3]

    def stamp(self, cx, cy, r, colour):
        """Filled disc in canvas pixels, for stroking the type."""
        x0 = int(cx - r)
        x1 = int(cx + r + 0.999)
        y0 = int(cy - r)
        y1 = int(cy + r + 0.999)
        r2 = r * r
        for yy in range(max(0, y0), min(self.h, y1 + 1)):
            dy = yy + 0.5 - cy
            rem = r2 - dy * dy
            if rem < 0:
                continue
            half = rem ** 0.5
            xa = max(0, int(cx - half))
            xb = min(self.w - 1, int(cx + half))
            if xb < xa:
                continue
            run = xb - xa + 1
            o = yy * self.w + xa
            for c in range(3):
                self.pl[c][o:o + run] = bytes([colour[c]]) * run

    def stroke(self, x0, y0, x1, y1, colour, thick):
        """A thick round-capped segment, in canvas pixels."""
        dx = x1 - x0
        dy = y1 - y0
        length = (dx * dx + dy * dy) ** 0.5
        steps = max(1, int(length / max(1.0, thick * 0.4)))
        for i in range(steps + 1):
            t = i / steps
            self.stamp(x0 + dx * t, y0 + dy * t, thick / 2.0, colour)


# ------------------------------------------------------------------ font
# A hand-authored single-stroke font. Each glyph is (advance, strokes)
# in a space where cap height is 7 units (y = 0 at the cap line,
# y = 7 on the baseline, descenders reach y = 9). Strokes are
# polylines of (x, y) points, drawn with round caps.

GLYPHS = {
    "A": (6.0, [[(0, 7), (3, 0), (6, 7)], [(1.3, 4.5), (4.7, 4.5)]]),
    "B": (5.6, [[(0, 0), (0, 7)],
                [(0, 0), (3.4, 0), (4.6, 0.9), (4.6, 2.5), (3.4, 3.4), (0, 3.4)],
                [(3.4, 3.4), (4.7, 4.2), (4.7, 6.1), (3.6, 7), (0, 7)]]),
    "C": (6.0, [[(5.4, 1.3), (3.9, 0.2), (1.9, 0.4), (0.4, 2.1),
                 (0.4, 4.9), (1.9, 6.6), (3.9, 6.9), (5.4, 5.7)]]),
    "D": (5.6, [[(0, 0), (0, 7)],
                [(0, 0), (3.3, 0), (5.1, 3.5), (3.3, 7), (0, 7)]]),
    "E": (5.6, [[(5.1, 0), (0, 0), (0, 7), (5.3, 7)],
                [(0, 3.4), (4.2, 3.4)]]),
    "F": (5.4, [[(5.1, 0), (0, 0), (0, 7)], [(0, 3.4), (4.0, 3.4)]]),
    "G": (6.2, [[(5.6, 1.3), (4.0, 0.2), (1.9, 0.4), (0.4, 2.1),
                 (0.4, 4.9), (1.9, 6.6), (4.0, 6.9), (5.9, 5.9), (5.9, 4.2)],
                [(3.3, 4.2), (5.9, 4.2)]]),
    "H": (6.0, [[(0, 0), (0, 7)], [(6, 0), (6, 7)], [(0, 3.5), (6, 3.5)]]),
    "I": (2.0, [[(1, 0), (1, 7)]]),
    "J": (5.8, [[(5.4, 0), (5.4, 5.3), (4.2, 6.8), (1.9, 7), (0.4, 5.9)]]),
    "K": (6.0, [[(0, 0), (0, 7)], [(5.6, 0), (0.7, 3.7)],
                [(1.7, 2.8), (5.8, 7)]]),
    "L": (5.6, [[(0, 0), (0, 7), (5.3, 7)]]),
    "M": (6.2, [[(0, 7), (0, 0), (3.1, 4.4), (6.2, 0), (6.2, 7)]]),
    "N": (6.0, [[(0, 7), (0, 0), (6, 7), (6, 0)]]),
    "O": (6.0, [[(1.7, 0.3), (4.3, 0.3), (5.7, 1.9), (5.7, 5.1),
                 (4.3, 6.7), (1.7, 6.7), (0.3, 5.1), (0.3, 1.9), (1.7, 0.3)]]),
    "P": (5.6, [[(0, 7), (0, 0), (3.7, 0), (5.0, 1.1), (5.0, 2.7),
                 (3.7, 3.8), (0, 3.8)]]),
    "Q": (6.2, [[(1.7, 0.3), (4.3, 0.3), (5.7, 1.9), (5.7, 5.1),
                 (4.3, 6.7), (1.7, 6.7), (0.3, 5.1), (0.3, 1.9), (1.7, 0.3)],
                [(3.7, 5.1), (6.2, 7.5)]]),
    "R": (5.8, [[(0, 7), (0, 0), (3.7, 0), (5.0, 1.1), (5.0, 2.7),
                 (3.7, 3.8), (0, 3.8)], [(3.1, 3.8), (5.8, 7)]]),
    "S": (5.8, [[(5.2, 1.5), (3.7, 0.2), (1.7, 0.4), (0.6, 1.7),
                 (1.3, 3.1), (4.1, 4.1), (5.2, 5.1), (4.5, 6.5),
                 (2.4, 7), (0.6, 6.1)]]),
    "T": (6.0, [[(0, 0), (6, 0)], [(3, 0), (3, 7)]]),
    "U": (6.0, [[(0, 0), (0, 5.1), (1.2, 6.7), (4.8, 6.7), (6, 5.1), (6, 0)]]),
    "V": (6.0, [[(0, 0), (3, 7), (6, 0)]]),
    "W": (6.2, [[(0, 0), (1.5, 7), (3.1, 2.7), (4.7, 7), (6.2, 0)]]),
    "X": (6.0, [[(0, 0), (6, 7)], [(6, 0), (0, 7)]]),
    "Y": (6.0, [[(0, 0), (3, 3.4), (6, 0)], [(3, 3.4), (3, 7)]]),
    "Z": (6.0, [[(0, 0), (6, 0), (0, 7), (6, 7)]]),
    "0": (5.4, [[(1.5, 0.3), (3.9, 0.3), (5.2, 1.9), (5.2, 5.1),
                 (3.9, 6.7), (1.5, 6.7), (0.2, 5.1), (0.2, 1.9), (1.5, 0.3)]]),
    "1": (5.4, [[(1.3, 1.7), (3.1, 0.1), (3.1, 7)], [(1.1, 7), (5.1, 7)]]),
    "2": (5.8, [[(0.7, 1.9), (1.9, 0.3), (4.1, 0.3), (5.2, 1.7),
                 (4.5, 3.4), (0.4, 7), (5.4, 7)]]),
    "3": (5.6, [[(0.6, 1.1), (2.0, 0.2), (4.1, 0.5), (4.7, 2.1), (3.5, 3.3),
                 (2.0, 3.4)],
                [(3.5, 3.3), (4.9, 4.3), (4.7, 6.1), (3.1, 7), (0.8, 6.6)]]),
    "4": (5.8, [[(4.3, 7), (4.3, 0), (0.2, 5.0), (5.7, 5.0)]]),
    "5": (5.6, [[(5.2, 0), (0.6, 0), (0.4, 3.1), (3.3, 2.7), (5.0, 4.1),
                 (4.8, 6.0), (3.2, 7), (0.6, 6.4)]]),
    "6": (5.6, [[(4.9, 1.3), (3.1, 0.2), (1.3, 1.5), (0.4, 3.9), (1.0, 6.1),
                 (2.8, 7), (4.6, 6.4), (5.2, 5.0), (4.4, 3.6), (2.6, 3.2),
                 (0.5, 4.1)]]),
    "7": (5.8, [[(0.4, 0), (5.6, 0), (2.7, 7)]]),
    "8": (5.7, [[(2.9, 3.4), (1.3, 2.8), (0.9, 1.4), (1.9, 0.3), (3.8, 0.3),
                 (4.8, 1.4), (4.2, 2.8), (2.9, 3.4), (1.3, 4.2), (0.9, 5.8),
                 (1.9, 6.9), (3.9, 6.9), (4.9, 5.8), (4.2, 4.2), (2.9, 3.4)]]),
    "9": (5.6, [[(1.0, 5.7), (2.8, 6.9), (4.6, 5.6), (5.2, 3.2), (4.4, 0.8),
                 (2.6, 0.1), (0.9, 0.7), (0.5, 2.4), (1.4, 3.7), (3.2, 3.9),
                 (5.1, 3.1)]]),
    " ": (3.4, []),
    ".": (2.4, [[(1.2, 6.5), (1.2, 7)]]),
    ",": (2.4, [[(1.5, 6.1), (1.0, 7.7)]]),
    ";": (2.4, [[(1.2, 2.3), (1.2, 2.9)], [(1.5, 6.1), (1.0, 7.7)]]),
    ":": (2.4, [[(1.2, 2.3), (1.2, 2.9)], [(1.2, 6.5), (1.2, 7)]]),
    "'": (2.2, [[(1.3, 0), (0.9, 1.7)]]),
    '"': (4.0, [[(1.0, 0), (0.6, 1.7)], [(3.1, 0), (2.7, 1.7)]]),
    "-": (4.2, [[(0.6, 3.5), (3.6, 3.5)]]),
    "–": (5.2, [[(0.6, 3.5), (4.6, 3.5)]]),
    "—": (6.2, [[(0.4, 3.5), (5.8, 3.5)]]),
    "+": (5.2, [[(2.6, 1.6), (2.6, 5.4)], [(0.8, 3.5), (4.4, 3.5)]]),
    "%": (6.2, [[(5.6, 0), (0.6, 7)],
                [(1.7, 0.5), (2.9, 1.1), (2.6, 2.4), (1.4, 2.9),
                 (0.5, 2.3), (0.8, 0.9), (1.7, 0.5)],
                [(4.6, 4.3), (5.8, 4.9), (5.5, 6.2), (4.3, 6.7),
                 (3.4, 6.1), (3.7, 4.7), (4.6, 4.3)]]),
    "/": (5.8, [[(5.0, 0), (0.8, 7)]]),
    "(": (4.6, [[(4.4, 0.4), (2.3, 2.2), (2.3, 4.8), (4.4, 6.6)]]),
    ")": (4.6, [[(1.4, 0.4), (3.5, 2.2), (3.5, 4.8), (1.4, 6.6)]]),
    "!": (2.4, [[(1.2, 0), (1.2, 4.8)], [(1.2, 6.5), (1.2, 7)]]),
    "?": (5.6, [[(0.8, 1.5), (2.0, 0.2), (4.1, 0.3), (5.0, 1.7),
                 (4.2, 3.2), (2.8, 4.1), (2.8, 5.1)],
                [(2.8, 6.5), (2.8, 7)]]),
    "·": (2.8, [[(1.4, 3.4), (1.4, 3.9)]]),
}


def text_width(text, cap, tracking=0.55):
    """Width in final-page pixels of a string set at the given cap
    height, with the given per-letter tracking in font units."""
    scale = cap / 7.0
    units = 0.0
    for ch in text:
        adv = GLYPHS[ch][0] if ch in GLYPHS else GLYPHS[" "][0]
        units += adv + tracking
    return units * scale


def draw_text(cv, text, x, y_top, cap, colour, weight=0.135,
              tracking=0.55, align="left", max_width=None):
    """Draw one line of type. x, y_top, cap in final-page pixels.
    When max_width is given and the line is wider, it is shrunk to
    fit (never enlarged). Returns the width actually drawn."""
    w = text_width(text, cap, tracking)
    if max_width is not None and w > max_width:
        cap = cap * max_width / w
        w = max_width
    if align == "center":
        x = x - w / 2.0
    elif align == "right":
        x = x - w
    scale = cap / 7.0 * SS
    thick = max(1.1, cap * weight) * SS
    pen = x * SS
    top = y_top * SS
    for ch in text:
        adv, strokes = GLYPHS.get(ch, GLYPHS[" "])
        for stroke in strokes:
            pts = [(pen + gx * scale, top + gy * scale) for gx, gy in stroke]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                cv.stroke(ax, ay, bx, by, colour, thick)
            if len(pts) == 1:
                cv.stamp(pts[0][0], pts[0][1], thick / 2.0, colour)
        pen += (adv + tracking) * scale
    return w


def draw_lines(cv, lines, x, y_top, cap, pitch, colour, **kw):
    y = y_top
    for line in lines:
        draw_text(cv, line, x, y, cap, colour, **kw)
        y += pitch
    return y


# ------------------------------------------------------------- the page

def panel(name):
    return read_png(os.path.join(HERE, "assets", name))


def frame(cv, x, y, w, h):
    cv.fill_rect(x - 1, y - 1, w + 2, 1.4, INK)
    cv.fill_rect(x - 1, y + h - 0.4, w + 2, 1.4, INK)
    cv.fill_rect(x - 1, y - 1, 1.4, h + 2, INK)
    cv.fill_rect(x + w - 0.4, y - 1, 1.4, h + 2, INK)


def compose():
    cv = Canvas(CAN_W, CAN_H, PAPER)
    left = 30
    width = PAGE_W - 2 * left

    # Masthead between a thick-and-thin rule pair.
    cv.fill_rect(left, 12, width, 3.2, INK)
    cv.fill_rect(left, 19.5, width, 1.0, INK)
    draw_text(cv, "THE WORLD IN ONE DAY", PAGE_W / 2, 27, 37, INK,
              weight=0.15, align="center")
    cv.fill_rect(left, 72, width, 1.0, INK)

    # The date, white on red - the day is named three times on the page.
    cv.fill_rect(left, 80, width, 36, RED)
    draw_text(cv, "FRIDAY, 27 NOVEMBER 2026", PAGE_W / 2, 88, 20, WHITE,
              weight=0.16, align="center")

    # Hero: smoke over the Gulf after the drone attack on Kuwait.
    w, h, img = panel("gulf.png")
    cv.paste(img, w, h, left, 124)
    frame(cv, left, 124, 964, 200)
    draw_text(cv, "KUWAIT · MIDDLE EAST", left, 334, 13, RED, weight=0.17)
    draw_lines(cv, ["DRONE ATTACK IN KUWAIT", "KILLS TWO ITALIANS"],
               left, 354, 44, 54, INK, weight=0.145)
    draw_lines(cv, ["ROME SAYS THE DRONE WAS MADE IN IRAN; TEHRAN DENIES ANY ROLE",
                    "AND OFFERS A JOINT PROBE. THE UN CONDEMNS THE ATTACK."],
               left, 464, 14.5, 23, INK, weight=0.125)
    cv.fill_rect(left, 512, width, 2.0, INK)

    # Three photographic stories in a row.
    stories = [
        ("navy.png", "GULF OF OMAN",
         ["US DISABLES SHIP", "OVER IRAN BLOCKADE"],
         ["CENTCOM STOPS THE PALAU-FLAGGED",
          "M/V PACIFIC ARCHER IN THE GULF",
          "OF OMAN; THE CREW IS UNHARMED."]),
        ("grain.png", "UKRAINE · BLACK SEA",
         ["KYIV PROPOSES A", "BLACK SEA CEASEFIRE"],
         ["ZELENSKYY WARNS OF A NEW RUSSIAN",
          "MASS STRIKE; KYIV OFFERS A TRUCE",
          "TO REOPEN GRAIN EXPORTS."]),
        ("mine.png", "INDONESIA · BOGOR",
         ["13 MINERS DEAD IN", "ILLEGAL GOLD MINE"],
         ["THE SEARCH AT THE UNAUTHORISED",
          "MINE WINDS DOWN; ALL 13 OF THE",
          "DEAD ARE CONFIRMED."]),
    ]
    col_x = [30, 357, 684]
    col_w = 309
    for (name, kicker, headline, sub), x in zip(stories, col_x):
        w, h, img = panel(name)
        cv.paste(img, w, h, x, 520)
        frame(cv, x, 520, col_w, 112)
        draw_text(cv, kicker, x, 640, 10.5, RED, weight=0.17,
                  max_width=col_w)
        draw_lines(cv, headline, x, 656, 15.5, 21, INK, weight=0.15,
                   max_width=col_w)
        draw_lines(cv, sub, x, 700, 11.3, 15.5, INK, weight=0.125,
                   max_width=col_w)

    # Briefing band: the rest of the day in five two-line items.
    cv.fill_rect(left, 754, width, 30, INK)
    draw_text(cv, "ALSO ON 27 NOVEMBER", left + 12, 761.5, 14, WHITE,
              weight=0.15)
    draw_text(cv, "FIVE MORE STORIES", left + width - 12, 763.5, 10.5,
              (168, 170, 176), weight=0.14, align="right")
    briefing = [
        ("THANKSGIVING STORM SNARLS THE UNITED STATES",
         "2,200+ FLIGHTS DELAYED, 400+ CANCELLED; OUTAGES PEAK NEAR 900,000 HOMES; MACY'S PARADE POSTPONED."),
        ("NEW ZEALAND ENDS WITH A HUNG PARLIAMENT",
         "THE GOVERNING BLOC HOLDS 65 OF 130 SEATS, ONE SHORT; THE OPPORTUNITY PARTY (7) IS KINGMAKER."),
        ("SPAIN VOTES IN A SNAP ELECTION ON SUNDAY",
         "HOUSING, IMMIGRATION AND CORRUPTION DOMINATE; SANCHEZ AND HIS PSOE FACE PP AND A RISING VOX."),
        ("US PROPOSES NEW TARIFFS ON CHINA AND 13 MORE",
         "SECTION 301 DUTIES WOULD HIT 14 ECONOMIES IN ALL; BEIJING URGES WASHINGTON TO WITHDRAW THEM."),
        ("ECB WARNS EURO INFLATION MAY STAY ABOVE 3%",
         "NAGEL SAYS MORE RATE HIKES ARE POSSIBLE IN DECEMBER AS ENERGY PRICES BITE."),
    ]
    y = 796
    for headline, summary in briefing:
        draw_text(cv, headline, left, y, 13.5, INK, weight=0.15,
                  max_width=width)
        draw_text(cv, summary, left, y + 19, 11.3, (52, 55, 62),
                  weight=0.125, max_width=width)
        y += 37

    # Colophon: what the page is, and how it was made.
    cv.fill_rect(left, 988, width, 1.0, INK)
    draw_text(cv, "NINE STORIES · ONE DAY · PICTURE PANELS ARE AI-GENERATED ART · EVERY LETTER IS SET BY THE PROGRAM",
              PAGE_W / 2, 996, 9.5, GREY, weight=0.13, align="center",
              max_width=width)
    return cv


# ------------------------------------------------------- shrink and save

def downscale(cv):
    """Box-average the supersampled canvas down to page size."""
    out = [bytearray(PAGE_W * PAGE_H) for _ in range(3)]
    w2 = cv.w
    for c in range(3):
        src = cv.pl[c]
        dst = out[c]
        for y in range(PAGE_H):
            r0 = 2 * y * w2
            r1 = r0 + w2
            o = y * PAGE_W
            for x in range(PAGE_W):
                i = r0 + 2 * x
                j = r1 + 2 * x
                dst[o + x] = (src[i] + src[i + 1] + src[j] + src[j + 1] + 2) >> 2
    return out


BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


def median_cut_palette(planes, size=256):
    """Count colours in 15-bit space and split the fullest boxes
    until there are `size` of them; returns (palette, box_of) where
    box_of maps a 15-bit colour key to its palette index."""
    npix = PAGE_W * PAGE_H
    counts = [0] * 32768
    pr, pg, pb = planes
    for i in range(npix):
        counts[((pr[i] >> 3) << 10) | ((pg[i] >> 3) << 5) | (pb[i] >> 3)] += 1
    boxes = [[k for k in range(32768) if counts[k]]]
    while len(boxes) < size:
        best = None
        for bi, box in enumerate(boxes):
            if len(box) < 2:
                continue
            lo = [32, 32, 32]
            hi = [-1, -1, -1]
            pop = 0
            for k in box:
                pop += counts[k]
                for ch in range(3):
                    v = (k >> (10 - 5 * ch)) & 31
                    if v < lo[ch]:
                        lo[ch] = v
                    if v > hi[ch]:
                        hi[ch] = v
            spread = max(hi[ch] - lo[ch] for ch in range(3))
            score = spread * pop
            if best is None or score > best[0]:
                best = (score, bi, lo, hi)
        if best is None:
            break
        _score, bi, lo, hi = best
        box = boxes[bi]
        ch = max(range(3), key=lambda c: hi[c] - lo[c])
        box.sort(key=lambda k: (k >> (10 - 5 * ch)) & 31)
        total = sum(counts[k] for k in box)
        acc = 0
        cut = len(box) - 1
        for i, k in enumerate(box):
            acc += counts[k]
            if acc >= total / 2:
                cut = i
                break
        cut = min(max(cut, 0), len(box) - 2)
        boxes[bi] = box[:cut + 1]
        boxes.append(box[cut + 1:])
    palette = []
    box_of = {}
    for bi, box in enumerate(boxes):
        sums = [0, 0, 0]
        pop = 0
        for k in box:
            n = counts[k]
            pop += n
            for ch in range(3):
                sums[ch] += ((k >> (10 - 5 * ch)) & 31) * n
            box_of[k] = bi
        rgb = []
        for ch in range(3):
            v5 = sums[ch] // pop if pop else 0
            rgb.append((v5 << 3) | (v5 >> 2))
        palette.append(tuple(rgb))
    return palette, box_of


def write_png(path, planes):
    palette, box_of = median_cut_palette(planes)
    pal = bytes(v for rgb in palette for v in rgb)
    pal += bytes(768 - len(pal))
    lut = {}

    def nearest(r, g, b):
        key = (r >> 4, g >> 4, b >> 4)
        idx = lut.get(key)
        if idx is None:
            best_d = None
            for i, (pr, pg, pb) in enumerate(palette):
                d = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
                if best_d is None or d < best_d:
                    best_d = d
                    idx = i
            lut[key] = idx
        return idx

    pr, pg, pb = planes
    raw = bytearray()
    for y in range(PAGE_H):
        raw.append(0)
        base = y * PAGE_W
        brow = (y & 3) * 4
        for x in range(PAGE_W):
            i = base + x
            off = BAYER[brow + (x & 3)] - 7.5
            r = int(min(255, max(0, pr[i] + off)))
            g = int(min(255, max(0, pg[i] + off)))
            b = int(min(255, max(0, pb[i] + off)))
            raw.append(nearest(r, g, b))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", PAGE_W, PAGE_H, 8, 3, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
           + chunk(b"PLTE", pal)
           + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    cv = compose()
    planes = downscale(cv)
    os.makedirs(out_dir, exist_ok=True)
    size = write_png(os.path.join(out_dir, "entry.png"), planes)
    print("wrote entry.png", PAGE_W, "x", PAGE_H, size, "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
