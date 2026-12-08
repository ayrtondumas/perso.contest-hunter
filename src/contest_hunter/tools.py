from typing import Callable

from contest_hunter.mcp import McpServer, Tool, ToolError
from contest_hunter.service import EDITABLE, FREQUENCIES, STATUSES, ContestError, ContestService

NAME = "contest-hunter"
VERSION = "0.1.0"

FULL_INSTRUCTIONS = (
    "Tracks online contests so you don't have to keep them in context. "
    "Loop: next_due -> enter each contest -> record_entry. "
    "When you find contests: check_urls first, then add_contest for unknown ones (they start active). "
    "Use set_status for won/lost/skipped, update_contest to fix details, list_contests/get_contest to inspect. "
    "When nothing is due, sleep until wake_at. Times are UTC ISO-8601. Outputs are compact JSON."
)
LITE_INSTRUCTIONS = (
    "Contest tracker. Loop: next_due -> enter -> record_entry. "
    "New finds: check_urls, then add_contest. Outcomes: set_status. Sleep until wake_at when nothing is due."
)

READ_ONLY = {"readOnlyHint": True}
WRITE = {"readOnlyHint": False, "destructiveHint": False}
DESTRUCTIVE = {"readOnlyHint": False, "destructiveHint": True}

ID = {"type": "string", "description": "Contest id."}
URL = {"type": "string", "description": "Contest page URL."}
URLS = {"type": "array", "items": {"type": "string"}, "maxItems": 50}
TITLE = {"type": "string"}
PRIZE = {"type": "string", "description": "What can be won."}
VALUE = {"type": "number", "minimum": 0, "description": "Estimated prize value in USD."}
DEADLINE = {"type": "string", "description": "Closing date, YYYY-MM-DD or ISO-8601."}
FREQUENCY = {"type": "string", "enum": list(FREQUENCIES), "description": "How often one may enter. Default once."}
PRIORITY = {"type": "integer", "minimum": 1, "maximum": 5, "description": "5 is highest. Default 3."}
STATUS = {"type": "string", "enum": list(STATUSES)}
SOURCE = {"type": "string", "description": "Where it was found."}
TAGS = {"type": "array", "items": {"type": "string"}}
NOTES = {"type": "string", "description": "Entry requirements, eligibility, tips."}
NOTE = {"type": "string", "description": "Short note kept in the history."}
NEXT_AT = {"type": "string", "description": "Override when to enter next, ISO-8601."}
FINAL = {"type": "boolean", "description": "True if no further entries are possible."}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 50}


