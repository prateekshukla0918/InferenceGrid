from time import monotonic

from inferencegrid.errors import ServiceError


class Throttle:
    """One bounded fixed-window counter set per local API process."""

    def __init__(self) -> None:
        self.window = 0
        self.counts: dict[tuple[str, str], int] = {}

    def check(self, scope: str, subject: str, maximum: int) -> None:
        minute = int(monotonic() // 60)
        if minute != self.window:
            self.counts.clear()
            self.window = minute
        key = (scope, subject)
        count = self.counts.get(key, 0)
        if count >= maximum or (not count and len(self.counts) >= 4096):
            raise ServiceError(429, "RATE_LIMITED", "Try again later.")
        self.counts[key] = count + 1
