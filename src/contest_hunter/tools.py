from typing import Callable

from contest_hunter.mcp import McpServer, Tool, ToolError
from contest_hunter.service import EDITABLE, ENTRY_METHODS, FREQUENCIES, MAX_BATCH, STATUSES, ContestError, ContestService

NAME = "contest-hunter"
VERSION = "0.1.0"

FULL_INSTRUCTIONS = (
    "Tracks online contests so you don't have to keep them in context. "
    "Loop: next_due -> enter each contest -> record_entries (one call for the whole batch). "
    "Periodic contests reset at midnight Europe/Zurich. "
    "Record the draw date (draw_date) when the rules give one. "
    "When you find contests: check_urls returns only the unknown ones (URLs are normalized), then add_contest; "
    "add_contest is idempotent, so check_urls is optional during sweeps. "
    "If a contest needs a human (captcha, SMS code, QR code), set_status needs_user with the reason as note. "
    "Use set_statuses for won/lost/skipped, update_contest to fix details, list_contests/get_contest to inspect. "
    "When nothing is due, sleep until wake_at. Times are UTC ISO-8601. Outputs are compact JSON."
)
LITE_INSTRUCTIONS = (
    "Contest tracker. Loop: next_due -> enter -> record_entries (batch). Periodic contests reset at midnight Zurich. "
    "New finds: add_contest (idempotent; check_urls returns only unknown URLs). "
    "Pass draw_date when the rules say when the winner is drawn. "
    "Outcomes: set_statuses; needs_user + note when a captcha/SMS/QR blocks you. Sleep until wake_at when nothing is due."
)

READ_ONLY = {"readOnlyHint": True}
HOUSEKEEPING = {"readOnlyHint": True, "idempotentHint": True}
WRITE = {"readOnlyHint": False, "destructiveHint": False}
DESTRUCTIVE = {"readOnlyHint": False, "destructiveHint": True}

ID = {"type": "string", "description": "Contest id."}
URL = {"type": "string", "description": "Contest page URL, or mailto:address?subject=... for email entries."}
URLS = {"type": "array", "items": {"type": "string"}, "maxItems": 50}
TITLE = {"type": "string"}
PRIZE = {"type": "string", "description": "What can be won."}
VALUE = {"type": "number", "minimum": 0, "description": "Estimated prize value in USD."}
DEADLINE = {"type": "string", "description": "Closing date, YYYY-MM-DD or ISO-8601."}
DRAW_DATE = {"type": "string", "description": "When the winner is drawn or announced, YYYY-MM-DD or ISO-8601."}
FREQUENCY = {"type": "string", "enum": list(FREQUENCIES), "description": "How often one may enter. Default once. Resets at midnight Zurich."}
ENTRY_METHOD = {"type": "string", "enum": list(ENTRY_METHODS), "description": "How to enter. Defaults to email for mailto: URLs."}
PRIORITY = {"type": "integer", "minimum": 1, "maximum": 5, "description": "5 is highest. Default 3."}
STATUS = {"type": "string", "enum": list(STATUSES)}
SOURCE = {"type": "string", "description": "Where it was found."}
TAGS = {"type": "array", "items": {"type": "string"}}
NOTES = {"type": "string", "description": "Entry requirements, eligibility, tips."}
NOTE = {"type": "string", "description": "Short note kept in the history. For needs_user: what the human must do."}
NEXT_AT = {"type": "string", "description": "Override when to enter next, ISO-8601."}
FINAL = {"type": "boolean", "description": "True if no further entries are possible."}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 50, "description": "Default 5."}
OFFSET = {"type": "integer", "minimum": 0, "description": "Skip this many due contests (pagination)."}
DUE_FILTERS = {
    "frequency": {"type": "string", "enum": list(FREQUENCIES), "description": "Only this frequency."},
    "min_value": {"type": "number", "minimum": 0, "description": "Only prizes worth at least this (USD)."},
    "entries_max": {"type": "integer", "minimum": 0, "description": "Only contests entered at most this many times."},
    "deadline_before": {"type": "string", "description": "Only contests closing on or before this date."},
    "full_notes": {"type": "boolean", "description": "Return full notes. Default false: notes are cut short."},
}
DUE_ARGS = ("limit", "offset", *DUE_FILTERS)
UNKNOWN_ONLY = {"type": "boolean", "description": "Default true: list only unknown URLs, count the known ones."}


def _batch(fields: dict, required: tuple[str, ...]) -> dict:
    item = {"type": "object", "properties": {"id": ID, **fields}, "required": ["id", *required], "additionalProperties": False}
    return {"type": "array", "items": item, "minItems": 1, "maxItems": MAX_BATCH}


