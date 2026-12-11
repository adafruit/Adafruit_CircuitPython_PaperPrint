# SPDX-FileCopyrightText: Copyright (c) 2026 Tim Cocks for Adafruit Industries
#
# SPDX-License-Identifier: MIT
"""
`adafruit_paperprint.printer`
================================================================================

IPP printer facade: attributes, Print-Job with a streamed document, job polling.

* Author(s): Tim Cocks
"""

__version__ = "0.0.0+auto.0"
__repo__ = "https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint.git"

import time

from . import http, ipp

DEFAULT_ATTRS = (
    "printer-state",
    "printer-state-reasons",
    "printer-state-message",
    "printer-make-and-model",
    "document-format-supported",
    "urf-supported",
    "media-ready",
    "print-color-mode-supported",
    "printer-alert-description",
)
JOB_ATTRS = (
    "job-state",
    "job-state-reasons",
    "job-state-message",
    "job-impressions-completed",
    "job-media-sheets-completed",
)


class IppPrinter:
    """An IPP printer reached over one connection (TcpConnection or IppUsbConnection).

    The connection is opened on first use and reused for every request
    (HTTP keep-alive). If the printer answers ``Connection: close`` and the
    connection can ``reconnect()``, it does so before the next request.
    """

    def __init__(self, conn, path="/ipp/print", uri=None, user="circuitpython", timeout=30):
        self.conn = conn
        self.path = path
        self.uri = uri or f"ipp://{conn.host}{path}"
        self.user = user
        self.timeout = timeout
        self._request_id = 0
        self._must_reconnect = False
        self.last_headers = None

    def request(self, req, document=None, length=None, progress=None, timeout=None):
        """Send an ipp.Request (plus optional document parts) and return the Response.

        document: iterable of bytes-like parts, sent after the IPP message.
        length: total document length for Content-Length, or None for chunked.
        """
        self._request_id += 1
        req.request_id = self._request_id
        body = req.encode()
        if self._must_reconnect:
            self.conn.reconnect()
            self._must_reconnect = False
        else:
            self.conn.open()
        # read_response() leaves the timeout at <= 5 s. The send needs the whole request timeout:
        # an inkjet can stop reading for many seconds mid-document.
        self.conn.settimeout(timeout or self.timeout)

        def parts():
            yield body
            if document is not None:
                yield from document

        total = None if length is None else len(body) + length
        http.post(self.conn, self.path, self.conn.host, parts(), length=total, progress=progress)
        code, headers, data = http.read_response(self.conn, timeout or self.timeout)
        self.last_headers = headers
        if headers.get("connection", "").lower() == "close" and hasattr(self.conn, "reconnect"):
            self._must_reconnect = True
        if code != 200:
            raise http.HttpError(f"HTTP {code}")
        resp = ipp.Response(data)
        if resp.request_id != req.request_id:
            raise http.HttpError(
                f"request-id mismatch: sent {req.request_id} got {resp.request_id}"
            )
        return resp

    def _req(self, op):
        return ipp.Request(op, self.uri, user=self.user)

    def get_attributes(self, requested=DEFAULT_ATTRS):
        """Get-Printer-Attributes. Returns a dict name -> list of values."""
        req = self._req(ipp.GET_PRINTER_ATTRIBUTES)
        req.add(ipp.OPERATION, ipp.KEYWORD, "requested-attributes", list(requested))
        resp = self.request(req)
        resp.raise_for_status()
        return resp.printer

    def _job_request(self, op, document_format, job_name, job_attrs):
        req = self._req(op)
        req.add(ipp.OPERATION, ipp.NAME, "job-name", job_name)
        req.add(ipp.OPERATION, ipp.MIME, "document-format", document_format)
        for name in job_attrs:
            tag, value = job_attrs[name]
            req.add(ipp.JOB, tag, name, value)
        return req

    @staticmethod
    def job_attributes_for(
        media="na_letter_8.5x11in",
        color_mode="monochrome",
        quality=None,
        sides="one-sided",
        copies=1,
    ):
        """Common job template attributes as {name: (tag, value)}."""
        a = {
            "media": (ipp.KEYWORD, media),
            "print-color-mode": (ipp.KEYWORD, color_mode),
            "sides": (ipp.KEYWORD, sides),
        }
        if quality:
            a["print-quality"] = (ipp.ENUM, quality)
        if copies != 1:
            a["copies"] = (ipp.INTEGER, copies)
        return a

    def validate(self, document_format="image/urf", job_attrs=None):
        """Validate-Job: ask whether the printer would take a job in this format with
        these attributes. Prints nothing. Returns the
        `ipp.Response <adafruit_paperprint.ipp.Response>`."""
        req = self._job_request(
            ipp.VALIDATE_JOB, document_format, "validate", job_attrs or self.job_attributes_for()
        )
        return self.request(req)

    def print_job(  # noqa: PLR0913, PLR0917
        self,
        document,
        document_format="image/urf",
        job_name="adafruit_paperprint",
        job_attrs=None,
        length=None,
        progress=None,
        timeout=120,
    ):
        """Print-Job. document: iterable of bytes-like parts (e.g. urf_stream()).
        Returns the job attributes dict (job-id, job-state, ...). Raises IppError."""
        req = self._job_request(
            ipp.PRINT_JOB, document_format, job_name, job_attrs or self.job_attributes_for()
        )
        resp = self.request(req, document, length=length, progress=progress, timeout=timeout)
        resp.raise_for_status()
        return resp.job

    def job(self, job_id, requested=JOB_ATTRS):
        """Get-Job-Attributes. Returns a dict name -> list of values. Raises IppError."""
        req = self._req(ipp.GET_JOB_ATTRIBUTES)
        req.add(ipp.OPERATION, ipp.INTEGER, "job-id", job_id)
        req.add(ipp.OPERATION, ipp.KEYWORD, "requested-attributes", list(requested))
        resp = self.request(req)
        resp.raise_for_status()
        return resp.job

    def cancel(self, job_id):
        """Cancel-Job. Returns the `ipp.Response <adafruit_paperprint.ipp.Response>`."""
        req = self._req(ipp.CANCEL_JOB)
        req.add(ipp.OPERATION, ipp.INTEGER, "job-id", job_id)
        return self.request(req)

    def wait(self, job_id, timeout=180, poll=2, callback=None):
        """Poll Get-Job-Attributes until the job is completed, canceled or aborted.
        Returns the last job attributes dict."""
        end = time.monotonic() + timeout
        while True:
            attrs = self.job(job_id)
            if callback:
                callback(attrs)
            state = attrs.get("job-state", [0])[0]
            if state >= 7 or time.monotonic() > end:
                return attrs
            time.sleep(poll)
