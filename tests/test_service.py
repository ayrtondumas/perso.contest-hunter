from datetime import timedelta

import pytest

from contest_hunter.service import ContestError, make_id, normalize_url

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


def test_check_urls_reports_known_unknown_and_invalid(service):
    # given
    added = service.add_contest(URL, "Win a bike")

    # when
    result = service.check_urls([URL, "https://other.com/x", "nope"])

    # then
    assert result["results"][0] == {"url": URL, "known": True, "id": added["id"], "status": "active", "entries": 0, "next_at": "2026-12-08T12:00:00Z"}
    assert result["results"][1] == {"url": "https://other.com/x", "known": False}
    assert "error" in result["results"][2]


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
    assert result["wake_at"] == "2026-12-09T12:00:00Z"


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
    assert result == {"id": added["id"], "status": "active", "entries": 1, "next_at": "2026-12-09T12:00:00Z"}
    assert repository.events[-1] == {"id": added["id"], "at": "2026-12-08T12:00:00Z", "kind": "entry", "note": "done"}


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
