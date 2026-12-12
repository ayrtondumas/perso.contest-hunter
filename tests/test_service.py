from datetime import datetime, timedelta, timezone

import pytest

from contest_hunter.service import ContestError, make_id, next_reset, normalize_url

URL = "https://example.com/win"


def test_normalize_url_ignores_tracking_case_www_and_trailing_slash():
    # given
    messy = "http://WWW.Example.com/win/?utm_source=x&b=2&ref=abc&a=1#top"

    # when
    normalized = normalize_url(messy)

    # then
    assert normalized == "https://example.com/win?a=1&b=2"
    assert make_id(messy) == make_id("https://example.com/win?a=1&b=2")


def test_normalize_url_rejects_non_http():
    # given
    url = "ftp://example.com/win"

    # when / then
    with pytest.raises(ContestError):
        normalize_url(url)


def test_add_contest_defaults_to_active_and_due_now(service, repository):
    # given
    url = URL

    # when
    result = service.add_contest(url, "Win a bike", prize="Bike", value=800)

    # then
    assert result == {"id": make_id(URL), "duplicate": False, "status": "active", "next_at": "2026-12-08T12:00:00Z"}
    stored = repository.items[make_id(URL)]
    assert stored["entries"] == 0
    assert stored["frequency"] == "once"
    assert stored["priority"] == 3


def test_add_contest_is_idempotent(service):
    # given
    service.add_contest(URL, "Win a bike")

    # when
    result = service.add_contest(URL + "/?utm_campaign=x", "Win a bike again")

    # then
    assert result == {"id": make_id(URL), "duplicate": True, "status": "active"}


def test_add_contest_in_inbox_has_no_schedule(service, repository):
    # given
    url = URL

    # when
    result = service.add_contest(url, "Win a bike", status="inbox")

    # then
    assert "next_at" not in result
    assert "next_at" not in repository.items[make_id(URL)]


@pytest.mark.parametrize(
    "fields",
    [{"priority": 9}, {"priority": "3"}, {"frequency": "hourly"}, {"value": -1}, {"deadline": "soon"}, {"tags": "a"}],
)
def test_add_contest_rejects_invalid_fields(service, fields):
    # given
    url = URL

    # when / then
    with pytest.raises(ContestError):
        service.add_contest(url, "Win a bike", **fields)


def test_normalize_url_accepts_mailto(service):
    # given
    messy = "mailto:Contest@Radio.ch?subject=Concours%20NOEL&body=hello"

    # when
    normalized = normalize_url(messy)

    # then
    assert normalized == "mailto:contest@radio.ch?subject=concours+noel"


def test_add_contest_mailto_defaults_entry_method_to_email(service, repository):
    # given
    url = "mailto:contest@radio.ch?subject=Noel"

    # when
    added = service.add_contest(url, "Radio contest")

    # then
    assert repository.items[added["id"]]["entry_method"] == "email"


def test_check_urls_returns_only_unknown_urls(service):
    # given
    service.add_contest(URL, "Win a bike")

    # when
    result = service.check_urls(["http://www.example.com/win/#rules", "https://other.com/x", "https://other.com/x/?utm_source=a", "nope"])

    # then
    assert result == {"unknown": ["https://other.com/x"], "known_count": 1, "invalid": ["nope"]}


def test_check_urls_can_include_known_details(service):
    # given
    added = service.add_contest(URL, "Win a bike")

    # when
    result = service.check_urls([URL], unknown_only=False)

    # then
    assert result["known"] == [{"url": URL, "id": added["id"], "status": "active", "entries": 0, "next_at": "2026-12-08T12:00:00Z"}]


def test_check_urls_rejects_string(service):
    # given
    urls = URL

    # when / then
    with pytest.raises(ContestError):
        service.check_urls(urls)


def test_next_due_ranks_by_priority_then_deadline(service):
    # given
    low = service.add_contest("https://a.com/1", "Low", priority=1)
    late = service.add_contest("https://a.com/2", "Late", priority=5, deadline="2027-03-01")
    soon = service.add_contest("https://a.com/3", "Soon", priority=5, deadline="2026-12-20")

    # when
    result = service.next_due(limit=2)

    # then
    assert [item["id"] for item in result["due"]] == [soon["id"], late["id"]]
    assert result["remaining"] == 1
    assert low["id"] not in [item["id"] for item in result["due"]]


def test_next_due_skips_future_entries_and_reports_wake_at(service, clock):
    # given
    added = service.add_contest(URL, "Daily", frequency="daily")
    service.record_entry(added["id"])

    # when
    result = service.next_due()

    # then
    assert result["due"] == []
    assert result["wake_at"] == "2026-12-08T23:00:00Z"


