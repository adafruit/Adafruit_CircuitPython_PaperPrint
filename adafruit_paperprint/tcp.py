# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.tcp`
================================================================================

TCP connection for IPP (port 631) or raw printing (port 9100).

Works with CPython's ``socket`` module or a CircuitPython ``socketpool.SocketPool``
(or anything with the same ``getaddrinfo`` / ``socket`` API, e.g. an ESP32SPI pool).
Connect by IP address: don't rely on "first printer found".

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import time

EAGAIN = 11  # also EWOULDBLOCK, in lwIP, CircuitPython and Linux
ETIMEDOUT = 110


class TcpConnection:
    """A TCP connection to a printer, for IPP (port 631) or raw printing (port 9100).

    ``host``: the printer's IP address (preferred) or name. ``pool``: a CircuitPython
    ``socketpool.SocketPool``, or None for CPython's ``socket`` module."""

    def __init__(self, host, port=631, pool=None, timeout=30):
        if pool is None:
            import socket as pool  # noqa: PLC0415 (CPython)
        self.pool = pool
        self.host = host if port == 80 or port is None else f"{host}:{port}"
        self.address = (host, port)
        self.timeout = timeout
        self.sock = None
        self.send_waits = 0  # how many times send() found the buffer full (EAGAIN)

    def open(self):
        """Connect (if not connected yet) and return self."""
        if self.sock is None:
            # Always ask for SOCK_STREAM. Without the hint CircuitPython's getaddrinfo() reports
            # type 0, and on espressif socketpool.socket(AF_INET, 0) is a *raw IP* socket: it
            # "connects" at once, sends bare IP packets, and no reply ever arrives.
            stream = self.pool.SOCK_STREAM
            info = self.pool.getaddrinfo(self.address[0], self.address[1], 0, stream)[0]
            self.sock = self.pool.socket(info[0], stream)
            self.sock.settimeout(self.timeout)
            self.sock.connect(info[-1])
        return self

    def close(self):
        """Close the socket (if open)."""
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    def reconnect(self):
        """Close and connect again. Returns self."""
        self.close()
        return self.open()

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    def settimeout(self, seconds):
        """Set the socket timeout, in seconds."""
        self.timeout = seconds
        if self.sock is not None:
            self.sock.settimeout(seconds)

    def send(self, buf):
        """Send some of buf; returns the count taken (at least 1).

        CircuitPython's espressif sockets are non-blocking and their send() ignores
        settimeout(): once lwIP's send buffer (5760 bytes) is full, because the printer
        has stopped reading (an inkjet warming up or printing), it raises
        OSError(EAGAIN) at once. That just means "printer busy", so wait and retry until
        nothing has been taken for ``timeout`` seconds, then raise OSError(ETIMEDOUT)."""
        end = None
        while True:
            try:
                return self.sock.send(buf)
            except OSError as e:
                if (e.args[0] if e.args else None) != EAGAIN:
                    raise
            self.send_waits += 1
            now = time.monotonic()
            if end is None:
                end = now + (self.timeout if self.timeout is not None else 1e9)
            elif now > end:
                raise OSError(ETIMEDOUT, "send timed out")
            time.sleep(0.005)

    def recv_into(self, buf):
        """Read into ``buf``. Returns the count; 0 once the printer has closed the
        connection."""
        return self.sock.recv_into(buf)
