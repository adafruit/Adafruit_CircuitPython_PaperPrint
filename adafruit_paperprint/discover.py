# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.discover`
================================================================================

Find IPP printers on the local network with a one-shot mDNS (DNS-SD) query.

Works where there is no mDNS *browse* API, e.g. an AirLift / nina-fw ESP32, which only
resolves ``.local`` names. The query asks for ``_ipp._tcp.local`` PTR records with the
"unicast response" bit set and goes out from an ordinary UDP port to
224.0.0.251:5353. RFC 6762 5.1 / 6.7: a responder answers such a "one-shot" query directly
to the sender's address and port, so the board doesn't have to join the multicast group or
share port 5353 with the ESP32's own mDNS.

.. code-block:: python

    from adafruit_paperprint import discover
    printers = discover.find_printers(discover.SocketUdp())          # CPython
    printers = discover.find_printers(discover.SocketUdp(pool))      # socketpool boards
    printers = discover.find_printers(discover.EspSpiUdp(esp))       # AirLift (adafruit_esp32spi)

Each result is a dict: ``name`` (the TXT ``ty``, else the instance name), ``ip``, ``port``,
``path`` (``"/" + rp``), ``urf`` (``image/urf`` in TXT ``pdl``), ``host`` (``BRW....local``),
``instance`` and ``txt`` (all TXT keys, lower case). Use it to let a person *choose* a printer,
then keep its IP: never print to whichever answered first.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import time

MDNS_ADDR = "224.0.0.251"
MDNS_PORT = 5353
IPP_SERVICE = "_ipp._tcp.local"

TYPE_A = 1
TYPE_PTR = 12
TYPE_TXT = 16
TYPE_SRV = 33
CLASS_IN = 1
_QU = 0x8000  # question class top bit: unicast response wanted


class DnsError(ValueError):
    """A DNS message too damaged to read."""


def _labels(name):
    return tuple(name.rstrip(".").split(".")) if isinstance(name, str) else tuple(name)


def _key(labels):
    return tuple(label.lower() for label in labels)


