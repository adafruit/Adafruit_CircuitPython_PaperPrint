# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""List the IPP printers on the local network (one-shot mDNS query).

Use the list to choose a printer, then print to its IP address (see
paperprint_simpletest.py). Don't print to whichever printer answered first.
"""

from adafruit_paperprint import discover


def udp():
    try:
        import socketpool  # noqa: PLC0415
        import wifi  # noqa: PLC0415

        return discover.SocketUdp(socketpool.SocketPool(wifi.radio))
    except ImportError:
        pass
    try:
        from adafruit_esp32spi import adafruit_esp32spi  # noqa: PLC0415
    except ImportError:
        return discover.SocketUdp()  # CPython
    # AirLift: ESP_SPIcontrol() with no pins where CircuitPython owns the ESP32 (Fruit Jam),
    # otherwise build it with your board's pins.
    return discover.EspSpiUdp(adafruit_esp32spi.ESP_SPIcontrol())


printers = discover.find_printers(udp(), timeout=3)
print(f"found {len(printers)} printer(s)")
for p in printers:
    urf = "yes" if p["urf"] else "no"
    print(f"  {p['name']}  ip {p['ip']} port {p['port']} path {p['path']}  urf {urf}")
