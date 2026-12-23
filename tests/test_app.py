import base64
import json

import pytest

from contest_hunter.app import App
from contest_hunter.mcp import McpServer
from contest_hunter.tools import full_server, lite_server

TOKEN = "s3cret-token"
DASHBOARD = "<html>dashboard</html>"


@pytest.fixture
def app(service):
    return App({"/mcp": full_server(service), "/mcp/lite": lite_server(service)}, service, lambda: TOKEN, DASHBOARD)


def _event(path="/mcp", method="POST", body=None, token=TOKEN, encode=False):
    raw = json.dumps(body) if body is not None else ""
    headers = {"authorization": f"Bearer {token}"} if token else {}
    return {
        "rawPath": path,
        "requestContext": {"http": {"method": method}},
        "headers": headers,
        "body": base64.b64encode(raw.encode()).decode() if encode else raw,
        "isBase64Encoded": encode,
    }


def _tools(app, path):
    response = app.handle(_event(path, body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
    return {tool["name"] for tool in json.loads(response["body"])["result"]["tools"]}


def test_health_needs_no_token(app):
    # given
    event = _event("/", method="GET", token=None)

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 200


def test_missing_token_is_unauthorized(app):
    # given
    event = _event(token=None, body={"jsonrpc": "2.0", "id": 1, "method": "ping"})

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 401
    assert response["headers"]["WWW-Authenticate"].startswith("Bearer")


def test_wrong_token_is_unauthorized(app):
    # given
    event = _event(token="nope", body={"jsonrpc": "2.0", "id": 1, "method": "ping"})

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 401


def test_ping_with_token(app):
    # given
    event = _event(body={"jsonrpc": "2.0", "id": 1, "method": "ping"})

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_base64_body_is_decoded(app):
    # given
    event = _event(body={"jsonrpc": "2.0", "id": 1, "method": "ping"}, encode=True)

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 200


def test_notification_is_accepted(app):
    # given
    event = _event(body={"jsonrpc": "2.0", "method": "notifications/initialized"})

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 202
    assert response["body"] == ""


def test_get_is_not_allowed(app):
    # given
    event = _event(method="GET")

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 405


def test_invalid_json_is_parse_error(app):
    # given
    event = _event()
    event["body"] = "{not json"

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 400
    assert json.loads(response["body"])["error"]["code"] == -32700


def test_unknown_path(app):
    # given
    event = _event("/other")

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 404


def test_lite_exposes_fewer_tools_than_full(app):
    # given
    full_path, lite_path = "/mcp", "/mcp/lite/"

    # when
    full, lite = _tools(app, full_path), _tools(app, lite_path)

    # then
    assert lite == {"check_urls", "add_contest", "next_due", "record_entry", "record_entries", "set_status", "set_statuses"}
    assert lite < full
    assert len(full) == 13


def test_end_to_end_add_then_due(app):
    # given
    add = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "add_contest", "arguments": {"url": "https://a.com/x", "title": "Bike"}}}
    due = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "next_due", "arguments": {}}}

    # when
    app.handle(_event("/mcp/lite", body=add))
    response = app.handle(_event("/mcp/lite", body=due))

    # then
    payload = json.loads(json.loads(response["body"])["result"]["content"][0]["text"])
    assert payload["due"][0]["title"] == "Bike"


def test_servers_are_mcp_servers(app, service):
    # given
    servers = [full_server(service), lite_server(service)]

    # when
    kinds = {type(server) for server in servers}

    # then
    assert kinds == {McpServer}


def test_dashboard_is_public_and_locked_down(app):
    # given
    event = _event("/state", method="GET", token=None)

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 200
    assert response["body"] == DASHBOARD
    assert response["headers"]["Content-Type"].startswith("text/html")
    csp = response["headers"]["Content-Security-Policy"]
    assert "default-src 'none'" in csp
    assert "https://fonts.googleapis.com" in csp
    assert "https://fonts.gstatic.com" in csp
    assert response["headers"]["Referrer-Policy"] == "no-referrer"


def test_dashboard_rejects_post(app):
    # given
    event = _event("/state", method="POST", token=None)

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 405


def test_state_api_requires_token(app):
    # given
    event = _event("/api/state", method="GET", token=None)

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 401


def test_state_api_returns_snapshot(app, service):
    # given
    service.add_contest("https://a.com/low", "Low", priority=1)
    service.add_contest("https://a.com/high", "High", priority=5)

    # when
    response = app.handle(_event("/api/state", method="GET"))

    # then
    payload = json.loads(response["body"])
    assert response["statusCode"] == 200
    assert response["headers"]["Cache-Control"] == "no-store"
    assert [contest["title"] for contest in payload["contests"]] == ["High", "Low"]
    assert payload["stats"]["total"] == 2
    assert payload["generated_at"] == "2026-12-08T12:00:00Z"


def test_contest_api_returns_history(app, service):
    # given
    added = service.add_contest("https://a.com/x", "Bike")
    service.record_entry(added["id"], note="done")

    # when
    response = app.handle(_event(f"/api/contests/{added['id']}", method="GET"))

    # then
    payload = json.loads(response["body"])
    assert payload["title"] == "Bike"
    assert payload["history"][0]["note"] == "done"


def test_contest_api_unknown_id(app):
    # given
    event = _event("/api/contests/missing", method="GET")

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 404


def test_state_api_is_read_only(app):
    # given
    event = _event("/api/state", method="POST", body={})

    # when
    response = app.handle(event)

    # then
    assert response["statusCode"] == 405


def test_end_to_end_batch_record_entries(app):
    # given
    add = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "add_contest", "arguments": {"url": "https://a.com/x", "title": "Bike"}}}
    added = json.loads(json.loads(app.handle(_event("/mcp/lite", body=add))["body"])["result"]["content"][0]["text"])
    batch = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "record_entries", "arguments": {"entries": [{"id": added["id"], "next_at": "2027-01-01"}]}}}

    # when
    response = app.handle(_event("/mcp/lite", body=batch))

    # then
    payload = json.loads(json.loads(response["body"])["result"]["content"][0]["text"])
    assert payload == {"ok": 1, "failed": 0, "results": [{"id": added["id"], "status": "awaiting", "entries": 1}]}
