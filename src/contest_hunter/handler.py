import logging
import os
from datetime import datetime, timezone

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
    CachedParameter(boto3.client("ssm"), os.environ["TOKEN_PARAM"], ttl_seconds=300),
)


def handler(event, context):
    return _app.handle(event)
