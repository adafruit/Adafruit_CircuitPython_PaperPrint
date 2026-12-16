# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.ipp_usb`
================================================================================

IPP-over-USB (USB printer class 7/1/4) connection for CircuitPython ``usb.core``.

Each 7/1/4 interface carries plain HTTP/1.1 over one bulk OUT/IN pair, with
``Host: localhost``. The connection object has the ``send`` / ``recv_into`` /
``settimeout`` interface `adafruit_paperprint.http` expects.

Pick the printer yourself (by VID/PID and serial): ``find_device`` refuses to
guess when more than one device matches.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import usb.core

_DESC_CONFIG = 2
_DESC_INTERFACE = 4
_DESC_ENDPOINT = 5
_SET_INTERFACE = 11


def find_device(vid, pid, serial=None):
    """Return the one connected device matching vid/pid (and serial if given)."""
    found = []
    for d in usb.core.find(find_all=True):
        if d.idVendor != vid or d.idProduct != pid:
            continue
        if serial is not None and d.serial_number != serial:
            continue
        found.append(d)
    if len(found) != 1:
        raise RuntimeError(f"expected one {vid:04x}:{pid:04x} serial {serial}, found {len(found)}")
    return found[0]


def config_descriptor(dev):
    """The device's whole configuration descriptor (bytes)."""
    buf = bytearray(9)
    dev.ctrl_transfer(0x80, 6, _DESC_CONFIG << 8, 0, buf, 1000)
    total = buf[2] | (buf[3] << 8)
    buf = bytearray(total)
    n = dev.ctrl_transfer(0x80, 6, _DESC_CONFIG << 8, 0, buf, 1000)
    return bytes(buf[:n]) if isinstance(n, int) else bytes(buf)


def interfaces(cfg):
    """Parse a config descriptor into a list of dicts:
    intf, alt, cls, sub, proto, eps: list of (address, type, max_packet)."""
    out = []
    cur = None
    i = 0
    while i + 1 < len(cfg):
        n = cfg[i]
        if n == 0:
            break
        t = cfg[i + 1]
        if t == _DESC_INTERFACE:
            cur = {
                "intf": cfg[i + 2],
                "alt": cfg[i + 3],
                "cls": cfg[i + 5],
                "sub": cfg[i + 6],
                "proto": cfg[i + 7],
                "eps": [],
            }
            out.append(cur)
        elif t == _DESC_ENDPOINT and cur is not None:
            cur["eps"].append((cfg[i + 2], cfg[i + 3] & 3, cfg[i + 4] | (cfg[i + 5] << 8)))
        i += n
    return out


def ipp_usb_interfaces(dev):
    """All 7/1/4 alt settings as (intf, alt, ep_out, ep_in), preferred first.

    Preferred: interfaces whose alt 0 is *not* the 7/1/2 printer interface, so
    the raw printer path stays untouched (Brother: IF1 alt 1; HP: IF0 alt 1).
    """
    alts = interfaces(config_descriptor(dev))
    alt0_cls = {}
    for a in alts:
        if a["alt"] == 0:
            alt0_cls[a["intf"]] = a["cls"]
    good = []
    for a in alts:
        if (a["cls"], a["sub"], a["proto"]) != (7, 1, 4):
            continue
        ep_out = ep_in = None
        for addr, typ, _ in a["eps"]:
            if typ == 2:
                if addr & 0x80:
                    ep_in = ep_in or addr
                else:
                    ep_out = ep_out or addr
        if ep_out is not None and ep_in is not None:
            good.append((alt0_cls.get(a["intf"]) == 7, a["intf"], a["alt"], ep_out, ep_in))
    good.sort()
    return [g[1:] for g in good]


class IppUsbConnection:
    """HTTP over one IPP-USB interface.

    write_timeout_ms: per-write USB timeout. Keep it long: an inkjet warming up or
    with a full spool stops taking data for many seconds, and a write that times
    out mid-body can't be recovered.
    max_write: bytes per ``dev.write``. On RP2350 boards with PSRAM, usb.core copies
    every non-DMA buffer into an SRAM bounce buffer of the same size, so keep it small.
    """

    host = "localhost"
    zero_length_ok = True  # a 0-byte bulk read is a ZLP, not end of stream

    def __init__(  # noqa: PLR0913, PLR0917
        self,
        dev,
        interface=None,
        alt=None,
        ep_out=None,
        ep_in=None,
        write_timeout_ms=60000,
        max_write=4096,
    ):
        self.dev = dev
        if interface is None:
            choices = ipp_usb_interfaces(dev)
            if not choices:
                raise RuntimeError("device has no IPP-USB (7/1/4) interface")
            interface, alt, ep_out, ep_in = choices[0]
        self.interface = interface
        self.alt = alt
        self.ep_out = ep_out
        self.ep_in = ep_in
        self.write_timeout_ms = write_timeout_ms
        self.max_write = max_write
        self.read_timeout_ms = 500
        self._open = False
        self._find = None  # (vid, pid, serial): finds the device again after close()

    def open(self):
        """Select the IPP-USB alternate setting (configuring the device first if
        needed). Returns self. After :meth:`close` released the device, it is found
        again by VID/PID and serial number."""
        if not self._open:
            if self.dev is None:
                self.dev = find_device(*self._find)
            try:
                self.dev.set_configuration(1)
            except usb.core.USBError:
                pass  # already configured
            self.dev.ctrl_transfer(0x01, _SET_INTERFACE, self.alt, self.interface)
            self._open = True
        return self

    def close(self):
        """Switch the interface back to alternate setting 0, then release the device.

        SET_INTERFACE resets the printer's bulk data toggles to DATA0, but the USB
        host keeps its own toggle for as long as its endpoints stay open, and
        CircuitPython's endpoints stay open until the ``usb.core.Device`` is
        deinitialized. A mismatch makes the host drop the next connection's first
        packet as a "duplicate". ``deinit()`` closes
        the host endpoints, so the next :meth:`open` starts both sides at DATA0.
        """
        if self._open:
            self._open = False
            dev = self.dev
            try:
                dev.ctrl_transfer(0x01, _SET_INTERFACE, 0, self.interface)
            finally:
                if hasattr(dev, "deinit"):  # CircuitPython; PyUSB has none
                    try:
                        serial = dev.serial_number
                    except Exception:  # noqa: BLE001 (a string read can fail)
                        serial = None
                    self._find = (dev.idVendor, dev.idProduct, serial)
                    dev.deinit()
                    self.dev = None

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    def settimeout(self, seconds):
        """Set the read timeout, in seconds (0.1 s at least)."""
        ms = int(seconds * 1000)
        self.read_timeout_ms = 100 if ms < 100 else ms  # short timeouts hang PIO-USB aborts

    def send(self, buf):
        """Write up to ``max_write`` bytes of ``buf``. Returns the count written."""
        n = len(buf)
        if n > self.max_write:
            buf = buf[: self.max_write]
        return self.dev.write(self.ep_out, buf, self.write_timeout_ms)

    def recv_into(self, buf):
        """Returns bytes read; raises usb.core.USBTimeoutError after settimeout()."""
        return self.dev.read(self.ep_in, buf, self.read_timeout_ms)

    def __repr__(self):
        return (
            f"<IppUsbConnection IF{self.interface} alt{self.alt} "
            + f"out 0x{self.ep_out:02x} in 0x{self.ep_in:02x}>"
        )
