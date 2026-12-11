# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""A printer test page, built with adafruit_paperprint.page. Same code on CPython and
CircuitPython.

    from paperprint_test_page import build
    page = build(font, ["line of info", ...])

Run as code.py, it renders and encodes the page on the board without a printer and reports
the size and time (a dry run). To print it, pass the page to ``IppPrinter.print_job`` as in
paperprint_simpletest.py.

What to check on paper:
  - margin frames at 1..8 mm from the paper edge: the ones inside the printer's
    hardware margin are clipped (Brother: 4.23 mm, so 1-4 mm should be missing);
  - the "2.00 in" box: measure it with a ruler (scale accuracy);
  - grey patches 0..224 and the ramp: halftoning done by the printer;
  - text at scales 1-4 (Terminus 6x12 BDF, 100 dpi logical, x3 to 300 dpi).
"""

from adafruit_paperprint.page import Page, urf_document


def build(font, info=(), media="na_letter_8.5x11in", dpi=100, scale=3):  # noqa: PLR0914
    p = Page(media, dpi=dpi, scale=scale)
    W, H = p.width, p.height

    # Margin frames, 1..8 mm in from each paper edge.
    for mm in range(1, 9):
        d = p.mm(mm)
        p.frame(d, d, W - 2 * d, H - 2 * d, 1, 0)
    x0 = p.mm(10)
    lab_y = p.mm(9) + 2
    p.paragraph(
        x0,
        lab_y,
        "Frames at 1,2,...,8 mm from each edge. Missing ones are"
        " inside the printer's hardware margin.",
        font,
        W - 2 * x0,
        1,
    )

    # Title and info.
    y = p.inch(0.75)
    _, h = p.text(x0, y, "adafruit_paperprint test page", font, 4)
    y += h + p.inch(0.1)
    content_w = W - 2 * x0  # inside the 8 mm frame, with the same gap on the right
    for line in info:
        y += p.paragraph(x0, y, line, font, content_w, 2) + 2

    # Grey patches.
    y += p.inch(0.2)
    size = p.inch(0.75)
    gap = p.inch(0.15)
    for i in range(8):
        v = i * 32
        x = x0 + i * (size + gap)
        p.rect(x, y, size, size, v)
        p.frame(x - 1, y - 1, size + 2, size + 2, 1, 0)
        p.text(x, y + size + 4, str(v), font, 2)
    y += size + p.inch(0.45)

    # Grey ramp.
    ramp_w = W - 2 * x0
    p.gradient(x0, y, ramp_w, p.inch(0.4), 0, 255)
    p.frame(x0 - 1, y - 1, ramp_w + 2, p.inch(0.4) + 2, 1, 0)
    y += p.inch(0.4) + 6
    p.text(x0, y, "ramp 0 .. 255", font, 2)
    y += p.inch(0.45)

    # A 2.00 inch box with a 0.1 inch grid, and text samples beside it.
    box = p.inch(2)
    for i in range(21):
        t = 2 if i % 10 == 0 else 1
        v = 0 if i % 5 == 0 else 160
        p.rect(x0 + i * box // 20 - (t // 2), y, t, box, v)
        p.rect(x0, y + i * box // 20 - (t // 2), box, t, v)
    p.text(x0, y + box + 6, "this box is 2.00 x 2.00 in", font, 2)

    tx = x0 + box + p.inch(0.4)
    ty = y
    for s, sample in (
        (1, "The quick brown fox jumps"),
        (2, "The quick brown fox"),
        (3, "Quick brown fox"),
        (4, "Brown fox"),
    ):
        _, h = p.text(tx, ty, f"scale {s}: {sample}", font, s)
        ty += h + 4
    p.text(tx, ty + 4, "0123456789 !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~", font, 2)

    # Solid block and fine lines near the bottom.
    y = H - p.inch(2.2)
    p.rect(x0, y, p.inch(1.5), p.inch(0.75), 0)
    lx = x0 + p.inch(1.8)
    for i in range(12):
        p.vline(lx + i * 6, y, p.inch(0.75), 1 + i % 3, 0)
    p.text(lx + 80, y, "1-3 px lines (1 px = 0.01 in)", font, 2)
    p.text(x0, H - p.inch(1.1), "bottom of the content area", font, 2)
    return p


if __name__ == "__main__":
    import time  # noqa: PLC0415

    import terminalio  # noqa: PLC0415

    from adafruit_paperprint.font import BuiltinFont  # noqa: PLC0415

    t0 = time.monotonic()
    page = build(BuiltinFont(terminalio.FONT), ["Rendered and encoded by CircuitPython"])
    t1 = time.monotonic()
    size = 0
    for part in urf_document([page]):
        size += len(part)
    t2 = time.monotonic()
    print(f"built {len(page.items)} items in {t1 - t0:.2f} s")
    print(f"encoded {size} bytes of URF in {t2 - t1:.2f} s")
