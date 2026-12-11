# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""Print a page on a USB printer with IPP-over-USB, from a board with USB host.

The printer must offer IPP-over-USB (an interface of class 7, subclass 1, protocol 4),
which most AirPrint / IPP Everywhere printers with a USB port do.

Pick the printer by vendor ID, product ID and serial number. With PRINTER_SERIAL left as
None, this lists the attached USB devices that have an IPP-over-USB interface and stops.
"""

import time

import terminalio
import usb.core

from adafruit_paperprint import ipp_usb
from adafruit_paperprint.font import BuiltinFont
from adafruit_paperprint.page import Page, urf_document
from adafruit_paperprint.printer import IppPrinter

PRINTER_VID = 0x0000  # your printer's USB vendor ID
PRINTER_PID = 0x0000  # your printer's USB product ID
PRINTER_SERIAL = ""  # your printer's USB serial number (a string)

if PRINTER_SERIAL == "":
    print("USB devices with an IPP-over-USB interface:")
    for dev in usb.core.find(find_all=True):
        try:
            if ipp_usb.ipp_usb_interfaces(dev):
                print(
                    f"  vid 0x{dev.idVendor:04x} pid 0x{dev.idProduct:04x}",
                    f"serial {dev.serial_number!r} {dev.manufacturer} {dev.product}",
                )
        except usb.core.USBError as e:
            print(f"  0x{dev.idVendor:04x}:0x{dev.idProduct:04x} unreadable: {e}")
    print("Set PRINTER_VID, PRINTER_PID and PRINTER_SERIAL to print.")
    while True:
        time.sleep(1)

font = BuiltinFont(terminalio.FONT)
page = Page("na_letter_8.5x11in", dpi=100, scale=3)  # 100 dpi drawing, sent at 300 dpi
page.text(50, 50, "Hello over USB", font, scale=4)
page.frame(40, 30, page.width - 80, 100, 2)

dev = ipp_usb.find_device(PRINTER_VID, PRINTER_PID, PRINTER_SERIAL)
conn = ipp_usb.IppUsbConnection(dev)
printer = IppPrinter(conn)
with conn:
    state = printer.get_attributes(("printer-make-and-model", "printer-state"))
    print(state["printer-make-and-model"][0], "state", state["printer-state"][0])
    job = printer.print_job(urf_document([page]), job_name="CircuitPython USB hello")
    job_id = job["job-id"][0]
    print("job", job_id, "sent")
    final = printer.wait(
        job_id, timeout=120, poll=3, callback=lambda a: print("  job-state", a.get("job-state"))
    )
    print("done:", final.get("job-state-reasons"))
while True:
    time.sleep(1)
