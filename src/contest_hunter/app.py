import base64
import hmac
import json
import logging
from typing import Callable

from contest_hunter.mcp import McpServer
from contest_hunter.service import ContestError, ContestService

JSON = {"Content-Type": "application/json", "Cache-Control": "no-store"}
DASHBOARD_HEADERS = {
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-cache",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; "
        "style-src 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; connect-src 'self'; "
        "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex",
}
CONTEST_PREFIX = "/api/contests/"

logger = logging.getLogger(__name__)


def _response(status: int, body, headers: dict | None = None) -> dict:
    return {"statusCode": status, "headers": {**JSON, **(headers or {})}, "body": json.dumps(body, separators=(",", ":"), ensure_ascii=False)}


class App:
    def __init__(self, servers: dict[str, McpServer], service: ContestService, token: Callable[[], str], dashboard: str):
        self._servers = servers
        self._service = service
        self._token = token
        self._dashboard = dashboard

    def handle(self, event: dict) -> dict:
        method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
        path = event.get("rawPath", "/").rstrip("/") or "/"
        response = self._route(event, method, path)
        user_agent = (event.get("headers") or {}).get("user-agent", "-")
        logger.info("method=%s path=%s status=%s agent=%s", method, path, response["statusCode"], user_agent[:80])
        return response

    def _route(self, event: dict, method: str, path: str) -> dict:
        if path in ("/", "/health"):
            return _response(200, {"status": "ok"})
        if path == "/state":
            return self._page(method)
        if path == "/api/state" or path.startswith(CONTEST_PREFIX):
            return self._api(event, method, path)
        server = self._servers.get(path)
        if server is None:
            return _response(404, {"error": "not found"})
        if not self._authorized(event.get("headers") or {}):
            return _response(401, {"error": "unauthorized"}, {"WWW-Authenticate": 'Bearer realm="contest-hunter"'})
        if method != "POST":
            return _response(405, {"error": "method not allowed"}, {"Allow": "POST"})
        body = event.get("body") or ""
        try:
            payload = json.loads(base64.b64decode(body) if event.get("isBase64Encoded") else body)
        except (ValueError, TypeError):
            return _response(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        result = server.handle(payload)
        if result is None:
            return {"statusCode": 202, "headers": {}, "body": ""}
        return _response(200, result)

    def _page(self, method: str) -> dict:
        if method not in ("GET", "HEAD"):
            return _response(405, {"error": "method not allowed"}, {"Allow": "GET"})
        return {"statusCode": 200, "headers": DASHBOARD_HEADERS, "body": self._dashboard}

    def _api(self, event: dict, method: str, path: str) -> dict:
        if not self._authorized(event.get("headers") or {}):
            return _response(401, {"error": "unauthorized"})
        if method != "GET":
            return _response(405, {"error": "method not allowed"}, {"Allow": "GET"})
        if path == "/api/state":
            return _response(200, self._service.snapshot())
        try:
            return _response(200, self._service.get_contest(path.removeprefix(CONTEST_PREFIX), history=True))
        except ContestError:
            return _response(404, {"error": "not found"})

    def _authorized(self, headers: dict) -> bool:
        scheme, _, presented = headers.get("authorization", "").partition(" ")
        presented = presented.strip()
        return scheme.lower() == "bearer" and bool(presented) and hmac.compare_digest(presented.encode(), self._token().encode())
