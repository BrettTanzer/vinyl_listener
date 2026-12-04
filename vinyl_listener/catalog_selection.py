"""Read-only selection monitoring on Home Assistant's internal app network."""

from copy import deepcopy
from http.client import HTTPException
import json
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


SELECTION_URL = "http://local-vinyl-catalog:8099/api/playback/selection"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
POLL_SECONDS = 15
REQUEST_TIMEOUT = 3


class CatalogConnectionError(Exception):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CatalogSelectionMonitor:
    def __init__(self, api_key, log):
        if not isinstance(api_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,}", api_key):
            raise ValueError("Catalog key must be at least 32 URL-safe characters")
        self._api_key = api_key
        self._log = log
        self._opener = build_opener(ProxyHandler({}), NoRedirects())
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._status = "connecting"
        self._record = None
        self._message = None

    def snapshot(self):
        with self._lock:
            return self._status, deepcopy(self._record)

    def refresh(self):
        request = Request(
            SELECTION_URL,
            headers={"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"},
            method="GET",
        )
        try:
            with self._opener.open(request, timeout=REQUEST_TIMEOUT) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise CatalogConnectionError("response too large")
            data = json.loads(body)
            if not isinstance(data, dict) or "record" not in data:
                raise CatalogConnectionError("invalid response")
            record = data["record"]
            if record is not None and (
                not isinstance(record, dict)
                or not isinstance(record.get("copy"), dict)
                or not isinstance(record["copy"].get("vinyl_id"), str)
                or not record["copy"]["vinyl_id"]
                or not isinstance(record.get("discs"), list)
            ):
                raise CatalogConnectionError("invalid response")
            status = "selected" if record is not None else "empty"
            message = (
                "Catalog connected: a playback copy is selected."
                if record is not None else "Catalog connected: no playback copy is selected."
            )
        except HTTPError as error:
            record, status = None, "unavailable"
            message = f"Catalog unavailable: HTTP {error.code}."
            error.close()
        except (URLError, OSError, HTTPException):
            record, status = None, "unavailable"
            message = "Catalog unavailable: connection failed or timed out."
        except (CatalogConnectionError, ValueError, RecursionError):
            record, status = None, "unavailable"
            message = "Catalog unavailable: invalid or oversized response."

        with self._lock:
            changed = (status, message) != (self._status, self._message)
            self._status, self._record, self._message = status, record, message
        if changed:
            self._log(message)

    def _run(self):
        while not self._stop.is_set():
            self.refresh()
            self._stop.wait(POLL_SECONDS)

    def start(self):
        if self._thread is not None:
            raise RuntimeError("Catalog monitor is already started")
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=REQUEST_TIMEOUT + 1)