def test_next_due_expires_contests_past_deadline(service, repository, clock):
    # given
    added = service.add_contest(URL, "Old", deadline="2026-12-07")

    # when
    result = service.next_due()

    # then
    assert result == {"due": [], "remaining": 0, "expired": 1}
    assert repository.items[added["id"]]["status"] == "expired"


def test_next_due_keeps_contest_until_end_of_deadline_day(service):
    # given
    added = service.add_contest(URL, "Today", deadline="2026-12-08")

    # when
    result = service.next_due()

    # then
    assert [item["id"] for item in result["due"]] == [added["id"]]


def test_record_entry_daily_reschedules(service, repository):
    # given
    added = service.add_contest(URL, "Daily", frequency="daily")

    # when
    result = service.record_entry(added["id"], note="done")

    # then
    assert result == {"id": added["id"], "status": "active", "entries": 1, "next_at": "2026-12-08T23:00:00Z"}
    assert repository.events[-1] == {"id": added["id"], "at": "2026-12-08T12:00:00Z", "kind": "entry", "note": "done"}


@pytest.mark.parametrize(
    ("now", "days", "expected"),
    [
        (datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc), 1, "2026-12-08T23:00:00+00:00"),
        (datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc), 1, "2026-12-09T23:00:00+00:00"),
        (datetime(2026, 7, 1, 19, 0, tzinfo=timezone.utc), 1, "2026-07-01T22:00:00+00:00"),
        (datetime(2026, 3, 28, 12, 0, tzinfo=timezone.utc), 1, "2026-03-28T23:00:00+00:00"),
        (datetime(2026, 3, 29, 12, 0, tzinfo=timezone.utc), 1, "2026-03-29T22:00:00+00:00"),
        (datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc), 1, "2026-10-24T22:00:00+00:00"),
        (datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc), 1, "2026-10-25T23:00:00+00:00"),
        (datetime(2026, 12, 7, 19, 0, tzinfo=timezone.utc), 7, "2026-12-13T23:00:00+00:00"),
    ],
)
def test_next_reset_is_midnight_zurich(now, days, expected):
    # given
    moment = now

    # when
    reset = next_reset(moment, days)

    # then
    assert reset.isoformat() == expected


def test_evening_daily_entry_is_due_for_next_day_run(service, clock):
    # given
    clock.now = datetime(2026, 12, 8, 19, 30, tzinfo=timezone.utc)
    added = service.add_contest(URL, "Daily", frequency="daily")
    service.record_entry(added["id"])
    clock.now = datetime(2026, 12, 9, 12, 30, tzinfo=timezone.utc)

    # when
    result = service.next_due()

    # then
    assert [item["id"] for item in result["due"]] == [added["id"]]


def test_next_due_ranks_by_value_within_priority(service):
    # given
    cheap = service.add_contest("https://a.com/1", "Cheap", priority=4, value=10, deadline="2026-12-10")
    rich = service.add_contest("https://a.com/2", "Rich", priority=4, value=5000, deadline="2027-06-01")

    # when
    result = service.next_due()

    # then
    assert [item["id"] for item in result["due"]] == [rich["id"], cheap["id"]]


def test_next_due_returns_ranking_fields_and_truncates_notes(service, clock):
    # given
    added = service.add_contest(URL, "Bike", value=800, priority=4, frequency="daily", notes="x" * 500)
    service.record_entry(added["id"])
    clock.now += timedelta(days=1)

    # when
    item = service.next_due()["due"][0]

    # then
    assert item["value"] == 800
    assert item["priority"] == 4
    assert item["status"] == "active"
    assert item["last_entry_at"] == "2026-12-08T12:00:00Z"
    assert len(item["notes"]) == 161
    assert item["notes"].endswith("…")


def test_next_due_full_notes(service):
    # given
    service.add_contest(URL, "Bike", notes="x" * 500)

    # when
    item = service.next_due(full_notes=True)["due"][0]

    # then
    assert item["notes"] == "x" * 500


def test_next_due_filters(service):
    # given
    service.add_contest("https://a.com/1", "Cheap daily", frequency="daily", value=10)
    rich = service.add_contest("https://a.com/2", "Rich daily", frequency="daily", value=900, deadline="2026-12-20")
    service.add_contest("https://a.com/3", "Rich once", value=900, deadline="2026-12-20")
    service.add_contest("https://a.com/4", "Rich late", frequency="daily", value=900, deadline="2027-02-01")

    # when
    result = service.next_due(frequency="daily", min_value=100, entries_max=0, deadline_before="2026-12-31")

    # then
    assert [item["id"] for item in result["due"]] == [rich["id"]]
    assert result["remaining"] == 0


