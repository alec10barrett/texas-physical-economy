"""Fault injection for live lookups.

Every call made with `requests` goes through HTTPAdapter.send, so patching
that one method lets a test make ONE service misbehave while everything else
reaches the real network:

    with faults.cut("hazards.fema.gov", "timeout"):
        evaluate_site(...)

Modes:
  timeout      ConnectTimeout, then ReadTimeout on alternate calls
  refused      ConnectionError
  http500      HTTP 500 with an HTML body
  arcgis_error HTTP 200 with {"error": {"code": 500, "message": ...}}
  maintenance  HTTP 200 with an HTML "down for maintenance" page (not JSON)
  empty        HTTP 200 with a valid-looking empty ArcGIS answer
  garbage      HTTP 200 with valid JSON that isn't the expected shape ({})

`path` limits a fault to URLs whose path starts with that prefix (several
services share services.arcgis.com). time.sleep is made near-instant while a
fault is active so retry back-off doesn't slow the tests.
"""

import json
import threading
import time
from contextlib import contextmanager
from unittest import mock
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

MODES = ("timeout", "refused", "http500", "arcgis_error", "maintenance",
         "empty", "garbage")
# Ways a broken service answers. "empty" is the documented limitation: a
# valid-looking empty answer can't be told apart from "nothing here".
BROKEN_MODES = ("timeout", "refused", "http500", "arcgis_error",
                "maintenance", "garbage")

MAINTENANCE_HTML = (b"<html><head><title>Down for maintenance</title></head>"
                    b"<body><h1>Service temporarily unavailable</h1>"
                    b"<p>Please try again later.</p></body></html>")


class Fault:
    def __init__(self, host, mode, path=None):
        if mode not in MODES:
            raise ValueError(f"unknown fault mode {mode!r}")
        self.host, self.mode, self.path = host.lower(), mode, path
        self.hits = 0
        self._lock = threading.Lock()

    def matches(self, url):
        parts = urlparse(url)
        if (parts.hostname or "").lower() != self.host:
            return False
        return not self.path or parts.path.lower().startswith(
            self.path.lower())

    def respond(self, request):
        with self._lock:
            self.hits += 1
            n = self.hits
        if self.mode == "timeout":
            raise (requests.exceptions.ConnectTimeout if n % 2
                   else requests.exceptions.ReadTimeout)(
                "injected timeout", request=request)
        if self.mode == "refused":
            raise requests.exceptions.ConnectionError(
                "injected connection refused", request=request)
        response = requests.Response()
        response.url = request.url
        response.request = request
        response.encoding = "utf-8"
        if self.mode == "http500":
            response.status_code = 500
            response._content = (b"<html><body>500 Internal Server Error"
                                 b"</body></html>")
            response.headers["Content-Type"] = "text/html"
            return response
        response.status_code = 200
        if self.mode == "maintenance":
            response._content = MAINTENANCE_HTML
            response.headers["Content-Type"] = "text/html"
            return response
        body = {"arcgis_error": {"error": {"code": 500,
                                           "message": "Injected service "
                                                      "error",
                                           "details": []}},
                "empty": {"features": [], "count": 0},
                "garbage": {}}[self.mode]
        response._content = json.dumps(body).encode()
        response.headers["Content-Type"] = "application/json"
        return response


@contextmanager
def inject(*faults):
    """Patch requests so each Fault's matching calls misbehave. Yields the
    faults (check .hits to prove a fault was actually reached)."""
    real_send = HTTPAdapter.send
    real_sleep = time.sleep

    def send(self, request, **kwargs):
        for fault in faults:
            if fault.matches(request.url):
                return fault.respond(request)
        return real_send(self, request, **kwargs)

    with mock.patch.object(HTTPAdapter, "send", send), \
            mock.patch("time.sleep", lambda s: real_sleep(min(s, 0.01))):
        yield list(faults)


@contextmanager
def cut(host, mode, path=None):
    """One service misbehaves: `with cut("hazards.fema.gov", "timeout")`."""
    fault = Fault(host, mode, path)
    with inject(fault):
        yield fault
