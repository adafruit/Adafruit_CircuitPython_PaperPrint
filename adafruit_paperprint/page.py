# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.page`
================================================================================

A page described as a list of items, rendered one logical row at a time.

Nothing holds the whole page: ``rows()`` paints each logical row into one
reused buffer, and the URF encoder scales it to device resolution. Coordinates
are logical pixels (``dpi`` per inch); ``page.inch(1.5)`` converts.

Grey only for now: values are 0 (black) .. 255 (white).

Landscape: ``Page(media, landscape=True)`` swaps ``width``/``height`` and every
drawing call uses landscape coordinates. Rows are still produced for the portrait
sheet the printer feeds, with the content turned 90 degrees counter-clockwise (the
top of the landscape page is on the sheet's left edge, the same as IPP
``orientation-requested`` landscape). Printers don't rotate raster (URF/PWG) jobs
themselves, so the rotation has to happen here.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

from . import urf

try:  # imported once here: on CircuitPython every `import array` searches the filesystem
    from array import array as _array  # (a file may override a built-in), ~17 ms on a Fruit Jam
except ImportError:
    _array = None

WHITE = 0xFF

MEDIA = {  # PWG name: (width, height) in inches
    "na_letter_8.5x11in": (8.5, 11.0),
    "na_legal_8.5x14in": (8.5, 14.0),
    "iso_a4_210x297mm": (210 / 25.4, 297 / 25.4),
}


class _Item:
    def clip(self, width, height):
        """Clip to the sheet (device orientation, logical px)."""
        self.x0 = max(0, self.x0)
        self.x1 = min(width, self.x1)
        self.y0 = max(0, self.y0)
        self.y1 = min(height, self.y1)
        return self.x1 > self.x0 and self.y1 > self.y0


class _Rect(_Item):
    def __init__(self, x, y, w, h, value):
        self.x0, self.y0, self.x1, self.y1 = x, y, x + w, y + h
        self.fill = value

    def prepare(self):
        self.fill = bytes([self.fill]) * (self.x1 - self.x0)

    def paint(self, row, y):
        row[self.x0 : self.x1] = self.fill


class _RowImage(_Item):
    """Rows from a callable: row_fn(i) -> bytes-like of length w (i from 0)."""

    def __init__(self, x, y, w, h, row_fn):
        self.x0, self.y0, self.x1, self.y1 = x, y, x + w, y + h
        self.row_fn = row_fn
        self.cx0 = x

    def prepare(self):
        self.cx1 = self.x1 - self.cx0

    def paint(self, row, y):
        data = self.row_fn(y - self.y0_orig)
        off = self.x0 - self.cx0
        row[self.x0 : self.x1] = data[off : self.cx1]


class _RotImage(_Item):
    """A landscape image turned onto the portrait sheet.

    Each sheet row is one landscape column, so the whole image is read once in
    prepare() and stored transposed (w * h bytes, column after column); a column is then
    a plain slice. (Not a strided slice of the row-major data: CircuitPython supports
    only step 1 slices of bytes, found 2026-12-10.)
    """

    def __init__(self, x, y, w, h, row_fn, lw):  # noqa: PLR0913, PLR0917
        # landscape (lx, ly) -> sheet (ly, lw - 1 - lx)
        self.lx0, self.ly0, self.w, self.h = x, y, w, h
        self.lw = lw
        self.row_fn = row_fn
        self.x0, self.x1 = y, y + h
        self.y0, self.y1 = lw - (x + w), lw - x

    def prepare(self):
        w, h = self.w, self.h
        cols = bytearray(w * h)
        for i in range(h):
            r = self.row_fn(i)
            k = i
            for c in range(w):
                cols[k] = r[c]
                k += h
        self.data = cols
        self.off0 = self.x0 - self.ly0
        self.off1 = self.x1 - self.ly0
        self.row_fn = None

    def paint(self, row, y):
        k = (self.lw - 1 - y - self.lx0) * self.h
        row[self.x0 : self.x1] = self.data[k + self.off0 : k + self.off1]