def test_next_due_paginates(service):
    # given
    ids = [service.add_contest(f"https://a.com/{n}", f"C{n}", value=n)["id"] for n in range(5)]

    # when
    result = service.next_due(limit=2, offset=2)

    # then
    assert [item["id"] for item in result["due"]] == [ids[2], ids[1]]
    assert result["remaining"] == 1


def test_next_due_rejects_invalid_filter(service):
    # given
    filters = {"min_value": -5}

    # when / then
    with pytest.raises(ContestError):
        service.next_due(**filters)


def test_record_entries_batches_and_isolates_failures(service, repository):
    # given
    first = service.add_contest("https://a.com/1", "One")
    second = service.add_contest("https://a.com/2", "Two", frequency="daily")

    # when
    result = service.record_entries([{"id": first["id"]}, {"id": second["id"], "note": "ok"}, {"id": "missing"}, {"note": "no id"}])

    # then
    assert result["ok"] == 2
    assert result["failed"] == 2
    assert result["results"][0]["status"] == "awaiting"
    assert result["results"][1]["status"] == "active"
    assert result["results"][2] == {"id": "missing", "error": "unknown contest: missing"}
    assert repository.items[second["id"]]["entries"] == 1


def test_record_entries_rejects_oversized_batch(service):
    # given
    entries = [{"id": "x"}] * 51

    # when / then
    with pytest.raises(ContestError):
        service.record_entries(entries)


def test_set_statuses_batches(service):
    # given
    won = service.add_contest("https://a.com/1", "One")
    lost = service.add_contest("https://a.com/2", "Two")

    # when
    result = service.set_statuses([{"id": won["id"], "status": "won"}, {"id": lost["id"], "status": "lost"}, {"id": lost["id"]}])

    # then
    assert [item.get("status") for item in result["results"]] == ["won", "lost", None]
    assert result["results"][2]["error"] == "missing field(s): status"


def test_needs_user_keeps_reason_and_leaves_due_list(service, repository):
    # given
    added = service.add_contest(URL, "Captcha", frequency="daily")

    # when
    result = service.set_status(added["id"], "needs_user", note="SMS code required")

    # then
    assert result == {"id": added["id"], "status": "needs_user", "reason": "SMS code required"}
    assert service.next_due()["due"] == []


def test_needs_user_reason_cleared_after_entry(service, repository):
    # given
    added = service.add_contest(URL, "Captcha", frequency="daily")
    service.set_status(added["id"], "needs_user", note="QR code")

    # when
    service.record_entry(added["id"])

    # then
    assert "reason" not in repository.items[added["id"]]
    assert repository.items[added["id"]]["status"] == "active"


def test_needs_user_expires_after_deadline(service, repository, clock):
    # given
    added = service.add_contest(URL, "Captcha", deadline="2026-12-08")
    service.set_status(added["id"], "needs_user", note="captcha")
    clock.now += timedelta(days=1)

    # when
    result = service.next_due()

    # then
    assert result["expired"] == 1
    assert repository.items[added["id"]]["status"] == "expired"


def test_record_entry_once_marks_awaiting(service):
    # given
    added = service.add_contest(URL, "Once")

    # when
    result = service.record_entry(added["id"])

    # then
    assert result == {"id": added["id"], "status": "awaiting", "entries": 1}


def test_record_entry_stops_when_next_entry_is_after_deadline(service):
    # given
    added = service.add_contest(URL, "Weekly", frequency="weekly", deadline="2026-12-10")

    # when
    result = service.record_entry(added["id"])

    # then
    assert result["status"] == "awaiting"


def test_record_entry_honours_next_at_override(service):
    # given
    added = service.add_contest(URL, "Daily", frequency="daily")

    # when
    result = service.record_entry(added["id"], next_at="2026-12-08T18:00:00+01:00")

    # then
    assert result["next_at"] == "2026-12-08T17:00:00Z"


def test_record_entry_rejects_closed_contest(service):
    # given
    added = service.add_contest(URL, "Won")
    service.set_status(added["id"], "won")

    # when / then
    with pytest.raises(ContestError):
        service.record_entry(added["id"])


def test_set_status_skipped_clears_schedule_and_logs(service, repository):
    # given
    added = service.add_contest(URL, "Meh")

    # when
    result = service.set_status(added["id"], "skipped", note="requires purchase")

    # then
    assert result == {"id": added["id"], "status": "skipped"}
    assert repository.events[-1]["kind"] == "skipped"


def test_set_status_active_schedules_now(service, clock):
    # given
    added = service.add_contest(URL, "Later", status="inbox")
    clock.now += timedelta(hours=1)

    # when
    result = service.set_status(added["id"], "active")

    # then
    assert result["next_at"] == "2026-12-08T13:00:00Z"


