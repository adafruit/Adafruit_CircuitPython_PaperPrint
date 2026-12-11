# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.urf`
================================================================================

URF (Apple Raster, ``image/urf``) encoder and decoder.

Runs on CPython and CircuitPython. Header bytes match what CUPS writes
(checked 2026-12-04): file page count 0; page header bpp 8 + colour space 0
(W8) or bpp 24 + colour space 1 (SRGB24); duplex 1; quality 0.

Line coding: one line-repeat byte (identical rows - 1), then packets:
  0x00-0x7F  n+1 copies of the next pixel
  0x81-0xFF  257-n literal pixels follow
  0x80       rest of the line is white

The encoder takes logical rows and scales them up by an integer factor while
encoding: pixels become runs, rows become line-repeat counts. A 100 dpi page
scaled by 3 prints at 300 dpi but costs a third of the per-pixel work.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import struct

WHITE = 0xFF


def file_header(pages=0):
    """``UNIRAST\\0`` + page count. CUPS writes 0 (unknown); printers accept it."""
    return b"UNIRAST\x00" + struct.pack(">I", pages)


def page_header(  # noqa: PLR0913, PLR0917
    width, height, dpi, color=False, duplex=1, quality=0, media_type=0, input_slot=0
):
    """The 32-byte URF page header.

    duplex: 1 simplex, 2 short-edge, 3 long-edge. quality: 0 = printer default
    (what CUPS writes), or 3/4/5.
    """
    hdr = bytearray(32)
    hdr[0] = 24 if color else 8
    hdr[1] = 1 if color else 0
    hdr[2] = duplex
    hdr[3] = quality
    hdr[4] = media_type
    hdr[5] = input_slot
    struct.pack_into(">III", hdr, 12, width, height, dpi)
    return bytes(hdr)


class RowEncoder:
    """Encodes logical rows into URF line packets (without the line-repeat byte).

    width: logical pixels per row. scale: integer horizontal scale factor.
    device_width: pixels per row on the device (default width * scale); any extra
    device pixels on the right are white. bpp_bytes: 1 (W8) or 3 (SRGB24).
    """

    def __init__(self, width, scale=1, device_width=None, bpp_bytes=1):
        self.width = width
        self.scale = scale
        self.device_width = device_width or width * scale
        if self.device_width < width * scale:
            raise ValueError("device_width smaller than width * scale")
        self.bpp = bpp_bytes
        self.white_row = bytes([WHITE]) * (width * bpp_bytes)

    def encode(self, row):
        """row: bytes-like of width * bpp_bytes. Returns packet bytes."""
        if row == self.white_row:
            return b"\x80"
        if self.bpp == 1:
            return self._encode_w8(row)
        return self._encode_rgb(row)

    def _encode_w8(self, row):
        out = bytearray()
        s = self.scale
        end = self.width
        while end and row[end - 1] == WHITE:
            end -= 1
        lit = bytearray()  # pending literal pixels (scale 1 only)
        i = 0
        while i < end:
            v = row[i]
            j = i + 1
            while j < end and row[j] == v:
                j += 1
            n = (j - i) * s
            if n == 1:
                lit.append(v)
                if len(lit) == 128:
                    out.append(129)  # 257 - 128
                    out.extend(lit)
                    lit = bytearray()
            else:
                if lit:
                    _flush_literal(out, lit, 1)
                    lit = bytearray()
                while n > 0:
                    k = 128 if n > 128 else n
                    out.append(k - 1)
                    out.append(v)
                    n -= k
            i = j
        if lit:
            _flush_literal(out, lit, 1)
        if end * s < self.device_width:
            out.append(0x80)
        return bytes(out)

    def _encode_rgb(self, row):
        out = bytearray()
        s = self.scale
        b = self.bpp
        end = self.width
        while end and row[end * b - b : end * b] == b"\xff\xff\xff":
            end -= 1
        lit = bytearray()
        nlit = 0
        i = 0
        while i < end:
            p = row[i * b : i * b + b]
            j = i + 1
            while j < end and row[j * b : j * b + b] == p:
                j += 1
            n = (j - i) * s
            if n == 1:
                lit.extend(p)
                nlit += 1
                if nlit == 128:
                    out.append(129)
                    out.extend(lit)
                    lit = bytearray()
                    nlit = 0
            else:
                if nlit:
                    _flush_literal(out, lit, b)
                    lit = bytearray()
                    nlit = 0
                while n > 0:
                    k = 128 if n > 128 else n
                    out.append(k - 1)
                    out.extend(p)
                    n -= k
            i = j
        if nlit:
            _flush_literal(out, lit, b)
        if end * s < self.device_width:
            out.append(0x80)
        return bytes(out)


