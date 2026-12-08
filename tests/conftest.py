from datetime import datetime, timezone

import pytest

from contest_hunter.service import ContestService

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


class FakeRepository:
    def __init__(self):
        self.items: dict[str, dict] = {}
        self.events: list[dict] = []

    def get(self, contest_id):
        item = self.items.get(contest_id)
        return dict(item) if item else None

    def create(self, contest):
        if contest["id"] in self.items:
            return False
        self.items[contest["id"]] = dict(contest)
        return True

    def save(self, contest):
        self.items[contest["id"]] = dict(contest)

    def delete(self, contest_id):
        self.items.pop(contest_id, None)
        self.events = [event for event in self.events if event["id"] != contest_id]

    def all(self):
        return [dict(item) for item in self.items.values()]

    def add_log(self, contest_id, at, entry):
        self.events.append({"id": contest_id, "at": at, **entry})

    def logs(self, contest_id, limit):
        return [event for event in reversed(self.events) if event["id"] == contest_id][:limit]

    def events_since(self, at):
        return [{"at": event["at"], "kind": event["kind"]} for event in self.events if event["at"] >= at]


class FakeClock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


@pytest.fixture
def repository():
    return FakeRepository()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def service(repository, clock):
    return ContestService(repository, clock)
