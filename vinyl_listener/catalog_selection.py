"""Read-only selection monitoring on Home Assistant's internal app network."""

from copy import deepcopy
from http.client import HTTPException
import json
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


SELECTION_URL = "http://local-vinyl-catalog:8099/api/playback/selection"
MATCH_URL = "http://local-vinyl-catalog:8099/api/playback/recognition-match"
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
        self._recognized_record = None
        self._has_recognition = False

    def snapshot(self):
        with self._lock:
            if self._has_recognition:
                status = "selected" if self._recognized_record is not None else "unresolved"
                return status, deepcopy(self._recognized_record)
            return self._status, deepcopy(self._record)

    def resolve(self, artist, title, isrc=None):
        payload = {"artist": artist, "title": title}
        if isinstance(isrc, str) and isrc.strip():
            payload["isrc"] = isrc
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            MATCH_URL,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            data=body,
            method="POST",
        )
        response_valid = False
        try:
            with self._opener.open(request, timeout=REQUEST_TIMEOUT) as response:
                response_body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(response_body) > MAX_RESPONSE_BYTES:
                raise CatalogConnectionError("response too large")
            data = json.loads(response_body)
            status = data.get("status") if isinstance(data, dict) else None
            record = data.get("record") if isinstance(data, dict) else None
            if status not in ("exact", "probable", "ambiguous", "unresolved"):
                raise CatalogConnectionError("invalid response")
            if status in ("exact", "probable") and (
                not isinstance(record, dict)
                or not isinstance(record.get("copy"), dict)
                or not isinstance(record.get("discs"), list)
            ):
                raise CatalogConnectionError("invalid exact response")
            response_valid = True
            resolved = record if status in ("exact", "probable") else None
            if status == "exact":
                message = (
                    f"Catalog resolved recognition to "
                    f"{record['copy']['vinyl_id']}."
                )
            elif status == "probable":
                message = (
                    f"Catalog selected the best-supported recognition match: "
                    f"{record['copy']['vinyl_id']} (Probable)."
                )
            elif status == "ambiguous":
                message = "Catalog recognition match is ambiguous; projection unresolved."
            else:
                message = "Catalog recognition match is unresolved."
        except HTTPError as error:
            resolved, message = None, f"Catalog resolution unavailable: HTTP {error.code}."
            error.close()
        except (URLError, OSError, HTTPException):
            resolved, message = None, "Catalog resolution failed or timed out."
        except (CatalogConnectionError, ValueError, RecursionError):
            resolved, message = None, "Catalog resolution returned an invalid response."

        with self._lock:
            if response_valid:
                self._has_recognition = True
                self._recognized_record = resolved
            retained = deepcopy(self._recognized_record) if self._has_recognition else None
        self._log(message)
        if response_valid:
            return resolved
        return retained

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
            if status == "unavailable" and self._record is not None:
                record = self._record
                status = "selected"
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
