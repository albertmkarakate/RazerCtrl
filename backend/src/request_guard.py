"""Blocks requests that web pages on other sites make to the app's API.

The API changes lighting and remaps keyboards, and it listens on localhost, so any page open in
the browser can reach it. CORS doesn't stop that on its own: it only stops other sites reading
responses. They can still send plain GET requests (an image tag), POST forms and open
WebSockets. And a site that points its own domain at 127.0.0.1 (DNS rebinding) looks like a
same-origin page to the browser.

So every HTTP and WebSocket request must:

- be addressed to this machine by a loopback name (the Host header), unless RAZERCTRL_HOST
  exposes the app on the network;
- if a page sent it (the Origin header), come from a page on this machine or from the app's own
  address;
- not be a cross-site request (Sec-Fetch-Site), apart from opening the app from a link.

Requests that no web page sent, such as curl or scripts on this machine, carry neither header
and are allowed.
"""

import logging
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
# Paths a link from another site may open: the UI, never the API.
API_PREFIXES = ("/api/", "/ws/")


def _hostname(netloc):
    """ "localhost:8000" -> "localhost", "[::1]:8000" -> "::1"; None if it can't be parsed."""
    try:
        return urlsplit("//" + netloc).hostname
    except ValueError:
        return None


def is_loopback(hostname):
    # Browsers resolve *.localhost to this machine themselves (RFC 6761), so DNS can't rebind it.
    return bool(hostname) and (hostname in LOOPBACK_NAMES or hostname.endswith(".localhost"))


def is_local_bind(host):
    """True when the server listens on loopback only (RAZERCTRL_HOST is unset or loopback)."""
    return host in ("", "localhost") or host.startswith("127.") or host in ("::1", "[::1]")


def rejection(headers, path, any_host=False):
    """Why this request must be refused, or None to let it through.

    `headers` maps lower-case header names to values.
    """
    host = headers.get("host", "")
    if not any_host and not is_loopback(_hostname(host)):
        return "The Ctrl app only answers requests addressed to localhost"

    origin = headers.get("origin")
    if origin is not None:
        origin_host = _hostname(urlsplit(origin).netloc) if origin != "null" else None
        same_origin = urlsplit(origin).netloc.lower() == host.lower()
        if not (is_loopback(origin_host) or same_origin):
            return "The Ctrl app doesn't accept requests from other websites"
        return None

    if headers.get("sec-fetch-site") == "cross-site":
        # A link from another site may open the app, but not call the API.
        opening_app = headers.get("sec-fetch-mode") == "navigate" and not path.startswith(
            API_PREFIXES
        )
        if not opening_app:
            return "The Ctrl app doesn't accept requests from other websites"
    return None


class RequestGuard:
    """ASGI middleware applying `rejection` to HTTP and WebSocket requests."""

    def __init__(self, app, any_host=False):
        self.app = app
        self.any_host = any_host

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        path = scope.get("path", "")
        reason = rejection(headers, path, self.any_host)
        if reason is None:
            await self.app(scope, receive, send)
            return

        logger.warning(
            "Blocked %s %s (Host %r, Origin %r): %s",
            scope["type"],
            path,
            headers.get("host"),
            headers.get("origin"),
            reason,
        )
        if scope["type"] == "websocket":
            await receive()  # websocket.connect; closing before accepting refuses the handshake
            await send({"type": "websocket.close", "code": 1008})
            return
        await JSONResponse({"detail": reason}, status_code=403)(scope, receive, send)
