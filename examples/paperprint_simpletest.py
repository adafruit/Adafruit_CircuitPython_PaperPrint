# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""Print a page on a network printer (IPP Everywhere / AirPrint, image/urf).

Set PRINTER_IP and run this as code.py. The printer is reached by its IP address: give it
a DHCP reservation, or read it from the printer's network settings page. To find printers
on the network, see paperprint_discover.py.

Network stacks:

- Boards with native Wi-Fi (ESP32-S2/S3/C6...): socketpool.SocketPool(wifi.radio) with
  adafruit_paperprint.tcp.TcpConnection.
- Fruit Jam (ESP32-C6 AirLift) with web workflow configured: CircuitPython owns the ESP32,
  so use adafruit_esp32spi's ESP_SPIcontrol() with no pins, plus adafruit_paperprint.esp32spi.
- Other AirLift boards: build ESP_SPIcontrol with your pins; adafruit_paperprint.esp32spi
  works the same.

Keep print() quiet while a job is sent, or pause the display: on boards that show the REPL
on a display, each print() leads to a full redraw of the terminal in the background (about
0.45 s on a Fruit Jam with a 720x400 DVI terminal), which stalls the job. This example turns
the display's auto_refresh off while it sends.
"""

import time

import supervisor
import terminalio

from adafruit_paperprint.font import BuiltinFont
from adafruit_paperprint.page import Page, urf_document
from adafruit_paperprint.printer import IppPrinter

PRINTER_IP = "192.168.1.100"  # your printer's IP address
PRINTER_PORT = 631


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


font = BuiltinFont(terminalio.FONT)
page = Page("na_letter_8.5x11in", dpi=100, scale=3)  # 100 dpi drawing, sent at 300 dpi
left = 50  # 0.5 in margin at 100 dpi
page.text(left, 50, "Hello from CircuitPython", font, scale=4)
page.paragraph(
    left,
    120,
    "This page was drawn and encoded on the board, one row at a time, "
    "and streamed to the printer over IPP without ever holding the whole page.",
    font,
    page.width - 2 * left,
    scale=2,
)
page.frame(left - 10, 30, page.width - 2 * (left - 10), 200, 2)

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
    job = printer.print_job(urf_document([page]), job_name="CircuitPython hello")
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
