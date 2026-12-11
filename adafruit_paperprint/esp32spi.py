# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.esp32spi`
================================================================================

TCP connection through an ESP32 co-processor running nina-fw (AirLift), for IPP or port 9100.

Takes an ``adafruit_esp32spi.ESP_SPIcontrol``. On boards where CircuitPython itself manages
the ESP32, build it with no pins: ``ESP_SPIcontrol()``.

Why not the library's ``Socket``: its ``send()`` makes one SPI command per 64 bytes, adds a
"data sent" command (a no-op in nina-fw) and a ``gc.collect()`` per call, and its
``recv_into()`` asks for the available count before every read. This class sends and reads
up to ``MAX_IO`` bytes per command.

Reads wait until the count of waiting bytes has settled (``SETTLE_S``) and then ask for that many.

nina-fw's TCP write doesn't block: it takes what fits in the lwIP send buffer and reports
how much. ``send()`` therefore retries until something is taken or the timeout passes, and
returns the count, like a normal socket send.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import struct
import time

# nina-fw commands (same values as adafruit_esp32spi and CircuitPython's _airlift).
_START_CLIENT_TCP = 0x2D
_STOP_CLIENT_TCP = 0x2E
_GET_CLIENT_STATE_TCP = 0x2F
_AVAIL_DATA_TCP = 0x2B
_GET_SOCKET = 0x3F
_SEND_DATA_TCP = 0x44
_GET_DATABUF_TCP = 0x45
_TCP_MODE = 0
_NO_SOCKET = 255
_ESTABLISHED = 4
_CLOSED_STATES = (0, 1, 5, 6, 7, 8, 9, 10)  # CLOSED, LISTEN, FIN_WAIT_*, CLOSE_WAIT, ... TIME_WAIT

ETIMEDOUT = 110


def _ip_bytes(esp, host):
    """IPv4 address as 4 bytes. A dotted quad is parsed here; a name is looked up on the ESP32."""
    if isinstance(host, (bytes, bytearray)) and len(host) == 4:
        return bytes(host)
    parts = host.split(".")
    if len(parts) == 4:
        try:
            return bytes([int(p) for p in parts])
        except ValueError:
            pass
    return bytes(esp.get_host_by_name(host))


