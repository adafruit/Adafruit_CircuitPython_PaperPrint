# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.ipp`
================================================================================

IPP message encoding and decoding (RFC 8010). CPython and CircuitPython.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import struct

# Operations
PRINT_JOB = 0x0002
VALIDATE_JOB = 0x0004
CREATE_JOB = 0x0005
SEND_DOCUMENT = 0x0006
CANCEL_JOB = 0x0008
GET_JOB_ATTRIBUTES = 0x0009
GET_JOBS = 0x000A
GET_PRINTER_ATTRIBUTES = 0x000B

# Delimiter (group) tags
OPERATION = 0x01
JOB = 0x02
END = 0x03
PRINTER = 0x04
UNSUPPORTED = 0x05

# Value tags
TAG_UNSUPPORTED = 0x10
TAG_UNKNOWN = 0x12
TAG_NO_VALUE = 0x13
INTEGER = 0x21
BOOLEAN = 0x22
ENUM = 0x23
OCTET_STRING = 0x30
DATETIME = 0x31
RESOLUTION = 0x32
RANGE = 0x33
BEG_COLLECTION = 0x34
TEXT_LANG = 0x35
NAME_LANG = 0x36
END_COLLECTION = 0x37
TEXT = 0x41
NAME = 0x42
KEYWORD = 0x44
URI = 0x45
URI_SCHEME = 0x46
CHARSET = 0x47
LANGUAGE = 0x48
MIME = 0x49
MEMBER_NAME = 0x4A

# Tag groups for membership tests (module constants: no tuple built per call)
_INT_TAGS = (INTEGER, ENUM)
_PAIR_TAGS = (RANGE, RESOLUTION)
_NO_VALUE_TAGS = (TAG_UNSUPPORTED, TAG_UNKNOWN, TAG_NO_VALUE)
_LANG_TAGS = (TEXT_LANG, NAME_LANG)

JOB_STATES = {
    3: "pending",
    4: "pending-held",
    5: "processing",
    6: "processing-stopped",
    7: "canceled",
    8: "aborted",
    9: "completed",
}
PRINTER_STATES = {3: "idle", 4: "processing", 5: "stopped"}


class IppError(Exception):
    """An IPP response with a non-successful status code."""

    def __init__(self, status, message=""):
        super().__init__(f"IPP status 0x{status:04x} {message}")
        self.status = status


def _encode_value(tag, value):
    if tag in _INT_TAGS:
        return struct.pack(">i", value)
    if tag == BOOLEAN:
        return b"\x01" if value else b"\x00"
    if tag == RANGE:
        return struct.pack(">ii", value[0], value[1])
    if tag == RESOLUTION:
        return struct.pack(">iib", value[0], value[1], value[2] if len(value) > 2 else 3)
    if isinstance(value, str):
        return value.encode("utf-8")
    return bytes(value)


def _attr(out, tag, name, value):
    n = name.encode() if name else b""
    v = _encode_value(tag, value)
    out.append(tag)
    out.extend(struct.pack(">H", len(n)))
    out.extend(n)
    out.extend(struct.pack(">H", len(v)))
    out.extend(v)


class Request:
    """Builds an IPP request. Groups are written in the order they are first used.

    req = Request(GET_PRINTER_ATTRIBUTES, "ipp://localhost/ipp/print")
    req.add(OPERATION, KEYWORD, "requested-attributes", ["printer-state"])
    body = req.encode()
    """

    def __init__(self, operation, printer_uri, request_id=1, user="circuitpython", version=(2, 0)):
        self.operation = operation
        self.request_id = request_id
        self.version = version
        self.groups = []  # [(group_tag, [(tag, name, [values])])]
        self.add(OPERATION, CHARSET, "attributes-charset", "utf-8")
        self.add(OPERATION, LANGUAGE, "attributes-natural-language", "en")
        self.add(OPERATION, URI, "printer-uri", printer_uri)
        if user:
            self.add(OPERATION, NAME, "requesting-user-name", user)

    def add(self, group, tag, name, values):
        """Add an attribute with one value or a list of values to ``group``. Returns self."""
        if (
            not isinstance(values, (list, tuple))
            or tag in _PAIR_TAGS
            and values
            and not isinstance(values[0], (list, tuple))
        ):
            values = [values]
        for g in self.groups:
            if g[0] == group:
                g[1].append((tag, name, values))
                return self
        self.groups.append((group, [(tag, name, values)]))
        return self

    def encode(self):
        """The encoded request (bytes)."""
        out = bytearray()
        out.extend(bytes(self.version))
        out.extend(struct.pack(">HI", self.operation, self.request_id))
        for group, attrs in self.groups:
            out.append(group)
            for tag, name, values in attrs:
                for k, v in enumerate(values):
                    _attr(out, tag, name if k == 0 else "", v)
        out.append(END)
        return bytes(out)