def _flush_literal(out, lit, bpp):
    n = len(lit) // bpp
    if n == 1:
        out.append(0)  # a run of one
    else:
        out.append(257 - n)
    out.extend(lit)


def encode_rows(  # noqa: PLR0913, PLR0917
    rows, width, height, scale=1, device_width=None, device_height=None, bpp_bytes=1
):
    """Generator of URF line data (no headers) for one page.

    rows: iterable of ``height`` logical rows (may reuse one buffer). Rows are
    scaled by ``scale`` both ways; device rows past height * scale are white.
    Yields bytes objects, one per group of identical device rows.
    """
    enc = RowEncoder(width, scale, device_width, bpp_bytes)
    dev_h = device_height or height * scale
    prev = None
    prev_packets = None
    count = 0
    done = 0
    for row in rows:
        if prev is not None and row == prev:
            count += scale
            continue
        if prev is not None:
            done += count
            yield _repeat(prev_packets, count)
        prev = bytes(row)
        prev_packets = enc.encode(prev)
        count = scale
    if prev is not None:
        done += count
        yield _repeat(prev_packets, count)
    if done > dev_h:
        raise ValueError("more rows than device_height")
    if done < dev_h:
        yield _repeat(b"\x80", dev_h - done)


def _repeat(packets, count):
    out = bytearray()
    while count > 0:
        k = 256 if count > 256 else count
        out.append(k - 1)
        out.extend(packets)
        count -= k
    return out


def decode(data):
    """Decode a URF file. Returns a list of pages:
    (header dict, pixel bytes), header keys: bpp, colorspace, duplex, quality,
    media_type, input_slot, width, height, dpi. For tests; holds whole pages."""
    if data[:8] != b"UNIRAST\x00":
        raise ValueError("not URF")
    i = 12
    pages = []
    while i + 32 <= len(data):
        h = data[i : i + 32]
        w, ht, dpi = struct.unpack(">III", h[12:24])
        hdr = {
            "bpp": h[0],
            "colorspace": h[1],
            "duplex": h[2],
            "quality": h[3],
            "media_type": h[4],
            "input_slot": h[5],
            "width": w,
            "height": ht,
            "dpi": dpi,
        }
        bpp = h[0] // 8
        stride = w * bpp
        i += 32
        out = bytearray()
        y = 0
        while y < ht:
            rep = data[i] + 1
            i += 1
            row = bytearray()
            while len(row) < stride:
                c = data[i]
                i += 1
                if c == 0x80:
                    row.extend(b"\xff" * (stride - len(row)))
                elif c < 0x80:
                    row.extend(data[i : i + bpp] * (c + 1))
                    i += bpp
                else:
                    n = 257 - c
                    row.extend(data[i : i + n * bpp])
                    i += n * bpp
            if len(row) != stride:
                raise ValueError(f"row overrun at y={y}")
            if y + rep > ht:
                raise ValueError(f"line repeat past page end at y={y}")
            out.extend(bytes(row) * rep)
            y += rep
        pages.append((hdr, bytes(out)))
    return pages
