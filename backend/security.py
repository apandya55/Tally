"""Request checks for a service that listens on one computer.

Binding to localhost keeps other machines out but not other web pages: any site
open in the same browser can send requests to localhost, and DNS rebinding lets it
read the answers. These checks refuse requests that did not come from Tally's own
pages.
"""

from __future__ import annotations

import os
import secrets
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
MAX_BATCH_BYTES = 100 * 1024 * 1024

# Browser pages are supposed to stay offline and only talk to this service.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def configured_access_token() -> str:
    """Return the optional shared token used when Tally is exposed beyond one computer."""
    return os.environ.get("TALLY_ACCESS_TOKEN", "").strip()


def allowed_hosts() -> set[str]:
    extra = os.environ.get("TALLY_ALLOWED_HOSTS", "")
    return LOCAL_HOSTS | {host.strip().lower() for host in extra.split(",") if host.strip()}


def host_name(value: str) -> str:
    """Host without its port; handles [::1]:8000."""
    try:
        return (urlsplit(f"//{value}").hostname or "").lower()
    except ValueError:
        return ""


def request_problem(method: str, path: str, headers: Headers) -> str | None:
    """Why this request is refused, or None."""
    host = headers.get("host", "")
    if host_name(host) not in allowed_hosts():
        return "Tally only answers on this computer. Open it at http://localhost."
    if not path.startswith("/api/"):
        return None
    origin = headers.get("origin")
    foreign = origin is not None and urlsplit(origin).netloc.lower() != host.lower()
    site = headers.get("sec-fetch-site", "same-origin")
    if foreign or site == "cross-site" or (method not in SAFE_METHODS and site not in {"same-origin", "none"}):
        return "Another site tried to use this Tally workspace."
    return None


class LocalRequestGuard:
    """Host, origin and access-token checks, plus response headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers, path = Headers(scope=scope), scope["path"]

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out["X-Content-Type-Options"] = "nosniff"
                out["X-Frame-Options"] = "DENY"
                out["Referrer-Policy"] = "no-referrer"
                out["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
                if path.startswith("/api/"):
                    out["Cache-Control"] = "no-store"
                    out["Pragma"] = "no-cache"
            await send(message)

        problem = request_problem(scope["method"], path, headers)
        if problem:
            return await JSONResponse({"detail": problem}, status_code=403)(scope, receive, guarded_send)
        token = configured_access_token()
        public = path in {"/api/health", "/api/samples"} or path.startswith("/api/samples/")
        if token and path.startswith("/api/") and not public and scope["method"] != "OPTIONS":
            supplied = headers.get("x-tally-access-token", "") or headers.get("authorization", "")
            supplied = supplied.removeprefix("Bearer ").strip()
            if not secrets.compare_digest(supplied.encode(), token.encode()):
                response = JSONResponse(
                    {"detail": "This Tally workspace requires its access token."},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                return await response(scope, receive, guarded_send)
        return await self.app(scope, receive, guarded_send)


def body_limit(method: str, path: str) -> tuple[int, str] | None:
    """Byte cap for requests that carry files or layouts, with the message for exceeding it."""
    if method == "POST" and path == "/api/batches":
        return MAX_BATCH_BYTES + 512 * 1024, "A batch must be under 100 MB total"  # plus multipart headers
    if method in {"POST", "PUT"} and path.startswith("/api/templates"):
        return 26 * 1024 * 1024, "A blank form must be under 15 MB, and a layout file under 24 MB."
    return None


class _BodyTooLarge(Exception):
    pass


class UploadBodyLimit:
    """Bound multipart memory before any upload can spill to a disk spool."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        capped = body_limit(scope.get("method", ""), scope.get("path", "")) if scope.get("type") == "http" else None
        if capped is None:
            return await self.app(scope, receive, send)
        limit, too_large = capped
        headers = Headers(scope=scope)
        length = headers.get("content-length")
        if length is not None:
            if not length.isdigit() or int(length) > limit:
                return await JSONResponse({"detail": too_large}, status_code=413)(scope, receive, send)
        received = 0
        response_started = False

        async def bounded_receive():
            nonlocal received
            event = await receive()
            received += len(event.get("body", b""))
            if received > limit:
                raise _BodyTooLarge()
            return event

        async def tracking_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            return await self.app(scope, bounded_receive, tracking_send)
        except _BodyTooLarge:
            if not response_started:
                return await JSONResponse({"detail": too_large}, status_code=413)(scope, receive, send)
            raise