def _schema(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def _only(arguments: dict, keys: tuple[str, ...]) -> dict:
    return {key: arguments[key] for key in keys if key in arguments}


def _guarded(function: Callable[[dict], dict]) -> Callable[[dict], dict]:
    def run(arguments: dict) -> dict:
        try:
            return function(arguments)
        except ContestError as error:
            raise ToolError(str(error)) from error

    return run


def _tool(name: str, description: str, properties: dict, required: tuple[str, ...], run: Callable[[dict], dict], annotations: dict) -> Tool:
    return Tool(name, description, _schema(properties, required), _guarded(run), annotations)


def full_server(service: ContestService) -> McpServer:
    add_fields = ("prize", "value", "deadline", "frequency", "priority", "status", "source", "tags", "notes")
    tools = [
        _tool(
            "check_urls",
            "Check which contest URLs are already tracked. Call before researching a contest.",
            {"urls": URLS},
            ("urls",),
            lambda a: service.check_urls(a["urls"]),
            READ_ONLY,
        ),
        _tool(
            "add_contest",
            "Track a contest. Idempotent: a known URL returns duplicate=true.",
            {"url": URL, "title": TITLE, "prize": PRIZE, "value": VALUE, "deadline": DEADLINE, "frequency": FREQUENCY,
             "priority": PRIORITY, "status": STATUS | {"description": "Default active. Use inbox to decide later."},
             "source": SOURCE, "tags": TAGS, "notes": NOTES},
            ("url", "title"),
            lambda a: service.add_contest(a["url"], a["title"], **_only(a, add_fields)),
            WRITE,
        ),
        _tool(
            "next_due",
            "Contests to enter now, best first. Marks contests past their deadline as expired. "
            "wake_at is the next scheduled entry.",
            {"limit": LIMIT | {"description": "Default 5."}},
            (),
            lambda a: service.next_due(a.get("limit", 5)),
            WRITE,
        ),
        _tool(
            "record_entry",
            "Record that you entered a contest. The next entry is scheduled from its frequency.",
            {"id": ID, "note": NOTE, "next_at": NEXT_AT, "final": FINAL},
            ("id",),
            lambda a: service.record_entry(a["id"], **_only(a, ("note", "next_at", "final"))),
            WRITE,
        ),
        _tool(
            "set_status",
            "Change status: active (keep entering), inbox (decide later), awaiting (no more entries, waiting for the draw), won, lost, skipped.",
            {"id": ID, "status": STATUS, "note": NOTE},
            ("id", "status"),
            lambda a: service.set_status(a["id"], a["status"], a.get("note")),
            WRITE,
        ),
        _tool(
            "get_contest",
            "Full details of one contest, optionally with its last 20 history events.",
            {"id": ID, "history": {"type": "boolean"}},
            ("id",),
            lambda a: service.get_contest(a["id"], bool(a.get("history", False))),
            READ_ONLY,
        ),
        _tool(
            "update_contest",
            "Edit contest fields. An empty string clears a field.",
            {"id": ID, "title": TITLE, "prize": PRIZE, "value": VALUE, "priority": PRIORITY, "frequency": FREQUENCY,
             "deadline": DEADLINE, "next_at": NEXT_AT, "source": SOURCE, "tags": TAGS, "notes": NOTES},
            ("id",),
            lambda a: service.update_contest(a["id"], _only(a, EDITABLE)),
            WRITE,
        ),
        _tool(
            "list_contests",
            "List contests, best first. Filter by status, tag or text query.",
            {"status": STATUS, "tag": {"type": "string"}, "query": {"type": "string"},
             "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Default 20."},
             "offset": {"type": "integer", "minimum": 0}},
            (),
            lambda a: service.list_contests(**_only(a, ("status", "tag", "query", "limit", "offset"))),
            READ_ONLY,
        ),
        _tool(
            "log_event",
            "Add a note to a contest history, e.g. confirmation email received.",
            {"id": ID, "message": {"type": "string"}},
            ("id", "message"),
            lambda a: service.log_event(a["id"], a["message"]),
            WRITE,
        ),
        _tool(
            "delete_contest",
            "Permanently delete a contest and its history.",
            {"id": ID},
            ("id",),
            lambda a: service.delete_contest(a["id"]),
            DESTRUCTIVE,
        ),
        _tool(
            "stats",
            "Counts by status, total entries and prizes won.",
            {},
            (),
            lambda a: service.stats(),
            READ_ONLY,
        ),
    ]
    return McpServer(NAME, VERSION, FULL_INSTRUCTIONS, tools)


def lite_server(service: ContestService) -> McpServer:
    add_fields = ("prize", "value", "deadline", "frequency", "priority", "notes")
    tools = [
        _tool(
            "check_urls",
            "Which URLs are already tracked.",
            {"urls": URLS},
            ("urls",),
            lambda a: service.check_urls(a["urls"]),
            READ_ONLY,
        ),
        _tool(
            "add_contest",
            "Track a contest (idempotent).",
            {"url": URL, "title": TITLE, "prize": PRIZE, "value": VALUE, "deadline": DEADLINE,
             "frequency": FREQUENCY, "priority": PRIORITY, "notes": NOTES},
            ("url", "title"),
            lambda a: service.add_contest(a["url"], a["title"], **_only(a, add_fields)),
            WRITE,
        ),
        _tool(
            "next_due",
            "Contests to enter now.",
            {"limit": LIMIT},
            (),
            lambda a: service.next_due(a.get("limit", 5)),
            WRITE,
        ),
        _tool(
            "record_entry",
            "Mark a contest as entered.",
            {"id": ID, "note": NOTE, "final": FINAL},
            ("id",),
            lambda a: service.record_entry(a["id"], **_only(a, ("note", "final"))),
            WRITE,
        ),
        _tool(
            "set_status",
            "Set won, lost, skipped, awaiting or active.",
            {"id": ID, "status": STATUS, "note": NOTE},
            ("id", "status"),
            lambda a: service.set_status(a["id"], a["status"], a.get("note")),
            WRITE,
        ),
    ]
    return McpServer(f"{NAME}-lite", VERSION, LITE_INSTRUCTIONS, tools)
