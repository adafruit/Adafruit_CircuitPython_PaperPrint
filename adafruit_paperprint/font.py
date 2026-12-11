# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.font`
================================================================================

Tiny BDF font loader (no displayio needed). CPython and CircuitPython.

Only the characters asked for are kept: each glyph is a list of row bitmasks.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"


class Glyph:
    """One glyph: ink box size (``width``, ``height``), offset from the origin (``dx``, ``dy``),
    ``advance`` and ``rows`` (one int bitmask per row)."""

    def __init__(self, width, height, dx, dy, advance, rows):  # noqa: PLR0913, PLR0917
        self.width = width
        self.height = height
        self.dx = dx
        self.dy = dy
        self.advance = advance
        self.rows = rows  # ints; bit (rowbits - 1 - x) is pixel x


class BdfFont:
    """font = BdfFont("ter-u12n.bdf"); font.ascent, font.descent, font.glyphs[cp]."""

    def __init__(self, path, chars=None):  # noqa: PLR0912
        if chars is None:
            chars = [chr(c) for c in range(32, 127)]
        wanted = set(ord(c) for c in chars)
        self.glyphs = {}
        self.ascent = self.descent = 0
        with open(path) as f:
            cp = None
            bbx = None
            advance = 0
            rows = None
            for raw in f:
                line = raw.strip()
                if rows is not None:
                    if line == "ENDCHAR":
                        w, h, dx, dy = bbx
                        bits = len(rows[0]) * 4 if rows else 0
                        ints = [int(r, 16) >> (bits - w) if bits else 0 for r in rows]
                        # Trim blank rows (fixed-cell fonts such as Terminus store full
                        # cells), so glyph boxes are the ink, as in BuiltinFont.
                        while ints and not ints[-1]:
                            ints.pop()
                            dy += 1
                        k = 0
                        while k < len(ints) and not ints[k]:
                            k += 1
                        ints = ints[k:]
                        if not ints:
                            w = dx = dy = 0
                        self.glyphs[cp] = Glyph(w, len(ints), dx, dy, advance, ints)
                        rows = None
                        cp = None
                    else:
                        rows.append(line)
                    continue
                if line.startswith("ENCODING "):
                    cp = int(line.split()[1])
                elif cp is None:
                    if line.startswith("FONT_ASCENT "):
                        self.ascent = int(line.split()[1])
                    elif line.startswith("FONT_DESCENT "):
                        self.descent = int(line.split()[1])
                elif line.startswith("DWIDTH "):
                    advance = int(line.split()[1])
                elif line.startswith("BBX "):
                    bbx = [int(v) for v in line.split()[1:5]]
                elif line == "BITMAP":
                    if cp in wanted:
                        rows = []
                    else:
                        cp = None
        self.line_height = self.ascent + self.descent

    def text_width(self, text, scale=1):
        """Advance width of ``text`` in pixels, times ``scale``. Characters the font lacks
        count as ``?``."""
        w = 0
        for ch in text:
            g = self.glyphs.get(ord(ch)) or self.glyphs.get(63)  # '?'
            if g:
                w += g.advance
        return w * scale


class BuiltinFont(BdfFont):
    """A firmware font (``terminalio.FONT``, a ``fontio.BuiltinFont``) as a BdfFont, so pages
    can print with the board's own font and no font file.

        font = BuiltinFont(terminalio.FONT)            # printable ASCII
        font = BuiltinFont(terminalio.FONT, "0123456789")

    A built-in font stores every glyph as a full cell (``get_bounding_box()`` w x h) in one
    bitmap row of tiles, with no baseline. The baseline is taken from the bottom ink row of
    ``baseline_char`` ("H"); glyphs are trimmed to their ink, as in a BDF. On the Fruit Jam
    (CircuitPython 11) this is Terminus ter-u12n: 6x12, ascent 10, descent 2, the same
    glyphs as the ter-u12n BDF (checked 2026-12-10).
    """

    def __init__(self, font, chars=None, baseline_char="H"):
        if chars is None:
            chars = [chr(c) for c in range(32, 127)]
        cell_h = font.get_bounding_box()[1]
        cells = {}
        for ch in set(chars) | {"?", baseline_char}:
            g = font.get_glyph(ord(ch))
            if g is None:
                continue
            b = g.bitmap
            x0 = g.tile_index * g.width
            rows = []
            for y in range(g.height):
                v = 0
                for x in range(g.width):
                    v = v << 1 | (1 if b[x0 + x, y] else 0)
                rows.append(v)
            cells[ord(ch)] = (g, rows)
        base = cells.get(ord(baseline_char))
        ascent = cell_h
        if base is not None:
            ink = [i for i, r in enumerate(base[1]) if r]
            if ink:
                ascent = ink[-1] + 1
        self.ascent = ascent
        self.descent = cell_h - ascent
        self.line_height = cell_h
        self.glyphs = {}
        for cp, (g, cell_rows) in cells.items():
            ink = [i for i, r in enumerate(cell_rows) if r]
            if ink:
                top, bottom = ink[0], ink[-1] + 1
                rows = cell_rows[top:bottom]
            else:
                top = bottom = ascent
                rows = []
            # BdfFont: glyph top row = ascent - dy - height
            self.glyphs[cp] = Glyph(
                g.width if rows else 0, len(rows), g.dx, ascent - bottom, g.shift_x, rows
            )
