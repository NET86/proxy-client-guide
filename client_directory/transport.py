"""HTTPS metadata transport shared by source audits and bounded repository discovery."""

from __future__ import annotations

import http.client
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from typing import Any, Callable, TypeVar

from .catalog import canonical_repository
from .evidence import ObservationError

T = TypeVar("T")

# Official repo/release, App Store, README and discovery-page samples on
# 2026-10-02 were <= 83,508 bytes (largest: api.github.com/repos/2dust/v2rayN/releases/latest).
# 4 MiB leaves >50x growth headroom for metadata and text, not binary downloads.
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
RESPONSE_CHUNK_BYTES = 64 * 1024
TRANSIENT_HTTP_CODES = {403, 408, 425, 429, 500, 502, 503, 504}
REQUEST_ATTEMPTS = 2
METADATA_DEADLINE_SECONDS = 45
MAX_RETRY_WAIT = 5
GITHUB_API = "https://api.github.com/"


class DiscoveryBudgetExceeded(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class RequestDeadline:
    expired = TimeoutError

    def __init__(self, max_seconds: float):
        self.deadline = time.monotonic() + max_seconds

    def remaining_seconds(self) -> float:
        return self.deadline - time.monotonic()

    def check_deadline(self) -> float:
        remaining = self.remaining_seconds()
        if remaining <= 0:
            raise self.expired("time_budget_exceeded")
        return min(20.0, remaining)

    def before_attempt(self) -> float:
        return self.check_deadline()


class DiscoveryBudget(RequestDeadline):
    expired = DiscoveryBudgetExceeded

    def __init__(self, max_requests: int, max_seconds: float):
        super().__init__(max_seconds)
        self.max_requests = max_requests
        self.attempts = 0

    def reason(self) -> str | None:
        if self.attempts >= self.max_requests:
            return "request_budget_exceeded"
        if self.remaining_seconds() <= 0:
            return "time_budget_exceeded"
        return None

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
    budget: RequestDeadline | None = None,
) -> bytes:
    """Bound bytes and enforce the request deadline across the response body."""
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

    def __init__(self, budget: RequestDeadline | None):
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

    def __init__(self, raw, sock, budget: RequestDeadline):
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
    def __init__(self, sock, *args, budget: RequestDeadline, **kwargs):
        super().__init__(sock, *args, **kwargs)
        # No bytes have been read yet. Keep the standard HTTP parser, but put
        # the deadline below its buffered status/header/chunk/body reads.
        self.fp = io.BufferedReader(_DeadlineReader(self.fp.detach(), sock, budget))


class _DeadlineHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, budget: RequestDeadline | None):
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
    budget = getattr(request, "_metadata_deadline", None)
    # Every request skips redirect bodies, even outside discovery. A local
    # opener also keeps optional redirect budgets isolated between workers.
    # The standard redirect handler still owns history, loop limits and the
    # exclusion of unredirected Authorization headers from redirected requests.
    opener = urllib.request.build_opener(
        _BudgetRedirectHandler(), _RedirectBudgetProcessor(budget),
        _DeadlineHTTPSHandler(budget),
    )
    return opener.open(request, timeout=timeout)


class GitHubAuditSession:
    """Private to one audit and credential. Every repository check still goes online."""

    def __init__(self, token: str | None):
        self._token = token
        self._entries: dict[str, tuple[str, bytes]] = {}
        self._resume_at = 0.0
        self._lock = threading.Lock()
        self.not_modified = 0

    def __call__(self, url: str, token: str | None = None, *, budget: DiscoveryBudget | None = None):
        session = self if token and token == self._token and url.startswith(GITHUB_API) else None
        return _request_metadata(url, "application/json", _decode_json, REQUEST_ATTEMPTS, budget, token, session)

    def take(self, url: str) -> tuple[str, bytes] | None:
        # Only a confirmed 200/304 will put this representation back.
        with self._lock:
            return self._entries.pop(url, None)

    def remember(self, url: str, tag: str | None, body: bytes, headers: Any) -> None:
        path = url.removeprefix(GITHUB_API)
        if not ((path.startswith("repos/") and canonical_repository(path.removeprefix("repos/")))
                or re.fullmatch(r"repositories/[1-9][0-9]*", path)):
            return
        if (not tag or len(tag) > 256 or not re.fullmatch(r'(?:W/)?"[!#-~]*"', tag)
                or len(body) > 64 * 1024 or "no-store" in headers.get("Cache-Control", "").lower()
                or "*" in headers.get("Vary", "")):
            return
        with self._lock:
            if url not in self._entries and len(self._entries) >= 64:
                del self._entries[next(iter(self._entries))]
            self._entries[url] = tag, body

    def revalidate(self, url: str, cached: tuple[str, bytes], headers: Any) -> bytes:
        tag, body = cached
        returned_tag = headers.get("ETag", tag)
        if returned_tag.removeprefix("W/") != tag.removeprefix("W/"):
            raise ObservationError("GitHub returned a conflicting repository ETag")
        self.remember(url, returned_tag, body, headers)
        with self._lock:
            self.not_modified += 1
        return body

    def defer(self, seconds: float) -> None:
        with self._lock:
            self._resume_at = max(self._resume_at, time.monotonic() + seconds)

    def wait_for_quota(self, budget: RequestDeadline) -> None:
        with self._lock:
            remaining = self._resume_at - time.monotonic()
        if remaining <= 0:
            return
        if remaining <= MAX_RETRY_WAIT and remaining < budget.remaining_seconds():
            time.sleep(remaining)
            with self._lock:
                if time.monotonic() >= self._resume_at:
                    return
        raise OSError("GitHub API rate limit is still active")