def test_update_contest_edits_and_clears_fields(service):
    # given
    added = service.add_contest(URL, "Bike", prize="Bike", notes="UK only")

    # when
    result = service.update_contest(added["id"], {"priority": 5, "notes": "", "tags": ["Bikes", "bikes", " eu "]})

    # then
    assert result["priority"] == 5
    assert "notes" not in service.get_contest(added["id"])
    assert service.get_contest(added["id"])["tags"] == ["bikes", "eu"]


def test_update_contest_rejects_unknown_field(service):
    # given
    added = service.add_contest(URL, "Bike")

    # when / then
    with pytest.raises(ContestError):
        service.update_contest(added["id"], {"entries": 99})


def test_unknown_contest_raises(service):
    # given
    contest_id = "missing"

    # when / then
    with pytest.raises(ContestError):
        service.get_contest(contest_id)


def test_list_contests_filters_by_status_and_query(service):
    # given
    service.add_contest("https://a.com/1", "Win a bike")
    skipped = service.add_contest("https://a.com/2", "Win a car")
    service.set_status(skipped["id"], "skipped")

    # when
    result = service.list_contests(status="active", query="win")

    # then
    assert result["total"] == 1
    assert result["items"][0]["title"] == "Win a bike"


def test_get_contest_with_history(service):
    # given
    added = service.add_contest(URL, "Bike")
    service.log_event(added["id"], "confirmation email received")

    # when
    contest = service.get_contest(added["id"], history=True)

    # then
    assert contest["history"][0]["note"] == "confirmation email received"


def test_delete_contest(service, repository):
    # given
    added = service.add_contest(URL, "Bike")

    # when
    service.delete_contest(added["id"])

    # then
    assert repository.items == {}


def test_stats(service):
    # given
    won = service.add_contest("https://a.com/1", "Bike", prize="Bike", value=800)
    service.record_entry(won["id"])
    service.set_status(won["id"], "won")
    service.add_contest("https://a.com/2", "Car")

    # when
    result = service.stats()

    # then
    assert result == {
        "total": 2,
        "by_status": {"won": 1, "active": 1},
        "entries": 1,
        "won": [{"id": won["id"], "title": "Bike", "prize": "Bike", "value": 800}],
    }


def test_snapshot_reports_daily_activity(service, clock):
    # given
    clock.now -= timedelta(days=1)
    yesterday = service.add_contest("https://a.com/1", "Bike", frequency="daily")
    service.record_entry(yesterday["id"])
    clock.now += timedelta(days=1)
    service.record_entry(yesterday["id"])
    today = service.add_contest("https://a.com/2", "Car")
    service.record_entry(today["id"])
    service.set_status(today["id"], "won")

    # when
    activity = service.snapshot()["activity"]

    # then
    assert len(activity) == 30
    assert activity[-1] == {"date": "2026-12-08", "entries": 2, "found": 1, "won": 1}
    assert activity[-2] == {"date": "2026-12-07", "entries": 1, "found": 1, "won": 0}
    assert activity[0]["date"] == "2026-11-09"


def test_snapshot_ignores_activity_older_than_window(service, clock):
    # given
    clock.now -= timedelta(days=45)
    old = service.add_contest("https://a.com/old", "Old")
    service.record_entry(old["id"])
    clock.now += timedelta(days=45)

    # when
    activity = service.snapshot()["activity"]

    # then
    assert sum(day["entries"] + day["found"] for day in activity) == 0


def test_add_contest_keeps_draw_date(service, repository):
    # given
    url = URL

    # when
    added = service.add_contest(url, "Bike", deadline="2026-12-20", draw_date="2026-12-22T10:00:00+01:00")

    # then
    assert repository.items[added["id"]]["draw_date"] == "2026-12-22T09:00:00Z"


def test_add_contest_rejects_invalid_draw_date(service):
    # given
    draw_date = "after christmas"

    # when / then
    with pytest.raises(ContestError):
        service.add_contest(URL, "Bike", draw_date=draw_date)


def test_record_entries_sets_draw_date(service, repository):
    # given
    added = service.add_contest(URL, "Bike")

    # when
    service.record_entries([{"id": added["id"], "draw_date": "2027-01-05"}])

    # then
    assert repository.items[added["id"]]["draw_date"] == "2027-01-05"
    assert repository.items[added["id"]]["status"] == "awaiting"


def test_update_contest_sets_draw_date(service):
    # given
    added = service.add_contest(URL, "Bike")

    # when
    result = service.update_contest(added["id"], {"draw_date": "2027-01-05"})

    # then
    assert result["draw_date"] == "2027-01-05"