class _Text(_Item):
    """Ink spans per font row; only the glyph pixels are painted (transparent)."""

    def __init__(self, x, y, text, font, scale, value, max_width=None):  # noqa: PLR0913, PLR0917
        self.scale = scale
        self.fill = value
        nrows = font.line_height
        spans = [[] for _ in range(nrows)]
        cx = 0
        limit = max_width // scale if max_width is not None else None
        for ch in text:
            g = font.glyphs.get(ord(ch)) or font.glyphs.get(63)
            if g is None:
                continue
            if limit is not None and cx + g.advance > limit:
                break  # whole glyphs only
            top = font.ascent - g.dy - g.height
            for r in range(g.height):
                bits = g.rows[r]
                fr = top + r
                if not bits or fr < 0 or fr >= nrows:
                    continue
                bx = 0
                while bx < g.width:
                    if bits >> (g.width - 1 - bx) & 1:
                        start = bx
                        while bx < g.width and bits >> (g.width - 1 - bx) & 1:
                            bx += 1
                        spans[fr].append(
                            (x + (cx + g.dx + start) * scale, x + (cx + g.dx + bx) * scale)
                        )
                    else:
                        bx += 1
            cx += g.advance
        self.spans = spans
        # The box covers the ink too: a glyph can reach left of its origin
        # (negative BBX dx, e.g. DejaVu "J") or right of its advance.
        self.advance_width = cx * scale
        lo, hi = x, x + cx * scale
        for row_spans in spans:
            for a, b in row_spans:
                lo = min(lo, a)
                hi = max(hi, b)
        self.x0, self.y0 = lo, y
        self.x1, self.y1 = hi, y + nrows * scale

    def prepare(self):
        fills = {}  # one shared fill per span length
        x0, x1 = self.x0, self.x1
        out = []
        for row_spans in self.spans:
            r = []
            for span_a, span_b in row_spans:
                a = max(span_a, x0)
                b = min(span_b, x1)
                if b > a:
                    f = fills.get(b - a)
                    if f is None:
                        f = fills[b - a] = bytes([self.fill]) * (b - a)
                    r.append((a, b, f))
            out.append(r)
        self.spans = out

    def paint(self, row, y):
        for a, b, f in self.spans[(y - self.y0_orig) // self.scale]:
            row[a:b] = f


class _RotText(_Item):
    """Landscape text turned onto the portrait sheet: each sheet row is one landscape
    column of the text, painted as vertical ink runs.

    Kept small for boards without much RAM: the runs are stored once per font column
    (not once per scaled column), as start/end sheet x pairs in one array of 16-bit
    values, with a second 16-bit array of where each column's pairs start. Both arrays
    are made at their final size. The fills are shared, one per run length."""

    def __init__(self, text_item, lw):
        t = text_item
        s = t.scale
        self.fill = t.fill
        self.scale = s
        self.lw = lw
        self.lx0 = t.x0
        self.base = t.y0  # sheet x of font row 0
        # Ink of each font column as a bit mask of font rows. Span ends are all
        # t.x0 + k * scale, so (a - t.x0) // scale is a font column.
        masks = [0] * ((t.x1 - t.x0) // s)
        for fr, spans in enumerate(t.spans):
            bit = 1 << fr
            for a, b in spans:
                for c in range((a - t.x0) // s, (b - t.x0) // s):
                    masks[c] |= bit
        self.masks = masks
        self.x0, self.x1 = t.y0, t.y1
        self.y0, self.y1 = lw - t.x1, lw - t.x0

    def prepare(self):
        # Runs of each font column as clipped sheet x (start, end) pairs. Columns repeat
        # (stems, the gap between glyphs, repeated letters), so each distinct mask is
        # decoded once; the pairs are collected in a list and made into an array at the end.
        s, base, x0, x1, value = self.scale, self.base, self.x0, self.x1, self.fill
        decoded = {}  # mask -> [a, b, a, b, ...]
        fills = {}
        vals = []
        starts = [0]
        for mask in self.masks:
            d = decoded.get(mask)
            if d is None:
                d = decoded[mask] = _mask_runs(mask, base, s, x0, x1, value, fills)
            if d:
                vals.extend(d)
            starts.append(len(vals))
        self.masks = None
        self.runs = _array_h(vals)
        self.starts = _array_h(starts) if len(vals) < 0x10000 else starts
        self.fills = fills
        self.k = self.lw - 1 - self.lx0  # font column of sheet row y: (k - y) // scale

    def paint(self, row, y):
        c = (self.k - y) // self.scale
        starts = self.starts
        runs = self.runs
        fills = self.fills
        for i in range(starts[c], starts[c + 1], 2):
            a = runs[i]
            b = runs[i + 1]
            row[a:b] = fills[b - a]


def _mask_runs(mask, base, scale, x0, x1, value, fills):  # noqa: PLR0913, PLR0917
    """The ink runs of one font column (``mask``: bit r = font row r) as clipped sheet x
    values ``[a, b, a, b, ...]``; adds a fill to ``fills`` for each new run length."""
    out = []
    fr = 0
    while mask:
        if not mask & 1:
            mask >>= 1
            fr += 1
            continue
        r0 = fr
        while mask & 1:
            mask >>= 1
            fr += 1
        a = max(base + r0 * scale, x0)
        b = min(base + fr * scale, x1)
        if b > a:
            out.append(a)
            out.append(b)
            if b - a not in fills:
                fills[b - a] = bytes([value]) * (b - a)
    return out


def _array_h(values):
    """An array of unsigned 16-bit ``values`` (a list where there's no array module)."""
    if _array is None:
        return list(values)
    return _array("H", values)


class Page:
    """page = Page("na_letter_8.5x11in", dpi=100, scale=3)  # prints at 300 dpi
    page = Page("na_letter_8.5x11in", landscape=True)    # 11 x 8.5 in drawing area

    width/height: the logical drawing area (swapped when landscape).
    device_width/device_height: printer pixels of the sheet as fed, always portrait.
    """

    def __init__(self, media="na_letter_8.5x11in", dpi=100, scale=3, landscape=False):
        w_in, h_in = MEDIA[media]
        self.media = media
        self.dpi = dpi
        self.scale = scale
        self.landscape = landscape
        self.device_dpi = dpi * scale
        self.device_width = int(w_in * self.device_dpi + 0.5)
        self.device_height = int(h_in * self.device_dpi + 0.5)
        # the sheet in logical px, as the rows are produced (portrait)
        self.sheet_width = self.device_width // scale
        self.sheet_height = self.device_height // scale
        if landscape:
            self.width, self.height = self.sheet_height, self.sheet_width
        else:
            self.width, self.height = self.sheet_width, self.sheet_height
        self.items = []

    def inch(self, v):
        """Inches to logical pixels."""
        return int(v * self.dpi + 0.5)

    def mm(self, v):
        """Millimetres to logical pixels."""
        return int(v * self.dpi / 25.4 + 0.5)

    def _add(self, item):
        y0 = item.y0
        if item.clip(self.sheet_width, self.sheet_height):
            item.order = len(self.items)
            item.y0_orig = y0
            item.prepare()
            self.items.append(item)
        return item

    def rect(self, x, y, w, h, value=0):
        """Fill a rectangle with grey ``value`` (0 black .. 255 white)."""
        if self.landscape:
            x, y, w, h = y, self.width - x - w, h, w
        self._add(_Rect(x, y, w, h, value))

    def frame(self, x, y, w, h, thickness=1, value=0):  # noqa: PLR0913, PLR0917
        """Outline a rectangle with lines ``thickness`` px wide, drawn inside the box."""
        t = thickness
        self.rect(x, y, w, t, value)
        self.rect(x, y + h - t, w, t, value)
        self.rect(x, y + t, t, h - 2 * t, value)
        self.rect(x + w - t, y + t, t, h - 2 * t, value)

    def hline(self, x, y, w, thickness=1, value=0):
        """A horizontal line ``w`` px long and ``thickness`` px thick, its top at ``y``."""
        self.rect(x, y, w, thickness, value)

    def vline(self, x, y, h, thickness=1, value=0):
        """A vertical line ``h`` px long and ``thickness`` px thick, its left side at ``x``."""
        self.rect(x, y, thickness, h, value)

    def text(self, x, y, text, font, scale=1, value=0, max_width=None):  # noqa: PLR0913, PLR0917
        """Draw one line of text with its top at y. Returns (width, height) in logical px;
        width is the advance width (ink may overhang it slightly).

        Nothing stops text at frames or the page edge: pass max_width to cut the line
        (whole glyphs only), or use paragraph() to wrap it."""
        item = _Text(x, y, text, font, scale, value, max_width)
        w, h = item.advance_width, item.y1 - item.y0
        if self.landscape:
            item = _RotText(item, self.width)
        self._add(item)
        return w, h

    @staticmethod
    def wrap(text, font, width, scale=1):
        """Split text into lines no wider than width logical px. Breaks at spaces;
        a word wider than the line is broken between characters."""
        lines = []
        for para in text.split("\n"):
            line = ""
            for piece in para.split(" "):
                word = piece
                trial = word if not line else line + " " + word
                if font.text_width(trial, scale) <= width:
                    line = trial
                    continue
                if line:
                    lines.append(line)
                    line = ""
                while font.text_width(word, scale) > width:
                    k = 1
                    while k < len(word) and font.text_width(word[: k + 1], scale) <= width:
                        k += 1
                    lines.append(word[:k])
                    word = word[k:]
                line = word
            lines.append(line)
        return lines

    def paragraph(self, x, y, text, font, width, scale=1, value=0, line_gap=2):  # noqa: PLR0913, PLR0917
        """Draw text wrapped to width logical px. Returns the height used."""
        h = font.line_height * scale
        n = 0
        for line in self.wrap(text, font, width, scale):
            self.text(x, y + n * (h + line_gap), line, font, scale, value)
            n += 1
        return n * (h + line_gap) - line_gap if n else 0

    def image(self, x, y, w, h, row_fn):
        """Grey image; row_fn(i) returns row i (0..h-1) as w bytes.

        On a landscape page the image is read whole when added (w * h bytes)."""
        if self.landscape:
            self._add(_RotImage(x, y, w, h, row_fn, self.width))
        else:
            self._add(_RowImage(x, y, w, h, row_fn))

    def gradient(self, x, y, w, h, start=0, end=255):  # noqa: PLR0913, PLR0917
        """Horizontal grey ramp from start (left) to end (right)."""
        data = bytearray(w)
        for i in range(w):
            data[i] = start + (end - start) * i // (w - 1 if w > 1 else 1)
        data = bytes(data)
        self.image(x, y, w, h, lambda i: data)

    def rows(self):
        """Yield every logical row of the sheet as fed (portrait), top to bottom
        (the same bytearray, repainted)."""
        white = bytes([WHITE]) * self.sheet_width
        row = bytearray(white)
        items = sorted(self.items, key=lambda it: it.y0)
        n = len(items)
        k = 0
        active = []
        for y in range(self.sheet_height):
            changed = False
            while k < n and items[k].y0 <= y:
                active.append(items[k])
                k += 1
                changed = True
            if active:
                keep = [it for it in active if it.y1 > y]
                if len(keep) != len(active):
                    active = keep
            if not active:
                yield white
                continue
            if changed:
                active.sort(key=lambda it: it.order)
            row[:] = white
            for it in active:
                it.paint(row, y)
            yield row

    def urf_parts(self, quality=0, duplex=1):
        """Generator: URF page header + line data for this page (no file header)."""
        yield urf.page_header(
            self.device_width,
            self.device_height,
            self.device_dpi,
            color=False,
            duplex=duplex,
            quality=quality,
        )
        yield from urf.encode_rows(
            self.rows(),
            self.sheet_width,
            self.sheet_height,
            self.scale,
            self.device_width,
            self.device_height,
        )


def urf_document(pages, quality=0, duplex=1):
    """Generator of a whole URF document for a list of Pages."""
    yield urf.file_header(0)
    for p in pages:
        yield from p.urf_parts(quality, duplex)
