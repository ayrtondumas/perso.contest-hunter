import base64
import hmac
import json
from typing import Callable

from contest_hunter.mcp import McpServer

JSON = {"Content-Type": "application/json"}


def _response(status: int, body, headers: dict | None = None) -> dict:
    return {"statusCode": status, "headers": {**JSON, **(headers or {})}, "body": json.dumps(body, separators=(",", ":"), ensure_ascii=False)}


class App:
    def __init__(self, servers: dict[str, McpServer], token: Callable[[], str]):
        self._servers = servers
        self._token = token

    def handle(self, event: dict) -> dict:
        method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
        path = event.get("rawPath", "/").rstrip("/") or "/"
        if path in ("/", "/health"):
            return _response(200, {"status": "ok"})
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

    def _authorized(self, headers: dict) -> bool:
        scheme, _, presented = headers.get("authorization", "").partition(" ")
        presented = presented.strip()
        return scheme.lower() == "bearer" and bool(presented) and hmac.compare_digest(presented.encode(), self._token().encode())
