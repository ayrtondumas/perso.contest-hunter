import json

import pytest

from contest_hunter.mcp import PROTOCOL_VERSIONS, McpServer, Tool, ToolError


def _echo(arguments):
    if arguments.get("fail"):
        raise ToolError("bad input")
    if arguments.get("crash"):
        raise RuntimeError("boom")
    return {"echo": arguments["text"]}


@pytest.fixture
def server():
    schema = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    return McpServer("test", "1.0", "be nice", [Tool("echo", "Echo text.", schema, _echo, {"readOnlyHint": True})])


def _call(server, arguments):
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "echo", "arguments": arguments}})


def test_initialize_echoes_supported_version(server):
    # given
    request = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}

    # when
    response = server.handle(request)

    # then
    assert response["result"]["protocolVersion"] == "2025-03-26"
    assert response["result"]["serverInfo"] == {"name": "test", "version": "1.0"}
    assert response["result"]["instructions"] == "be nice"


def test_initialize_falls_back_to_latest_version(server):
    # given
    request = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}}

    # when
    response = server.handle(request)

    # then
    assert response["result"]["protocolVersion"] == PROTOCOL_VERSIONS[0]


def test_notification_has_no_response(server):
    # given
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}

    # when
    response = server.handle(notification)

    # then
    assert response is None


def test_tools_list_describes_tools(server):
    # given
    request = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}

    # when
    response = server.handle(request)

    # then
    assert response["result"]["tools"][0]["name"] == "echo"
    assert response["result"]["tools"][0]["annotations"] == {"readOnlyHint": True}


def test_tools_call_returns_compact_json(server):
    # given
    arguments = {"text": "hé"}

    # when
    response = _call(server, arguments)

    # then
    assert response["result"] == {"content": [{"type": "text", "text": '{"echo":"hé"}'}]}


def test_tools_call_missing_argument_is_tool_error(server):
    # given
    arguments = {}

    # when
    response = _call(server, arguments)

    # then
    assert response["result"]["isError"] is True
    assert "text" in response["result"]["content"][0]["text"]


def test_tools_call_tool_error_is_reported(server):
    # given
    arguments = {"text": "x", "fail": True}

    # when
    response = _call(server, arguments)

    # then
    assert response["result"] == {"content": [{"type": "text", "text": "bad input"}], "isError": True}


def test_tools_call_unexpected_error_is_hidden(server):
    # given
    arguments = {"text": "x", "crash": True}

    # when
    response = _call(server, arguments)

    # then
    assert response["result"]["content"][0]["text"] == "internal error"


def test_unknown_tool_is_invalid_params(server):
    # given
    request = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "nope"}}

    # when
    response = server.handle(request)

    # then
    assert response["error"]["code"] == -32602


def test_unknown_method(server):
    # given
    request = {"jsonrpc": "2.0", "id": 4, "method": "resources/list"}

    # when
    response = server.handle(request)

    # then
    assert response["error"]["code"] == -32601


def test_batch_skips_notifications(server):
    # given
    batch = [{"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 5, "method": "ping"}]

    # when
    response = server.handle(batch)

    # then
    assert response == [{"jsonrpc": "2.0", "id": 5, "result": {}}]


def test_invalid_message(server):
    # given
    message = {"id": 1, "method": "ping"}

    # when
    response = server.handle(message)

    # then
    assert response["error"]["code"] == -32600
    assert json.dumps(response)