def _items(arguments: dict, key: str, fields: tuple[str, ...]) -> list:
    items = arguments[key]
    if not isinstance(items, list):
        return items
    return [_only(item, ("id", *fields)) if isinstance(item, dict) else item for item in items]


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
    add_fields = ("prize", "value", "deadline", "draw_date", "frequency", "entry_method", "priority", "status", "source", "tags", "notes")
    entry_fields = ("note", "next_at", "final", "draw_date")
    tools = [
        _tool(
            "check_urls",
            "Which contest URLs are not tracked yet. URLs are normalized (scheme, www., trailing slash, fragment, "
            "tracking params) and deduplicated. Optional: add_contest is idempotent.",
            {"urls": URLS, "unknown_only": UNKNOWN_ONLY},
            ("urls",),
            lambda a: service.check_urls(a["urls"], bool(a.get("unknown_only", True))),
            READ_ONLY,
        ),
        _tool(
            "add_contest",
            "Track a contest. Idempotent: a known URL returns duplicate=true.",
            {"url": URL, "title": TITLE, "prize": PRIZE, "value": VALUE, "deadline": DEADLINE, "draw_date": DRAW_DATE,
             "frequency": FREQUENCY, "entry_method": ENTRY_METHOD, "priority": PRIORITY,
             "status": STATUS | {"description": "Default active. Use inbox to decide later."},
             "source": SOURCE, "tags": TAGS, "notes": NOTES},
            ("url", "title"),
            lambda a: service.add_contest(a["url"], a["title"], **_only(a, add_fields)),
            WRITE,
        ),
        _tool(
            "next_due",
            "Contests to enter now, best first (priority, then value, then deadline). Paginate with offset; "
            "remaining counts what is left after this page. wake_at is the next scheduled entry among matching contests. "
            "Also marks contests past their deadline as expired.",
            {"limit": LIMIT, "offset": OFFSET, **DUE_FILTERS},
            (),
            lambda a: service.next_due(**_only(a, DUE_ARGS)),
            HOUSEKEEPING,
        ),
        _tool(
            "record_entry",
            "Record that you entered a contest. The next entry is scheduled from its frequency (midnight Zurich).",
            {"id": ID, "note": NOTE, "next_at": NEXT_AT, "final": FINAL, "draw_date": DRAW_DATE},
            ("id",),
            lambda a: service.record_entry(a["id"], **_only(a, entry_fields)),
            WRITE,
        ),
        _tool(
            "record_entries",
            f"Record up to {MAX_BATCH} entries in one call. Items fail independently.",
            {"entries": _batch({"note": NOTE, "next_at": NEXT_AT, "final": FINAL, "draw_date": DRAW_DATE}, ())},
            ("entries",),
            lambda a: service.record_entries(_items(a, "entries", entry_fields)),
            WRITE,
        ),
        _tool(
            "set_status",
            "Change status: active (keep entering), inbox (decide later), needs_user (blocked on a captcha, SMS, QR code; "
            "put the reason in note), awaiting (no more entries, waiting for the draw), won, lost, skipped.",
            {"id": ID, "status": STATUS, "note": NOTE},
            ("id", "status"),
            lambda a: service.set_status(a["id"], a["status"], a.get("note")),
            WRITE,
        ),
        _tool(
            "set_statuses",
            f"Change the status of up to {MAX_BATCH} contests in one call. Items fail independently.",
            {"items": _batch({"status": STATUS, "note": NOTE}, ("status",))},
            ("items",),
            lambda a: service.set_statuses(_items(a, "items", ("status", "note"))),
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
             "entry_method": ENTRY_METHOD, "deadline": DEADLINE, "draw_date": DRAW_DATE, "next_at": NEXT_AT, "source": SOURCE, "tags": TAGS,
             "notes": NOTES},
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
    add_fields = ("prize", "value", "deadline", "draw_date", "frequency", "entry_method", "priority", "notes")
    entry_fields = ("note", "final", "draw_date")
    tools = [
        _tool(
            "check_urls",
            "Which URLs are not tracked yet (normalized, deduplicated).",
            {"urls": URLS},
            ("urls",),
            lambda a: service.check_urls(a["urls"]),
            READ_ONLY,
        ),
        _tool(
            "add_contest",
            "Track a contest (idempotent).",
            {"url": URL, "title": TITLE, "prize": PRIZE, "value": VALUE, "deadline": DEADLINE, "draw_date": DRAW_DATE,
             "frequency": FREQUENCY, "entry_method": ENTRY_METHOD, "priority": PRIORITY, "notes": NOTES},
            ("url", "title"),
            lambda a: service.add_contest(a["url"], a["title"], **_only(a, add_fields)),
            WRITE,
        ),
        _tool(
            "next_due",
            "Contests to enter now, best first (priority, value, deadline).",
            {"limit": LIMIT, "offset": OFFSET, **DUE_FILTERS},
            (),
            lambda a: service.next_due(**_only(a, DUE_ARGS)),
            HOUSEKEEPING,
        ),
        _tool(
            "record_entry",
            "Mark a contest as entered.",
            {"id": ID, "note": NOTE, "final": FINAL, "draw_date": DRAW_DATE},
            ("id",),
            lambda a: service.record_entry(a["id"], **_only(a, entry_fields)),
            WRITE,
        ),
        _tool(
            "record_entries",
            "Mark several contests as entered.",
            {"entries": _batch({"note": NOTE, "final": FINAL, "draw_date": DRAW_DATE}, ())},
            ("entries",),
            lambda a: service.record_entries(_items(a, "entries", entry_fields)),
            WRITE,
        ),
        _tool(
            "set_status",
            "Set won, lost, skipped, awaiting, active or needs_user (captcha/SMS/QR, reason in note).",
            {"id": ID, "status": STATUS, "note": NOTE},
            ("id", "status"),
            lambda a: service.set_status(a["id"], a["status"], a.get("note")),
            WRITE,
        ),
        _tool(
            "set_statuses",
            "Set the status of several contests.",
            {"items": _batch({"status": STATUS, "note": NOTE}, ("status",))},
            ("items",),
            lambda a: service.set_statuses(_items(a, "items", ("status", "note"))),
            WRITE,
        ),
    ]
    return McpServer(f"{NAME}-lite", VERSION, LITE_INSTRUCTIONS, tools)
