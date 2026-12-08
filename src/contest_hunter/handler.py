import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import boto3

from contest_hunter.app import App
from contest_hunter.repository import DynamoContestRepository
from contest_hunter.secret import CachedParameter
from contest_hunter.service import ContestService
from contest_hunter.tools import full_server, lite_server

logging.getLogger().setLevel(logging.INFO)

_service = ContestService(
    DynamoContestRepository(boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])),
    lambda: datetime.now(timezone.utc),
)
_app = App(
    {"/mcp": full_server(_service), "/mcp/lite": lite_server(_service)},
    _service,
    CachedParameter(boto3.client("ssm"), os.environ["TOKEN_PARAM"], ttl_seconds=300),
    (Path(__file__).parent / "static" / "state.html").read_text(encoding="utf-8"),
)


def handler(event, context):
    return _app.handle(event)
