import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

logger = logging.getLogger(__name__)


class ToolError(Exception):
    pass


class _InvalidParams(Exception):
    pass


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    run: Callable[[dict], Any]
    annotations: dict = field(default_factory=dict)

    def describe(self) -> dict:
        described = {"name": self.name, "description": self.description, "inputSchema": self.schema}
        if self.annotations:
            described["annotations"] = self.annotations
        return described


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


class McpServer:
    def __init__(self, name: str, version: str, instructions: str, tools: list[Tool]):
        self._info = {"name": name, "version": version}
        self._instructions = instructions
        self._tools = {tool.name: tool for tool in tools}
        self._methods = {
            "initialize": self._initialize,
            "ping": lambda params: {},
            "tools/list": self._list_tools,
            "tools/call": self._call_tool,
        }

    def handle(self, payload: Any) -> Any:
        if isinstance(payload, list):
            responses = [response for response in map(self._handle_message, payload) if response is not None]
            return responses or None
        return self._handle_message(payload)

    def _handle_message(self, message: Any) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, -32600, "invalid request")
        if "method" not in message or "id" not in message:
            return None
        request_id = message["id"]
        method = self._methods.get(message["method"])
        if method is None:
            return _error(request_id, -32601, f"method not found: {message['method']}")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return _error(request_id, -32602, "params must be an object")
        try:
            return {"jsonrpc": "2.0", "id": request_id, "result": method(params)}
        except _InvalidParams as error:
            return _error(request_id, -32602, str(error))

    def _initialize(self, params: dict) -> dict:
        requested = params.get("protocolVersion")
        return {
            "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": self._info,
            "instructions": self._instructions,
        }

    def _list_tools(self, params: dict) -> dict:
        return {"tools": [tool.describe() for tool in self._tools.values()]}

    def _call_tool(self, params: dict) -> dict:
        tool = self._tools.get(params.get("name"))
        if tool is None:
            raise _InvalidParams(f"unknown tool: {params.get('name')}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _tool_error("arguments must be an object")
        missing = [key for key in tool.schema.get("required", []) if arguments.get(key) in (None, "")]
        if missing:
            return _tool_error(f"missing required argument(s): {', '.join(missing)}")
        started = time.perf_counter()
        try:
            result = tool.run(arguments)
        except ToolError as error:
            logger.info("tool=%s status=rejected reason=%s", tool.name, error)
            return _tool_error(str(error))
        except Exception:
            logger.exception("tool=%s status=failed", tool.name)
            return _tool_error("internal error")
        logger.info("tool=%s status=ok ms=%.0f", tool.name, (time.perf_counter() - started) * 1000)
        return {"content": [{"type": "text", "text": json.dumps(result, separators=(",", ":"), ensure_ascii=False)}]}
