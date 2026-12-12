import hashlib
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

STATUSES = ("inbox", "active", "needs_user", "awaiting", "won", "lost", "expired", "skipped")
CLOSED = ("won", "lost", "expired", "skipped")
UNENTERED = ("inbox", "active", "needs_user")
FREQUENCIES = {"once": None, "daily": 1, "weekly": 7, "monthly": 30}
ENTRY_METHODS = ("web_form", "email", "social", "app", "sms", "phone", "postal", "other")
EDITABLE = ("title", "prize", "value", "priority", "frequency", "entry_method", "deadline", "draw_date", "next_at", "source", "tags", "notes")
SUMMARY = ("id", "title", "url", "prize", "value", "deadline", "draw_date", "priority", "frequency", "entry_method", "entries", "next_at", "status", "reason")
DUE = ("id", "title", "url", "prize", "value", "priority", "status", "deadline", "frequency", "entry_method", "entries", "last_entry_at", "notes")
TRACKING_PREFIXES = (
    "utm_", "fbclid", "gclid", "dclid", "msclkid", "yclid", "ttclid", "twclid", "li_fat_id",
    "mc_", "igshid", "_ga", "_gl", "mkt_tok", "hsa_", "ref",
)
MAX_BATCH = 50
MAX_TEXT = 2000
MAX_DUE_NOTES = 160
ACTIVITY_DAYS = 30


class ContestError(Exception):
    pass


class Repository(Protocol):
    def get(self, contest_id: str) -> dict | None: ...

    def create(self, contest: dict) -> bool: ...

    def save(self, contest: dict) -> None: ...

    def delete(self, contest_id: str) -> None: ...

    def all(self) -> list[dict]: ...

    def add_log(self, contest_id: str, at: str, entry: dict) -> None: ...

    def logs(self, contest_id: str, limit: int) -> list[dict]: ...

    def events_since(self, at: str) -> list[dict]: ...


def _normalize_mailto(url: str, query: str, address: str) -> str:
    address = address.strip().lower()
    if "@" not in address:
        raise ContestError(f"invalid url: {url}")
    subject = sorted((key.lower(), value.strip().lower()) for key, value in parse_qsl(query) if key.lower() == "subject")
    return urlunsplit(("mailto", "", address, urlencode(subject), ""))


def normalize_url(url: str) -> str:
    if not isinstance(url, str):
        raise ContestError(f"invalid url: {url}")
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme == "mailto":
        return _normalize_mailto(url, parts.query, parts.path)
    if scheme not in ("http", "https") or not parts.netloc:
        raise ContestError(f"invalid url: {url}")
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith(TRACKING_PREFIXES)
    )
    host = parts.netloc.lower().removeprefix("www.")
    return urlunsplit(("https", host, parts.path.rstrip("/") or "/", urlencode(query), ""))


def make_id(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode()).hexdigest()[:12]


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_moment(value: str, end_of_day: bool = False) -> datetime:
    try:
        if len(value) == 10:
            return datetime.combine(date.fromisoformat(value), time.max if end_of_day else time.min, tzinfo=timezone.utc)
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ContestError(f"invalid date: {value}") from error
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _last_sunday(year: int, month: int) -> datetime:
    last = date(year, month, 31)
    return datetime.combine(last - timedelta(days=(last.weekday() + 1) % 7), time(1), tzinfo=timezone.utc)


def _zurich_offset(moment: datetime) -> timedelta:
    # EU daylight saving: CEST from 01:00 UTC on the last Sunday of March to 01:00 UTC on the last Sunday of October.
    moment = moment.astimezone(timezone.utc)
    summer = _last_sunday(moment.year, 3) <= moment < _last_sunday(moment.year, 10)
    return timedelta(hours=2 if summer else 1)


def next_reset(now: datetime, days: int) -> datetime:
    local_day = (now + _zurich_offset(now)).date() + timedelta(days=days)
    midnight = datetime.combine(local_day, time.min, tzinfo=timezone.utc)
    return midnight - _zurich_offset(midnight - timedelta(hours=1))