def _text(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        return "".join(chr(b) if 32 <= b < 127 else "?" for b in raw)


# -- encode -------------------------------------------------------------------------------


def _encode_name(labels):
    out = bytearray()
    for label in labels:
        raw = label.encode("utf-8")
        if not 0 < len(raw) < 64:
            raise DnsError(f"bad label {label!r}")
        out.append(len(raw))
        out += raw
    out.append(0)
    return out


def query_packet(questions, qid=0, unicast=True):
    """A DNS query. ``questions``: ``(name, type)`` pairs; name a str or label tuple."""
    out = bytearray(12)
    out[0], out[1] = qid >> 8 & 0xFF, qid & 0xFF
    n = len(questions)
    out[4], out[5] = n >> 8, n & 0xFF
    qclass = CLASS_IN | (_QU if unicast else 0)
    for name, qtype in questions:
        out += _encode_name(_labels(name))
        out += bytes((qtype >> 8, qtype & 0xFF, qclass >> 8, qclass & 0xFF))
    return bytes(out)


# -- decode -------------------------------------------------------------------------------


def _read_name(data, i):
    """``(labels, next offset)`` for the name at ``i`` (with compression pointers)."""
    labels = []
    end = None
    jumps = 0
    while True:
        if i >= len(data):
            raise DnsError("name runs past the end")
        n = data[i]
        if n == 0:
            i += 1
            break
        if n & 0xC0 == 0xC0:
            if i + 1 >= len(data):
                raise DnsError("cut pointer")
            if end is None:
                end = i + 2
            i = (n & 0x3F) << 8 | data[i + 1]
            jumps += 1
            if jumps > 32:
                raise DnsError("pointer loop")
            continue
        if n & 0xC0:
            raise DnsError("bad label type")
        if i + 1 + n > len(data):
            raise DnsError("label runs past the end")
        labels.append(_text(data[i + 1 : i + 1 + n]))
        i += 1 + n
    return tuple(labels), (end if end is not None else i)


def _u16(data, i):
    return data[i] << 8 | data[i + 1]


def _txt(rdata):
    out = {}
    i = 0
    while i < len(rdata):
        n = rdata[i]
        item = _text(rdata[i + 1 : i + 1 + n])
        i += 1 + n
        if not item:
            continue
        key, _, value = item.partition("=")
        out.setdefault(key.lower(), value)
    return out


def parse_packet(data):
    """The answer, authority and additional records of a DNS message, as
    ``(name labels, type, value)``: PTR -> labels, SRV -> ``(port, target labels)``,
    TXT -> dict, A -> ``"a.b.c.d"``; other types are skipped. A message cut short (e.g. at a
    1460-byte UDP buffer) gives the records that were complete."""
    if len(data) < 12:
        raise DnsError("short message")
    if not data[2] & 0x80:
        return []  # a query (another host's), not a response
    qd = _u16(data, 4)
    rr = _u16(data, 6) + _u16(data, 8) + _u16(data, 10)
    i = 12
    records = []
    try:
        for _ in range(qd):
            _, i = _read_name(data, i)
            i += 4
        for _ in range(rr):
            name, i = _read_name(data, i)
            if i + 10 > len(data):
                break
            rtype = _u16(data, i)
            rdlen = _u16(data, i + 8)
            start = i + 10
            i = start + rdlen
            if i > len(data):
                break
            if rtype == TYPE_PTR:
                records.append((name, rtype, _read_name(data, start)[0]))
            elif rtype == TYPE_SRV and rdlen >= 7:
                records.append(
                    (name, rtype, (_u16(data, start + 4), _read_name(data, start + 6)[0]))
                )
            elif rtype == TYPE_TXT:
                records.append((name, rtype, _txt(data[start:i])))
            elif rtype == TYPE_A and rdlen == 4:
                records.append((name, rtype, ".".join(str(b) for b in data[start : start + 4])))
    except DnsError:
        pass  # keep what was read before the damage
    return records


# -- collect ------------------------------------------------------------------------------


class Results:
    """Records from any number of responses, merged into printers."""

    def __init__(self, service=IPP_SERVICE):
        self.service = _key(_labels(service))
        self.instances = {}  # key -> labels, in the order first seen
        self.srv = {}
        self.txt = {}
        self.addr = {}  # host key -> IP
        self.source = {}  # instance key -> IP the record came from (if no A record)

    def add(self, data, source_ip=None):
        """Add one response; returns how many records it had."""
        records = parse_packet(data)
        for name, rtype, value in records:
            key = _key(name)
            if rtype == TYPE_PTR and key == self.service:
                k = _key(value)
                self.instances.setdefault(k, value)
                if source_ip:
                    self.source.setdefault(k, source_ip)
            elif rtype == TYPE_SRV and key[-len(self.service) :] == self.service:
                self.instances.setdefault(key, name)
                self.srv[key] = value
                if source_ip:
                    self.source.setdefault(key, source_ip)
            elif rtype == TYPE_TXT:
                self.txt[key] = value
            elif rtype == TYPE_A:
                self.addr[key] = value
        return len(records)

    def missing(self):
        """Follow-up questions for what the responses left out (SRV/TXT, host address)."""
        out = []
        for key, labels in self.instances.items():
            if key not in self.srv:
                out.append((labels, TYPE_SRV))
            if key not in self.txt:
                out.append((labels, TYPE_TXT))
            srv = self.srv.get(key)
            if srv and _key(srv[1]) not in self.addr and key not in self.source:
                out.append((srv[1], TYPE_A))
        return out

    def printers(self):
        """The printers found so far, as dicts (see the module notes), sorted by name, then IP.
        Instances with no known address are left out."""
        out = []
        for key, labels in self.instances.items():
            txt = self.txt.get(key, {})
            port, target = self.srv.get(key, (631, ()))
            ip = self.addr.get(_key(target)) or self.source.get(key)
            if ip is None:
                continue
            instance = labels[0] if labels else ""
            pdl = [p.strip().lower() for p in txt.get("pdl", "").split(",")]
            out.append(
                {
                    "name": txt.get("ty") or instance,
                    "ip": ip,
                    "port": port,
                    "path": "/" + txt.get("rp", "ipp/print").lstrip("/"),
                    "urf": "image/urf" in pdl,
                    "host": ".".join(target),
                    "instance": instance,
                    "txt": txt,
                }
            )
        out.sort(key=lambda p: (p["name"].lower(), p["ip"]))
        return out


def find_printers(udp, timeout=3.0, service=IPP_SERVICE, resend=1.0):
    """Ask for ``service`` and collect answers for ``timeout`` seconds. The question goes out
    again every ``resend`` seconds (a sleeping printer can miss the first), with follow-up
    questions for any SRV/TXT/A records the answers left out. ``udp``: an object with
    ``send(bytes)``, ``recv(timeout) -> (bytes, source ip) or None`` and ``close()``.
    Closes ``udp``. Returns :meth:`Results.printers`."""
    results = Results(service)
    try:
        t_end = time.monotonic() + timeout
        t_send = 0
        qid = 0
        while True:
            now = time.monotonic()
            if now >= t_end:
                break
            if now >= t_send:
                questions = [(service, TYPE_PTR)] + results.missing()
                udp.send(query_packet(questions[:20], qid))
                qid += 1
                t_send = now + resend
            got = udp.recv(min(t_end, t_send) - now)
            if got is not None:
                try:
                    results.add(got[0], got[1])
                except DnsError:
                    pass  # not DNS, or too damaged to use
    finally:
        udp.close()
    return results.printers()


# -- transports ---------------------------------------------------------------------------


class SocketUdp:
    """UDP through CPython's ``socket`` module (default) or a CircuitPython ``socketpool``."""

    def __init__(self, pool=None, bufsize=1500):
        if pool is None:
            import socket as pool  # noqa: PLC0415
        self.sock = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
        try:
            self.sock.bind(("0.0.0.0", 0))
        except (AttributeError, OSError):
            pass  # sendto binds an ephemeral port by itself
        self.buf = bytearray(bufsize)

    def send(self, data):
        """Send one datagram to the mDNS group address."""
        self.sock.sendto(data, (MDNS_ADDR, MDNS_PORT))

    def recv(self, timeout):
        """One datagram as ``(bytes, source ip)``, or None after ``timeout`` seconds."""
        self.sock.settimeout(max(0.01, timeout))
        try:
            n, addr = self.sock.recvfrom_into(self.buf)
        except OSError:  # timeout (socket.timeout is an OSError)
            return None
        return bytes(self.buf[:n]), addr[0]

    def close(self):
        """Close the socket."""
        self.sock.close()


class EspSpiUdp:
    """UDP through an AirLift ESP32 running nina-fw (``adafruit_esp32spi.ESP_SPIcontrol``).

    nina-fw keeps one received datagram per socket (up to 1460 bytes) and takes the next one
    in only after it has been read out, so each datagram is read whole with one command.
    """

    def __init__(self, esp, poll=0.05):
        self.esp = esp
        self.poll = poll
        self.sock = esp.get_socket()
        ip = bytes(int(p) for p in MDNS_ADDR.split("."))
        try:
            # sets the destination and creates the ESP32-side socket (unbound until sent)
            esp.socket_open(self.sock, ip, MDNS_PORT, esp.UDP_MODE)
        except Exception:
            esp.socket_close(self.sock)
            raise

    def send(self, data):
        """Send one datagram to the mDNS group address."""
        self.esp.socket_write(self.sock, data, self.esp.UDP_MODE)

    def recv(self, timeout):
        """One datagram as ``(bytes, source ip)``, or None after ``timeout`` seconds."""
        t_end = time.monotonic() + timeout
        while True:
            n = self.esp.socket_available(self.sock)
            if n:
                # the sender first: reading the last byte lets the ESP32 take the next datagram
                ip = ".".join(str(b) for b in self.esp.get_remote_data(self.sock)["ip_addr"])
                return self.esp.socket_read(self.sock, n), ip
            if time.monotonic() >= t_end:
                return None
            time.sleep(self.poll)

    def close(self):
        """Close the ESP32 socket."""
        self.esp.socket_close(self.sock)
