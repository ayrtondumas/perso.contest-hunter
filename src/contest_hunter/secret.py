import time
from typing import Callable


class CachedParameter:
    def __init__(self, ssm, name: str, ttl_seconds: float, clock: Callable[[], float] = time.monotonic):
        self._ssm = ssm
        self._name = name
        self._ttl = ttl_seconds
        self._clock = clock
        self._value: str | None = None
        self._expires_at = 0.0

    def __call__(self) -> str:
        now = self._clock()
        if self._value is None or now >= self._expires_at:
            self._value = self._ssm.get_parameter(Name=self._name, WithDecryption=True)["Parameter"]["Value"]
            self._expires_at = now + self._ttl
        return self._value
