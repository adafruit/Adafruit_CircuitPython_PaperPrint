# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint`
================================================================================

Print pages on ordinary IPP printers (IPP Everywhere / AirPrint, ``image/urf``) from
CircuitPython, over USB (IPP-over-USB) or the network. The same code runs on CPython.

Pages are drawn as a list of items and rendered one row at a time, then encoded as URF
(Apple Raster) and streamed to the printer, so the whole page is never held in memory.

Nothing is imported by the package itself: import only the modules a program uses.

* `adafruit_paperprint.page`: `Page <adafruit_paperprint.page.Page>` (row-by-row
  renderer) and `urf_document() <adafruit_paperprint.page.urf_document>`
* `adafruit_paperprint.font`: tiny BDF loader, or a firmware font such as ``terminalio.FONT``
* `adafruit_paperprint.printer`: `IppPrinter <adafruit_paperprint.printer.IppPrinter>`,
  attributes, Print-Job and job polling
* `adafruit_paperprint.tcp`: TCP connection (CPython ``socket`` or ``socketpool``)
* `adafruit_paperprint.esp32spi`: TCP connection through an AirLift / nina-fw ESP32
  (``adafruit_esp32spi``)
* `adafruit_paperprint.ipp_usb`: IPP-over-USB connection (``usb.core``)
* `adafruit_paperprint.discover`: find IPP printers with a one-shot mDNS query
* `adafruit_paperprint.urf`: URF (``image/urf``) encoder and decoder
* `adafruit_paperprint.ipp`: IPP message encoding and decoding
* `adafruit_paperprint.http`: minimal HTTP/1.1 POST (chunked or Content-Length)

* Author(s): Tim Cocks

Implementation Notes
--------------------

**Hardware:**

* A printer that accepts ``image/urf`` over IPP (most AirPrint / IPP Everywhere
  printers), reached over the network or by USB.
* Network: a board with native Wi-Fi (``socketpool``) or an AirLift ESP32 co-processor.
* USB: a board with USB host support (``usb.core``).

**Software and Dependencies:**

* Adafruit CircuitPython firmware for the supported boards:
  https://circuitpython.org/downloads

* Optional, for AirLift boards: Adafruit's ESP32SPI library:
  https://github.com/adafruit/Adafruit_CircuitPython_ESP32SPI
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"