def _integer(value, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ContestError(f"{name} must be an integer between {low} and {high}")
    return value


def _number(value, name: str):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ContestError(f"{name} must be a positive number")
    return value


def _check(key: str, value):
    match key:
        case "status":
            if value not in STATUSES:
                raise ContestError(f"status must be one of: {', '.join(STATUSES)}")
        case "frequency":
            if value not in FREQUENCIES:
                raise ContestError(f"frequency must be one of: {', '.join(FREQUENCIES)}")
        case "entry_method":
            if value not in ENTRY_METHODS:
                raise ContestError(f"entry_method must be one of: {', '.join(ENTRY_METHODS)}")
        case "priority":
            _integer(value, "priority", 1, 5)
        case "value":
            _number(value, "value")
        case "deadline" | "draw_date":
            moment = parse_moment(value, end_of_day=True)
            return value if len(value) == 10 else iso(moment)
        case "next_at":
            return iso(parse_moment(value))
        case "tags":
            if not isinstance(value, list) or not all(isinstance(tag, str) for tag in value):
                raise ContestError("tags must be a list of strings")
            return sorted({tag.strip().lower() for tag in value if tag.strip()}) or None
        case _:
            if not isinstance(value, str):
                raise ContestError(f"{key} must be a string")
            return value.strip()[:MAX_TEXT] or None
    return value


def _validated(fields: dict) -> dict:
    return {key: None if value in (None, "", []) else _check(key, value) for key, value in fields.items()}


def _compact(values: dict) -> dict:
    return {key: value for key, value in values.items() if value not in (None, "", [])}


def _pick(contest: dict, keys: tuple[str, ...]) -> dict:
    return _compact({key: contest.get(key) for key in keys})


def _deadline(contest: dict) -> datetime | None:
    value = contest.get("deadline")
    return parse_moment(value, end_of_day=True) if value else None


def _rank(contest: dict) -> tuple:
    deadline = _deadline(contest) or datetime.max.replace(tzinfo=timezone.utc)
    return -contest.get("priority", 3), -contest.get("value", 0), deadline


def _due_filter(frequency: str | None, min_value, entries_max, deadline_before: str | None) -> Callable[[dict], bool]:
    if frequency is not None:
        _check("frequency", frequency)
    if min_value is not None:
        _number(min_value, "min_value")
    if entries_max is not None:
        _integer(entries_max, "entries_max", 0, 100_000)
    before = parse_moment(deadline_before, end_of_day=True) if deadline_before else None

    def matches(contest: dict) -> bool:
        deadline = _deadline(contest)
        return (
            (frequency is None or contest.get("frequency", "once") == frequency)
            and (min_value is None or contest.get("value", 0) >= min_value)
            and (entries_max is None or int(contest.get("entries", 0)) <= entries_max)
            and (before is None or (deadline is not None and deadline <= before))
        )

    return matches


def _stats(items: list[dict]) -> dict:
    return {
        "total": len(items),
        "by_status": dict(Counter(contest.get("status") for contest in items)),
        "entries": sum(int(contest.get("entries", 0)) for contest in items),
        "won": [_pick(contest, ("id", "title", "prize", "value")) for contest in items if contest.get("status") == "won"],
    }


class ContestService:
    def __init__(self, repository: Repository, clock: Callable[[], datetime]):
        self._repository = repository
        self._clock = clock

    def check_urls(self, urls: list[str], unknown_only: bool = True) -> dict:
        if not isinstance(urls, list) or not urls:
            raise ContestError("urls must be a non-empty list")
        if len(urls) > MAX_BATCH:
            raise ContestError(f"at most {MAX_BATCH} urls per call")
        seen, unknown, known, invalid = set(), [], [], []
        for url in urls:
            try:
                contest_id = make_id(url)
            except ContestError:
                invalid.append(url)
                continue
            if contest_id in seen:
                continue
            seen.add(contest_id)
            contest = self._repository.get(contest_id)
            if contest is None:
                unknown.append(url)
            else:
                known.append({"url": url, **_pick(contest, ("id", "status", "entries", "next_at"))})
        result = {"unknown": unknown, "known_count": len(known)}
        if not unknown_only:
            result["known"] = known
        if invalid:
            result["invalid"] = invalid
        return result

    def add_contest(self, url: str, title: str, **fields) -> dict:
        contest_id = make_id(url)
        defaults = {"status": "active", "frequency": "once", "priority": 3}
        if normalize_url(url).startswith("mailto:"):
            defaults["entry_method"] = "email"
        values = _validated({**defaults, **fields, "title": title})
        if not values.get("title"):
            raise ContestError("title is required")
        now = iso(self._clock())
        contest = _compact({"id": contest_id, "url": url.strip(), **values, "entries": 0, "created_at": now, "updated_at": now})
        contest["entries"] = 0
        if contest["status"] == "active":
            contest.setdefault("next_at", now)
        else:
            contest.pop("next_at", None)
        if not self._repository.create(contest):
            existing = self._repository.get(contest_id) or {}
            return {"id": contest_id, "duplicate": True, **_pick(existing, ("status",))}
        return {"id": contest_id, "duplicate": False, **_pick(contest, ("status", "next_at"))}

    def get_contest(self, contest_id: str, history: bool = False) -> dict:
        contest = self._require(contest_id)
        if history:
            contest["history"] = self._repository.logs(contest_id, 20)
        return contest

    def update_contest(self, contest_id: str, changes: dict) -> dict:
        if not changes:
            raise ContestError("nothing to update")
        unknown = set(changes) - set(EDITABLE)
        if unknown:
            raise ContestError(f"cannot update: {', '.join(sorted(unknown))}")
        contest = self._require(contest_id)
        for key, value in _validated(changes).items():
            if value is None:
                contest.pop(key, None)
            else:
                contest[key] = value
        if not contest.get("title"):
            raise ContestError("title cannot be empty")
        contest["updated_at"] = iso(self._clock())
        self._repository.save(contest)
        return _pick(contest, SUMMARY)

    def list_contests(self, status: str | None = None, tag: str | None = None, query: str | None = None, limit: int = 20, offset: int = 0) -> dict:
        limit = _integer(limit, "limit", 1, 100)
        offset = _integer(offset, "offset", 0, 100_000)
        items = self._repository.all()
        if status:
            _check("status", status)
            items = [contest for contest in items if contest.get("status") == status]
        if tag:
            items = [contest for contest in items if tag.strip().lower() in contest.get("tags", [])]
        if query:
            needle = query.lower()
            items = [
                contest
                for contest in items
                if any(needle in str(contest.get(field, "")).lower() for field in ("title", "prize", "notes", "url", "source"))
            ]
        items.sort(key=_rank)
        return {"total": len(items), "items": [_pick(contest, SUMMARY) for contest in items[offset : offset + limit]]}

    def next_due(
        self,
        limit: int = 5,
        offset: int = 0,
        frequency: str | None = None,
        min_value=None,
        entries_max: int | None = None,
        deadline_before: str | None = None,
        full_notes: bool = False,
    ) -> dict:
        limit = _integer(limit, "limit", 1, 50)
        offset = _integer(offset, "offset", 0, 100_000)
        matches = _due_filter(frequency, min_value, entries_max, deadline_before)
        now = self._clock()
        due, upcoming, expired = [], [], 0
        for contest in self._repository.all():
            if contest.get("status") not in UNENTERED:
                continue
            deadline = _deadline(contest)
            if deadline and deadline < now:
                contest["status"] = "expired"
                contest.pop("next_at", None)
                contest["updated_at"] = iso(now)
                self._repository.save(contest)
                expired += 1
                continue
            if contest["status"] != "active" or not matches(contest):
                continue
            next_at = contest.get("next_at")
            if next_at is None or parse_moment(next_at) <= now:
                due.append(contest)
            else:
                upcoming.append(next_at)
        due.sort(key=_rank)
        page = due[offset : offset + limit]
        result = {"due": [self._due_summary(contest, full_notes) for contest in page], "remaining": max(0, len(due) - offset - limit)}
        if upcoming:
            result["wake_at"] = min(upcoming)
        if expired:
            result["expired"] = expired
        return result

    def record_entry(
        self, contest_id: str, note: str | None = None, next_at: str | None = None, final: bool = False, draw_date: str | None = None
    ) -> dict:
        contest = self._require(contest_id)
        if contest.get("status") in CLOSED:
            raise ContestError(f"contest {contest_id} is {contest['status']}")
        if draw_date:
            contest["draw_date"] = _check("draw_date", draw_date)
        now = self._clock()
        contest["entries"] = int(contest.get("entries", 0)) + 1
        contest["last_entry_at"] = iso(now)
        contest.pop("reason", None)
        days = FREQUENCIES[contest.get("frequency", "once")]
        upcoming = parse_moment(next_at) if next_at else (next_reset(now, days) if days else None)
        deadline = _deadline(contest)
        if final or upcoming is None or (deadline and upcoming > deadline):
            contest["status"] = "awaiting"
            contest.pop("next_at", None)
        else:
            contest["status"] = "active"
            contest["next_at"] = iso(upcoming)
        contest["updated_at"] = iso(now)
        self._repository.save(contest)
        self._log(contest_id, "entry", note)
        return _pick(contest, ("id", "status", "entries", "next_at"))

    def record_entries(self, entries: list[dict]) -> dict:
        return self._each(entries, ("note", "next_at", "final", "draw_date"), (), self.record_entry)

    def set_status(self, contest_id: str, status: str, note: str | None = None) -> dict:
        _check("status", status)
        contest = self._require(contest_id)
        now = iso(self._clock())
        contest["status"] = status
        if status == "active":
            contest.setdefault("next_at", now)
        else:
            contest.pop("next_at", None)
        reason = _check("reason", note) if status == "needs_user" and note else None
        if reason:
            contest["reason"] = reason
        else:
            contest.pop("reason", None)
        contest["updated_at"] = now
        self._repository.save(contest)
        self._log(contest_id, status, note)
        return _pick(contest, ("id", "status", "next_at", "reason"))

    def set_statuses(self, items: list[dict]) -> dict:
        return self._each(items, ("status", "note"), ("status",), self.set_status)

    def log_event(self, contest_id: str, message: str) -> dict:
        self._require(contest_id)
        self._log(contest_id, "note", _check("message", message))
        return {"id": contest_id, "logged": True}

    def delete_contest(self, contest_id: str) -> dict:
        self._require(contest_id)
        self._repository.delete(contest_id)
        return {"id": contest_id, "deleted": True}

    def stats(self) -> dict:
        return _stats(self._repository.all())

    def snapshot(self) -> dict:
        now = self._clock()
        items = sorted(self._repository.all(), key=_rank)
        return {"generated_at": iso(now), "stats": _stats(items), "activity": self._activity(items, now), "contests": items}

    def _activity(self, items: list[dict], now: datetime) -> list[dict]:
        today = now.astimezone(timezone.utc).date()
        days = [today - timedelta(days=offset) for offset in range(ACTIVITY_DAYS - 1, -1, -1)]
        buckets = {day.isoformat(): {"date": day.isoformat(), "entries": 0, "found": 0, "won": 0} for day in days}
        for contest in items:
            bucket = buckets.get(str(contest.get("created_at", ""))[:10])
            if bucket:
                bucket["found"] += 1
        since = datetime.combine(days[0], time.min, tzinfo=timezone.utc)
        for event in self._repository.events_since(iso(since)):
            bucket = buckets.get(str(event.get("at", ""))[:10])
            if bucket and event.get("kind") == "entry":
                bucket["entries"] += 1
            elif bucket and event.get("kind") == "won":
                bucket["won"] += 1
        return list(buckets.values())

    def _each(self, items: list[dict], fields: tuple[str, ...], required: tuple[str, ...], action: Callable[..., dict]) -> dict:
        if not isinstance(items, list) or not items:
            raise ContestError("items must be a non-empty list")
        if len(items) > MAX_BATCH:
            raise ContestError(f"at most {MAX_BATCH} items per call")
        results = []
        for item in items:
            contest_id = item.get("id") if isinstance(item, dict) else None
            try:
                results.append(action(contest_id, **self._item_fields(item, fields, required)))
            except ContestError as error:
                results.append(_compact({"id": contest_id, "error": str(error)}))
        failed = sum("error" in result for result in results)
        return {"ok": len(results) - failed, "failed": failed, "results": results}

    @staticmethod
    def _item_fields(item, fields: tuple[str, ...], required: tuple[str, ...]) -> dict:
        if not isinstance(item, dict) or not item.get("id"):
            raise ContestError("each item must be an object with an id")
        unknown = set(item) - {"id", *fields}
        if unknown:
            raise ContestError(f"unknown field(s): {', '.join(sorted(unknown))}")
        missing = [key for key in required if item.get(key) in (None, "")]
        if missing:
            raise ContestError(f"missing field(s): {', '.join(missing)}")
        return {key: item[key] for key in fields if key in item}

    def _require(self, contest_id: str) -> dict:
        contest = self._repository.get(contest_id) if isinstance(contest_id, str) else None
        if contest is None:
            raise ContestError(f"unknown contest: {contest_id}")
        return contest

    @staticmethod
    def _due_summary(contest: dict, full_notes: bool) -> dict:
        summary = _pick(contest, DUE)
        notes = summary.get("notes")
        if notes and not full_notes and len(notes) > MAX_DUE_NOTES:
            summary["notes"] = notes[:MAX_DUE_NOTES].rstrip() + "…"
        return summary

    def _log(self, contest_id: str, kind: str, note: str | None) -> None:
        self._repository.add_log(contest_id, iso(self._clock()), _compact({"kind": kind, "note": note}))