def _decode_value(tag, v):  # noqa: PLR0911
    if tag in _INT_TAGS and len(v) == 4:
        return struct.unpack(">i", v)[0]
    if tag == BOOLEAN:
        return bool(v and v[0])
    if tag == RESOLUTION and len(v) == 9:
        return struct.unpack(">iib", v)
    if tag == RANGE and len(v) == 8:
        return struct.unpack(">ii", v)
    if tag in _NO_VALUE_TAGS:
        return None
    if tag == DATETIME and len(v) == 11:
        year = (v[0] << 8) | v[1]
        return f"{year:04d}-{v[2]:02d}-{v[3]:02d}T{v[4]:02d}:{v[5]:02d}:{v[6]:02d}"
    if 0x40 <= tag <= 0x4A:
        return str(bytes(v), "utf-8")
    if tag in _LANG_TAGS and len(v) >= 4:
        n = (v[0] << 8) | v[1]
        m = (v[2 + n] << 8) | v[3 + n]
        return str(bytes(v[4 + n : 4 + n + m]), "utf-8")
    return bytes(v)


class Response:
    """A decoded IPP response.

    .status, .request_id, .version, .groups: list of (group_tag, dict name -> list
    of values). Collections decode to dicts of name -> list of values.
    """

    def __init__(self, data):
        if len(data) < 9:
            raise ValueError(f"short IPP response ({len(data)} bytes)")
        self.version = (data[0], data[1])
        self.status, self.request_id = struct.unpack(">HI", data[2:8])
        self.groups = []
        self._pos = 8
        self._data = memoryview(data)
        self._parse()
        self._data = None

    @property
    def ok(self):
        """True if the status is successful (below 0x0100)."""
        return self.status < 0x0100

    def group(self, tag):
        """Merged attributes of every group with this tag (dict)."""
        out = {}
        for g, attrs in self.groups:
            if g == tag:
                out.update(attrs)
        return out

    @property
    def operation(self):
        """Operation attributes: dict name -> list of values."""
        return self.group(OPERATION)

    @property
    def printer(self):
        """Printer attributes: dict name -> list of values."""
        return self.group(PRINTER)

    @property
    def job(self):
        """Job attributes: dict name -> list of values."""
        return self.group(JOB)

    @property
    def unsupported(self):
        """Unsupported attributes: dict name -> list of values."""
        return self.group(UNSUPPORTED)

    def status_message(self):
        """The ``status-message`` operation attribute, or an empty string."""
        msg = self.operation.get("status-message")
        return msg[0] if msg else ""

    def raise_for_status(self):
        """Raise `IppError` if the status is not successful."""
        if not self.ok:
            raise IppError(self.status, self.status_message())

    def _read(self):
        d = self._data
        i = self._pos
        tag = d[i]
        nl = (d[i + 1] << 8) | d[i + 2]
        name = str(bytes(d[i + 3 : i + 3 + nl]), "utf-8") if nl else ""
        j = i + 3 + nl
        vl = (d[j] << 8) | d[j + 1]
        self._pos = j + 2 + vl
        return tag, name, d[j + 2 : j + 2 + vl]

    def _collection(self):
        """Called just after a begCollection attribute. Returns a dict."""
        out = {}
        member = None
        while True:
            tag, _, v = self._read()
            if tag == END_COLLECTION:
                return out
            if tag == MEMBER_NAME:
                member = str(bytes(v), "utf-8")
                out[member] = []
                continue
            if member is None:
                raise ValueError("collection value without member name")
            out[member].append(
                self._collection() if tag == BEG_COLLECTION else _decode_value(tag, v)
            )

    def _parse(self):
        d = self._data
        attrs = None
        current = None
        while self._pos < len(d):
            tag = d[self._pos]
            if tag < 0x10:
                self._pos += 1
                if tag == END:
                    return
                attrs = {}
                self.groups.append((tag, attrs))
                current = None
                continue
            tag, name, v = self._read()
            value = self._collection() if tag == BEG_COLLECTION else _decode_value(tag, v)
            if name:
                current = [value]
                attrs[name] = current
            elif current is not None:
                current.append(value)
