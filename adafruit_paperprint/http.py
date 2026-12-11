# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.http`
================================================================================

Minimal HTTP/1.1 POST client for IPP, over any connection object with
``send(buf) -> n``, ``recv_into(buf) -> n`` (0 = closed) and ``settimeout(s)``.

Request bodies are an iterable of bytes-like parts. With a known ``length`` the
body goes out with Content-Length; otherwise it is sent chunked (RFC 8010 says
IPP servers MUST accept chunked requests). Writes are coalesced into
``chunk_size`` pieces so a USB transport sees few, mid-sized transfers.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import time

_TIMEOUT_NAMES = ("timeout", "TimeoutError", "USBTimeoutError")
_TIMEOUT_ARGS = (110, 116, "timed out")  # ETIMEDOUT values, or the message


class HttpError(Exception):
    """An HTTP-level failure: a bad or cut-off response, a timeout, or a length mismatch."""


def _send_all(conn, mv):
    while len(mv):
        n = conn.send(mv)
        if n is None:  # some sockets return None for a full send
            return
        if n <= 0:
            raise HttpError("connection closed while sending")
        mv = mv[n:]


class _BodyWriter:
    """Coalesces body parts into one buffer; sends raw or as HTTP chunks.

    The request head (prefix) goes out in the same write as the first chunk, and the
    terminating "0\\r\\n\\r\\n" in the same write as the last one. A small request is then
    a single write.
    """

    HEAD = 8  # room for "ffff\r\n" in front of the data
    TAIL = 7  # "\r\n" after the data, then "0\r\n\r\n"

    def __init__(self, conn, chunked, size, progress=None, prefix=b""):
        self.conn = conn
        self.chunked = chunked
        self.size = size
        if len(prefix) > size // 2:  # too big to share the first write
            _send_all(conn, memoryview(prefix))
            prefix = b""
        self.prefix = prefix
        self.data = len(prefix) + self.HEAD  # where chunk data starts in buf
        self.cap = size - len(prefix)  # the first write carries the prefix
        self.buf = bytearray(self.data + size + self.TAIL)
        self.mv = memoryview(self.buf)
        self.fill = 0
        self.sent = 0
        self.progress = progress

    def write(self, data):
        mv = memoryview(data)
        while mv:
            k = self.cap - self.fill
            k = min(k, len(mv))
            h = self.data + self.fill
            self.mv[h : h + k] = mv[:k]
            self.fill += k
            mv = mv[k:]
            if self.fill == self.cap:
                self.flush()

    def flush(self, last=False):
        n = self.fill
        start = end = self.data
        if n:
            end = self.data + n
            if self.chunked:
                head = b"%x\r\n" % n
                start -= len(head)
                self.mv[start : self.data] = head
                self.mv[end : end + 2] = b"\r\n"
                end += 2
        if last and self.chunked:
            self.mv[end : end + 5] = b"0\r\n\r\n"
            end += 5
        if self.prefix:
            k = len(self.prefix)
            self.mv[start - k : start] = self.prefix
            start -= k
            self.prefix = b""
        if end > start:
            _send_all(self.conn, self.mv[start:end])
        self.sent += n
        self.fill = 0
        self.cap = self.size
        if n and self.progress:
            self.progress(self.sent)

    def finish(self):
        self.flush(last=True)


def post(  # noqa: PLR0913, PLR0917
    conn,
    path,
    host,
    parts,
    content_type="application/ipp",
    length=None,
    chunk_size=None,
    progress=None,
    extra_headers=None,
):
    """Send a POST request. parts: iterable of bytes-like. length: total body
    length for Content-Length, or None for chunked. Returns body bytes sent.

    chunk_size defaults to 4096, or to ``conn.send_size - 8`` when the connection has a
    preferred write size (one chunk with its framing is then one write)."""
    if chunk_size is None:
        send_size = getattr(conn, "send_size", None)
        chunk_size = send_size - 8 if send_size else 4096
    head = f"POST {path} HTTP/1.1\r\nHost: {host}\r\nContent-Type: {content_type}\r\n"
    if length is None:
        head += "Transfer-Encoding: chunked\r\n"
    else:
        head += f"Content-Length: {length}\r\n"
    if extra_headers:
        for k in extra_headers:
            head += f"{k}: {extra_headers[k]}\r\n"
    head += "\r\n"
    w = _BodyWriter(conn, length is None, chunk_size, progress, head.encode())
    for part in parts:
        w.write(part)
    w.finish()
    if length is not None and w.sent != length:
        raise HttpError(f"body was {w.sent} bytes, Content-Length said {length}")
    return w.sent


class _Reader:
    def __init__(self, conn, deadline):
        self.conn = conn
        self.deadline = deadline
        self.buf = bytearray(getattr(conn, "recv_size", 512))
        self.pending = b""

    def _fill(self):
        while True:
            left = self.deadline - time.monotonic()
            if left <= 0:
                raise HttpError("timed out reading response")
            self.conn.settimeout(min(left, 5))
            try:
                n = self.conn.recv_into(self.buf)
            except OSError as e:
                if _is_timeout(e):
                    continue
                raise
            if not n:
                if getattr(self.conn, "zero_length_ok", False):
                    continue  # USB zero-length packet, not a close
                raise HttpError("connection closed mid-response")
            self.pending += bytes(self.buf[:n])
            return

    def line(self):
        while True:
            k = self.pending.find(b"\r\n")
            if k >= 0:
                out = self.pending[:k]
                self.pending = self.pending[k + 2 :]
                return out
            self._fill()

    def exact(self, n):
        parts = []
        while n:
            if not self.pending:
                self._fill()
            take = self.pending[:n]
            self.pending = self.pending[len(take) :]
            parts.append(take)
            n -= len(take)
        return b"".join(parts)


def _is_timeout(e):
    if e.__class__.__name__ in _TIMEOUT_NAMES:
        return True
    return bool(e.args) and e.args[0] in _TIMEOUT_ARGS


def read_response(conn, timeout=30):
    """Read one full HTTP response. Returns (status_code, headers dict with
    lower-case names, body bytes). Always consumes the whole body, which IPP-USB
    requires before the interface is used again."""
    r = _Reader(conn, time.monotonic() + timeout)
    while True:
        status_line = r.line()
        parts = status_line.split(None, 2)
        if len(parts) < 2 or not parts[0].startswith(b"HTTP/"):
            raise HttpError(f"bad status line {status_line!r}")
        code = int(parts[1])
        headers = {}
        while True:
            line = r.line()
            if not line:
                break
            k, _, v = line.partition(b":")
            headers[str(k.strip(), "ascii").lower()] = str(v.strip(), "utf-8")
        if code != 100:  # skip "100 Continue"
            break
    if headers.get("transfer-encoding", "").lower() == "chunked":
        body = []
        while True:
            size = int(r.line().split(b";")[0], 16)
            if size == 0:
                while r.line():  # trailers, until the blank line
                    pass
                break
            body.append(r.exact(size))
            r.exact(2)
        data = b"".join(body)
    elif "content-length" in headers:
        data = r.exact(int(headers["content-length"]))
    else:
        raise HttpError("response has neither Content-Length nor chunked body")
    if r.pending:
        raise HttpError(f"{len(r.pending)} unexpected bytes after the response")
    return code, headers, data
