from decimal import Decimal
from uuid import uuid4

from boto3.dynamodb.conditions import Attr, Key

META = "META"


def _pk(contest_id: str) -> str:
    return f"C#{contest_id}"


def _to_dynamo(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_to_dynamo(item) for item in value]
    if isinstance(value, dict):
        return {key: _to_dynamo(item) for key, item in value.items()}
    return value


def _from_dynamo(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, list):
        return [_from_dynamo(item) for item in value]
    if isinstance(value, dict):
        return {key: _from_dynamo(item) for key, item in value.items()}
    return value


def _strip_keys(item: dict) -> dict:
    return {key: value for key, value in _from_dynamo(item).items() if key not in ("pk", "sk")}


class DynamoContestRepository:
    def __init__(self, table):
        self._table = table

    def get(self, contest_id: str) -> dict | None:
        item = self._table.get_item(Key={"pk": _pk(contest_id), "sk": META}).get("Item")
        return _strip_keys(item) if item else None

    def create(self, contest: dict) -> bool:
        try:
            self._table.put_item(Item=self._item(contest), ConditionExpression=Attr("pk").not_exists())
        except self._table.meta.client.exceptions.ConditionalCheckFailedException:
            return False
        return True

    def save(self, contest: dict) -> None:
        self._table.put_item(Item=self._item(contest))

    def delete(self, contest_id: str) -> None:
        keys = self._query(KeyConditionExpression=Key("pk").eq(_pk(contest_id)), ProjectionExpression="pk, sk")
        with self._table.batch_writer() as batch:
            for key in keys:
                batch.delete_item(Key={"pk": key["pk"], "sk": key["sk"]})

    def all(self) -> list[dict]:
        items, arguments = [], {"FilterExpression": Attr("sk").eq(META)}
        while True:
            page = self._table.scan(**arguments)
            items.extend(_strip_keys(item) for item in page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def add_log(self, contest_id: str, at: str, entry: dict) -> None:
        item = {"pk": _pk(contest_id), "sk": f"LOG#{at}#{uuid4().hex[:6]}", "at": at, **entry}
        self._table.put_item(Item=_to_dynamo(item))

    def logs(self, contest_id: str, limit: int) -> list[dict]:
        page = self._table.query(
            KeyConditionExpression=Key("pk").eq(_pk(contest_id)) & Key("sk").begins_with("LOG#"),
            ScanIndexForward=False,
            Limit=limit,
        )
        return [_strip_keys(item) for item in page.get("Items", [])]

    def events_since(self, at: str) -> list[dict]:
        items, arguments = [], {
            "FilterExpression": Attr("sk").begins_with("LOG#") & Attr("at").gte(at),
            "ProjectionExpression": "#at, #kind",
            "ExpressionAttributeNames": {"#at": "at", "#kind": "kind"},
        }
        while True:
            page = self._table.scan(**arguments)
            items.extend(_from_dynamo(item) for item in page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def _query(self, **arguments) -> list[dict]:
        items = []
        while True:
            page = self._table.query(**arguments)
            items.extend(page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    @staticmethod
    def _item(contest: dict) -> dict:
        return _to_dynamo({"pk": _pk(contest["id"]), "sk": META, **contest})
