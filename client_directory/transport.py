"""HTTPS metadata transport shared by source audits and bounded repository discovery."""

from __future__ import annotations

import http.client
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, TypeVar

from .evidence import ObservationError

T = TypeVar("T")

# Official repo/release, App Store, README and discovery-page samples on
# 2026-10-02 were <= 83,508 bytes (largest: api.github.com/repos/2dust/v2rayN/releases/latest).
# 4 MiB leaves >50x growth headroom for metadata and text, not binary downloads.
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
RESPONSE_CHUNK_BYTES = 64 * 1024
TRANSIENT_HTTP_CODES = {403, 408, 425, 429, 500, 502, 503, 504}
REQUEST_ATTEMPTS = 2


class DiscoveryBudgetExceeded(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class DiscoveryBudget:
    def __init__(self, max_requests: int, max_seconds: float):
        self.max_requests = max_requests
        self.deadline = time.monotonic() + max_seconds
        self.attempts = 0

    def remaining_seconds(self) -> float:
        return self.deadline - time.monotonic()

    def reason(self) -> str | None:
        if self.attempts >= self.max_requests:
            return "request_budget_exceeded"
        if self.remaining_seconds() <= 0:
            return "time_budget_exceeded"
        return None

    def check_deadline(self) -> float:
        remaining = self.remaining_seconds()
        if remaining <= 0:
            raise DiscoveryBudgetExceeded("time_budget_exceeded")
        return min(20.0, remaining)

    def before_attempt(self) -> float:
        if self.attempts >= self.max_requests:
            raise DiscoveryBudgetExceeded("request_budget_exceeded")
        timeout = self.check_deadline()
        self.attempts += 1
        return timeout


def _set_response_timeout(response: Any, timeout: float) -> None:
    """Best-effort tighten the underlying socket timeout for a streaming read."""
    fp = getattr(response, "fp", None)
    raw = getattr(fp, "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is not None and hasattr(sock, "settimeout"):
        sock.settimeout(timeout)


def read_response(
    response: Any,
    *,
    budget: DiscoveryBudget | None = None,
) -> bytes:
    """Bound bytes and enforce the discovery deadline across the response body."""
    # HTTPResponse normalizes framing: chunked/close-delimited lengths are None.
    # Its bounded read() can silently reach EOF before a fixed length is met.
    expected_length = getattr(response, "length", None)
    if isinstance(expected_length, int) and expected_length > MAX_RESPONSE_BYTES:
        raise OSError(f"HTTP response exceeds {MAX_RESPONSE_BYTES} byte limit")
    body = bytearray()
    try:
        while True:
            if budget is not None:
                _set_response_timeout(response, budget.check_deadline())
            chunk = response.read(min(RESPONSE_CHUNK_BYTES, MAX_RESPONSE_BYTES + 1 - len(body)))
            if budget is not None:
                budget.check_deadline()
            if not chunk:
                if expected_length is not None and len(body) < expected_length:
                    raise OSError("Incomplete HTTP response")
                return bytes(body)
            body.extend(chunk)
            if len(body) > MAX_RESPONSE_BYTES:
                raise OSError(f"HTTP response exceeds {MAX_RESPONSE_BYTES} byte limit")
    except http.client.IncompleteRead as exc:
        raise OSError("Incomplete HTTP response") from exc


def require_https_metadata_url(url: object) -> None:
    if not isinstance(url, str):
        raise ObservationError("Metadata response lacks its final HTTPS URL")
    try:
        parsed = urllib.parse.urlparse(url)
        valid = parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None and parsed.password is None
    except ValueError:
        valid = False
    if not valid:
        raise ObservationError("Metadata evidence must use HTTPS throughout redirects")


def require_https_response(request: urllib.request.Request, response: Any) -> None:
    require_https_metadata_url(getattr(response, "url", None))
    # urllib shares this redirect history between successive requests, including
    # an eventual HTTPError. A downgrade-and-return is not authenticated evidence.
    for target in getattr(request, "redirect_dict", {}):
        require_https_metadata_url(target)


class _DiscardRedirectBody:
    """Redirect bodies are not evidence; never drain a potentially unbounded stream."""

    def __init__(self, response):
        self.response = response

    def __getattr__(self, name):
        return getattr(self.response, name)

    def read(self, *args, **kwargs):
        return b""

    def close(self):
        self.response.close()


class _BudgetRedirectHandler(urllib.request.HTTPRedirectHandler):
    def http_error_302(self, request, response, code, message, headers):
        try:
            return super().http_error_302(
                request, _DiscardRedirectBody(response), code, message, headers
            )
        finally:
            response.close()

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class _RedirectBudgetProcessor(urllib.request.BaseHandler):
    """Require HTTPS and apply any shared budget before every dispatch."""
    handler_order = 1000

    def __init__(self, budget: DiscoveryBudget | None):
        self.budget = budget
        self.first = True

    def http_request(self, request):
        require_https_metadata_url(request.full_url)
        if self.budget is None:
            return request
        if self.first:
            # The outer retry loop already charged this initial attempt. Tighten
            # its timeout again after request preparation, before dispatch.
            self.first = False
            request.timeout = min(request.timeout, self.budget.check_deadline())
        else:
            request.timeout = self.budget.before_attempt()
        return request

    https_request = http_request
    ftp_request = http_request


class _DeadlineReader(io.RawIOBase):
    """Enforce a shared deadline at each receive, below HTTP buffering."""

    def __init__(self, raw, sock, budget: DiscoveryBudget):
        self.raw = raw
        self._sock = sock
        self.budget = budget

    def readable(self):
        return True

    def readinto(self, target):
        self._sock.settimeout(self.budget.check_deadline())
        count = self.raw.readinto(target)
        self.budget.check_deadline()
        return count

    def close(self):
        try:
            self.raw.close()
        finally:
            super().close()


class _DeadlineHTTPResponse(http.client.HTTPResponse):
    def __init__(self, sock, *args, budget: DiscoveryBudget, **kwargs):
        super().__init__(sock, *args, **kwargs)
        # No bytes have been read yet. Keep the standard HTTP parser, but put
        # the deadline below its buffered status/header/chunk/body reads.
        self.fp = io.BufferedReader(_DeadlineReader(self.fp.detach(), sock, budget))


class _DeadlineHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, budget: DiscoveryBudget | None):
        super().__init__()
        self.budget = budget

    def do_open(self, http_class, request, **kwargs):
        if self.budget is None:
            return super().do_open(http_class, request, **kwargs)
        connections = []

        def connection_factory(*args, **options):
            connection = http_class(*args, **options)
            connections.append(connection)

            def response_factory(*args, **options):
                return _DeadlineHTTPResponse(*args, budget=self.budget, **options)

            connection.response_class = response_factory
            return connection

        try:
            return super().do_open(connection_factory, request, **kwargs)
        except BaseException:
            # urllib closes on OSError, but our budget exception is not one.
            # Also release a connection if the deadline fires during headers.
            for connection in connections:
                connection.close()
            raise


def _open_request(request, *, timeout):
    budget = getattr(request, "_discovery_budget", None)
    # Every request skips redirect bodies, even outside discovery. A local
    # opener also keeps optional redirect budgets isolated between workers.
    # The standard redirect handler still owns history, loop limits and the
    # exclusion of unredirected Authorization headers from redirected requests.
    opener = urllib.request.build_opener(
        _BudgetRedirectHandler(), _RedirectBudgetProcessor(budget),
        _DeadlineHTTPSHandler(budget),
    )
    return opener.open(request, timeout=timeout)

def _request_metadata(
    url: str,
    accept: str,
    decode: Callable[[bytes, Any], T],
    attempts: int,
    budget: DiscoveryBudget | None,
    token: str | None = None,
) -> T | None:
    require_https_metadata_url(url)
    if attempts < 1:
        raise ValueError("metadata requests need at least one attempt")
    headers = {"Accept": accept, "User-Agent": "NET86-clash-directory/3"}
    github_auth = token and urllib.parse.urlparse(url).hostname == "api.github.com"
    if github_auth:
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    for attempt in range(1, attempts + 1):
        # A retry starts from the original URL with a new redirect history.
        request = urllib.request.Request(url, headers=headers)
        request._discovery_budget = budget
        if github_auth:
            request.add_unredirected_header("Authorization", f"Bearer {token}")
        timeout = budget.before_attempt() if budget is not None else 20
        try:
            with _open_request(request, timeout=timeout) as response:
                require_https_response(request, response)
                value = decode(read_response(response, budget=budget), response)
            if budget is not None:
                budget.check_deadline()
            return value
        except urllib.error.HTTPError as exc:
            try:
                require_https_response(request, exc)
            finally:
                exc.close()
            if exc.code == 404:
                if budget is not None:
                    budget.check_deadline()
                return None
            if exc.code not in TRANSIENT_HTTP_CODES or attempt == attempts:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == attempts:
                raise
        except http.client.HTTPException as exc:
            raise OSError("Invalid HTTP response") from exc
        delay = 0.5 * attempt
        if budget is not None:
            delay = min(delay, budget.check_deadline())
        time.sleep(delay)


def request_json(
    url: str,
    token: str | None = None,
    attempts: int = REQUEST_ATTEMPTS,
    *,
    budget: DiscoveryBudget | None = None,
) -> dict[str, Any] | None:
    def decode(body: bytes, _response: Any) -> dict[str, Any]:
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ObservationError(f"Expected JSON object from {url}")
        return payload

    return _request_metadata(url, "application/json", decode, attempts, budget, token)


def request_text(
    url: str,
    attempts: int = REQUEST_ATTEMPTS,
    *,
    budget: DiscoveryBudget | None = None,
) -> str | None:
    def decode(body: bytes, response: Any) -> str:
        charset = response.headers.get_content_charset() or "utf-8"
        try:
            return body.decode(charset, errors="replace")
        except LookupError as exc:
            raise OSError("Unsupported HTTP response charset") from exc

    return _request_metadata(url, "text/plain", decode, attempts, budget)