def retry_after_seconds(error: urllib.error.HTTPError) -> float | None:
    headers = error.headers or {}
    wait = headers.get("Retry-After", "").strip()
    delays = []
    if re.fullmatch(r"[0-9]+", wait):
        delays.append(float(wait))
    elif wait:
        try:
            date = parsedate_to_datetime(wait)
            if date.tzinfo is not None:
                delays.append(date.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    if error.geturl().startswith(GITHUB_API) and headers.get("X-RateLimit-Remaining") == "0":
        reset = headers.get("X-RateLimit-Reset", "")
        delays.append(float(reset) - time.time() if re.fullmatch(r"[0-9]+", reset) else 60.0)
    if delays:
        return max(0.0, *delays)
    if error.code == 429:
        return 60.0
    return None


def _request_metadata(
    url: str,
    accept: str,
    decode: Callable[[bytes, Any], T],
    attempts: int,
    budget: DiscoveryBudget | None,
    token: str | None = None,
    session: GitHubAuditSession | None = None,
) -> T | None:
    require_https_metadata_url(url)
    if attempts < 1:
        raise ValueError("metadata requests need at least one attempt")
    headers = {"Accept": accept, "User-Agent": "NET86-clash-directory/3"}
    origin = urllib.parse.urlsplit(url)
    github_auth = token and origin.hostname == "api.github.com" and origin.port in (None, 443)
    if github_auth:
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    deadline = budget or RequestDeadline(METADATA_DEADLINE_SECONDS)
    cached = session.take(url) if session else None
    for attempt in range(1, attempts + 1):
        # A retry starts from the original URL with a new redirect history.
        request = urllib.request.Request(url, headers=headers)
        request._metadata_deadline = deadline
        if github_auth:
            request.add_unredirected_header("Authorization", f"Bearer {token}")
        if cached:
            request.add_unredirected_header("If-None-Match", cached[0])
            request.add_unredirected_header("Cache-Control", "no-cache")
        if session:
            session.wait_for_quota(deadline)
        timeout = deadline.before_attempt()
        delay = 0.5 * attempt
        try:
            with _open_request(request, timeout=timeout) as response:
                require_https_response(request, response)
                if getattr(response, "status", 200) != 200:
                    raise ObservationError("Metadata GET did not return a complete HTTP 200 response")
                body = read_response(response, budget=deadline)
                value = decode(body, response)
                deadline.check_deadline()
                if session and response.url == url and not getattr(request, "redirect_dict", None):
                    response_headers = getattr(response, "headers", None) or {}
                    session.remember(url, response_headers.get("ETag"), body, response_headers)
            return value
        except urllib.error.HTTPError as exc:
            try:
                require_https_response(request, exc)
            finally:
                exc.close()
            deadline.check_deadline()
            direct = exc.geturl() == url and not getattr(request, "redirect_dict", None)
            if exc.code == 304 and session and cached and direct:
                return decode(session.revalidate(url, cached, exc.headers or {}), exc)
            if exc.code == 404:
                return None
            if exc.code not in TRANSIENT_HTTP_CODES:
                raise
            retry_after = retry_after_seconds(exc)
            if exc.code == 403 and retry_after is None:
                raise
            if retry_after is not None:
                delay = max(delay, retry_after)
                if session and direct and exc.code in (403, 429):
                    session.defer(delay)
            if attempt == attempts or delay > MAX_RETRY_WAIT or delay >= deadline.remaining_seconds():
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == attempts:
                raise
        except http.client.HTTPException as exc:
            raise OSError("Invalid HTTP response") from exc
        time.sleep(min(delay, deadline.check_deadline()))


def _decode_json(body: bytes, response: Any) -> dict[str, Any]:
    try:
        payload = json.loads(body)
    except RecursionError as exc:
        raise ObservationError("Metadata JSON exceeds the decoder nesting limit") from exc
    if not isinstance(payload, dict):
        raise ObservationError(f"Expected JSON object from {response.url}")
    return payload


def request_json(
    url: str,
    token: str | None = None,
    attempts: int = REQUEST_ATTEMPTS,
    *,
    budget: DiscoveryBudget | None = None,
) -> dict[str, Any] | None:
    return _request_metadata(url, "application/json", _decode_json, attempts, budget, token)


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
