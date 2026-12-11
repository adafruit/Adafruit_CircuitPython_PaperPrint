# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""Print a page set in a custom BDF font on a network printer (IPP Everywhere / AirPrint).

Copy paperprint_serif_14.bdf and paperprint_serif_28.bdf next to code.py, set PRINTER_IP and
run this as code.py. Connection and display handling are the same as in
paperprint_simpletest.py.

The font is Fanwood Text by Barry Schwartz (SIL Open Font License 1.1,
https://github.com/theleagueof/fanwood), converted to bitmap fonts with otf2bdf, one file
per size:

    otf2bdf -p 14 -r 300 -l "32_126" -o paperprint_serif_14.bdf "Fanwood Text.otf"
    otf2bdf -p 28 -r 300 -l "32_126" -o paperprint_serif_28.bdf "Fanwood Text.otf"

-p is the size in points, -r the resolution in dpi and -l the characters to keep (printable
ASCII). The OFL reserves the name "Fanwood", and a converted font counts as a Modified
Version, so the BDFs are renamed "PaperPrint Serif" and keep the original copyright and
license notices in its comments.

Convert fonts at the resolution of the page it goes on. This page is drawn at 300 dpi with
scale=1, the same as the font, so each font pixel is one printer dot and 14 pt text prints at
14 pt. A page drawn at 100 dpi (scale=3) is quicker to render, but its fonts need converting
with -r 100 and print with visibly square pixels. For the same reason the heading uses its
own 28 pt file: drawing the 14 pt font with scale=2 doubles its size too, but also doubles
every pixel, so curves and serifs come out jagged.
"""

import time

import supervisor

from adafruit_paperprint.font import BdfFont
from adafruit_paperprint.page import Page, urf_document
from adafruit_paperprint.printer import IppPrinter

PRINTER_IP = "192.168.1.100"  # your printer's IP address
PRINTER_PORT = 631
FONT_FILE = "paperprint_serif_14.bdf"
HEADING_FONT_FILE = "paperprint_serif_28.bdf"
HEADING = "Custom fonts in CircuitPython"


def connect(host, port):
    try:
        import socketpool  # noqa: PLC0415
        import wifi  # noqa: PLC0415

        from adafruit_paperprint.tcp import TcpConnection  # noqa: PLC0415

        return TcpConnection(host, port, pool=socketpool.SocketPool(wifi.radio))
    except ImportError:
        pass
    from adafruit_esp32spi import adafruit_esp32spi  # noqa: PLC0415

    from adafruit_paperprint.esp32spi import EspSpiConnection  # noqa: PLC0415

    return EspSpiConnection(adafruit_esp32spi.ESP_SPIcontrol(), host, port)


font = BdfFont(FONT_FILE)  # all of printable ASCII
# Big glyphs take more RAM, so keep only the characters the heading uses.
heading_font = BdfFont(HEADING_FONT_FILE, HEADING)
page = Page("na_letter_8.5x11in", dpi=300, scale=1)  # drawn and sent at 300 dpi
left = page.inch(0.75)
width = page.width - 2 * left
y = page.inch(0.75)

_, h = page.text(left, y, HEADING, heading_font)
y += h + page.inch(0.05)
page.hline(left, y, width, thickness=4)
y += page.inch(0.25)

y += page.paragraph(
    left,
    y,
    "This page is set in PaperPrint Serif, a bitmap conversion of Fanwood Text by "
    "Barry Schwartz. Any BDF font works: convert a TrueType or OpenType font with "
    "otf2bdf at the page's resolution, copy the file to the board, and load it with "
    "BdfFont.",
    font,
    width,
    line_gap=12,
)
y += page.inch(0.3)

for line in (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "abcdefghijklmnopqrstuvwxyz",
    "0123456789 .,;:!?&$%@#*+=()[]{}",
    "The quick brown fox jumps over the lazy dog.",
):
    _, h = page.text(left, y, line, font)
    y += h + 12

printer = IppPrinter(connect(PRINTER_IP, PRINTER_PORT))
state = printer.get_attributes(
    ("printer-make-and-model", "printer-state", "document-format-supported")
)
print(state["printer-make-and-model"][0], "state", state["printer-state"][0])
if "image/urf" not in state["document-format-supported"]:
    raise RuntimeError("printer doesn't take image/urf")

display = getattr(supervisor.runtime, "display", None)
if display is not None:
    display.auto_refresh = False
try:
    job = printer.print_job(urf_document([page]), job_name="CircuitPython custom font")
finally:
    if display is not None:
        display.auto_refresh = True
job_id = job["job-id"][0]
print("job", job_id, "sent")
final = printer.wait(
    job_id, timeout=120, poll=3, callback=lambda a: print("  job-state", a.get("job-state"))
)
print("done:", final.get("job-state-reasons"))
printer.conn.close()
while True:
    time.sleep(1)