class EspSpiConnection:
    """One TCP connection on an ESP32 co-processor.

    host: IP address (preferred) or a name the ESP32 can resolve (``.local`` works with nina-fw).
    MAX_IO: bytes per SEND/GET_DATABUF command. The core limits a send to 4083 and a read to
    4086 bytes; the library caps reads at 4000. 4000 stays under all of them.
    """

    MAX_IO = 4000
    SETTLE_S = 0.03  # the waiting-byte count must hold this long before a read (0: read at once)
    # http.post() sizes its chunks from this, so one HTTP chunk (with its "fa0\\r\\n" head and
    # "\\r\\n" tail) is exactly one SPI command.
    send_size = MAX_IO
    recv_size = MAX_IO  # http.read_response() reads this much per call

    def __init__(self, esp, host, port=631, timeout=30, connect_timeout=10):
        self.esp = esp
        self.host = host if port == 80 else f"{host}:{port}"
        self.address = (host, port)
        self.timeout = timeout
        self.connect_timeout = connect_timeout
        self.num = None
        self._sock = bytearray(1)
        self._len = bytearray(2)
        self.bytes_sent = 0
        self.send_waits = 0  # how many times nina-fw took nothing (send buffer full)

    def _cmd(self, cmd, params=None, **kw):
        return self.esp._send_command_get_response(cmd, params, **kw)

    def _state(self):
        return self._cmd(_GET_CLIENT_STATE_TCP, (self._sock,))[0][0]

    def open(self):
        """Connect (if not connected yet) and return self."""
        if self.num is not None:
            return self
        ip = _ip_bytes(self.esp, self.address[0])
        num = self._cmd(_GET_SOCKET)[0][0]
        if num == _NO_SOCKET:
            raise OSError("no free socket on the ESP32")
        self.num = num
        self._sock[0] = num
        resp = self._cmd(
            _START_CLIENT_TCP, (ip, struct.pack(">H", self.address[1]), self._sock, (_TCP_MODE,))
        )
        if resp[0][0] != 1:
            self.num = None
            raise ConnectionError(f"could not start a connection to {self.address}")
        end = time.monotonic() + self.connect_timeout
        while True:
            state = self._state()
            if state == _ESTABLISHED:
                return self
            if time.monotonic() > end:
                self.close()
                raise OSError(ETIMEDOUT, f"connect to {self.address} timed out (state {state})")
            time.sleep(0.01)

    def close(self):
        """Close the connection (if open)."""
        if self.num is not None:
            try:
                self._cmd(_STOP_CLIENT_TCP, (self._sock,))
            finally:
                self.num = None

    def reconnect(self):
        """Close and connect again. Returns self."""
        self.close()
        return self.open()

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    @property
    def connected(self):
        """True if the connection is open and established."""
        return self.num is not None and self._state() == _ESTABLISHED

    def settimeout(self, seconds):
        """Set the send and receive timeout, in seconds (None: wait forever)."""
        self.timeout = seconds

    def send(self, buf):
        """Send up to MAX_IO bytes of buf. Returns how many nina-fw took (at least 1).
        Raises OSError(ETIMEDOUT) if it takes nothing for ``timeout`` s, or ConnectionError
        if the connection has closed."""
        mv = memoryview(buf)
        if len(mv) > self.MAX_IO:
            mv = mv[: self.MAX_IO]
        end = None
        while True:
            r = self._cmd(_SEND_DATA_TCP, (self._sock, mv), sent_param_len_16=True)[0]
            n = r[0] | (r[1] << 8) if len(r) > 1 else r[0]
            if n:
                self.bytes_sent += n
                return n
            # Nothing taken: the lwIP send buffer is full, or the connection is gone.
            self.send_waits += 1
            if self._state() in _CLOSED_STATES:
                raise ConnectionError("connection closed by the printer")
            if end is None:
                end = time.monotonic() + (self.timeout if self.timeout is not None else 1e9)
            elif time.monotonic() > end:
                raise OSError(ETIMEDOUT, "send timed out")
            time.sleep(0.002)

    def _available(self):
        r = self._cmd(_AVAIL_DATA_TCP, (self._sock,))[0]
        return r[0] | (r[1] << 8) if len(r) > 1 else r[0]

    def recv_into(self, buf, nbytes=0):
        """Read what has arrived, up to len(buf) (and MAX_IO) bytes. Waits up to ``timeout`` s
        for the first byte. Returns 0 once the connection is closed and drained."""
        want = nbytes or len(buf)
        want = min(want, self.MAX_IO)
        end = None
        if self.SETTLE_S:
            avail = self._available()
            while not avail:  # wait for the first byte
                if self._state() in _CLOSED_STATES:
                    return 0
                if end is None:
                    end = time.monotonic() + (self.timeout if self.timeout is not None else 1e9)
                elif time.monotonic() > end:
                    raise OSError(ETIMEDOUT, "recv timed out")
                time.sleep(0.002)
                avail = self._available()
            while True:  # then until no more is arriving
                time.sleep(self.SETTLE_S)
                now = self._available()
                if now == avail or now >= want:
                    break
                avail = now
            want = min(want, max(avail, now))
        self._len[0] = want & 0xFF
        self._len[1] = want >> 8
        while True:
            data = self._cmd(
                _GET_DATABUF_TCP,
                (self._sock, self._len),
                sent_param_len_16=True,
                recv_param_len_16=True,
            )[0]
            n = len(data)
            if n:
                buf[:n] = data
                return n
            if self._state() in _CLOSED_STATES:
                return 0
            if end is None:
                end = time.monotonic() + (self.timeout if self.timeout is not None else 1e9)
            elif time.monotonic() > end:
                raise OSError(ETIMEDOUT, "recv timed out")
            time.sleep(0.002)
