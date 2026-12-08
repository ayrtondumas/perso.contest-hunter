from unittest.mock import MagicMock

import pytest

from contest_hunter.secret import CachedParameter


class FakeTimer:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def ssm():
    client = MagicMock()
    client.get_parameter.side_effect = [{"Parameter": {"Value": "one"}}, {"Parameter": {"Value": "two"}}]
    return client


@pytest.fixture
def timer():
    return FakeTimer()


@pytest.fixture
def parameter(ssm, timer):
    return CachedParameter(ssm, "/contest-hunter/token", ttl_seconds=300, clock=timer)


def test_value_is_cached_within_ttl(parameter, ssm, timer):
    # given
    parameter()
    timer.now = 299

    # when
    value = parameter()

    # then
    assert value == "one"
    ssm.get_parameter.assert_called_once_with(Name="/contest-hunter/token", WithDecryption=True)


def test_value_is_refreshed_after_ttl(parameter, ssm, timer):
    # given
    parameter()
    timer.now = 300

    # when
    value = parameter()

    # then
    assert value == "two"
