"""Debug logging that is also kept in memory for the diagnostics download.

Nothing secret is ever passed in here: no mesh name or password, no local key
and no session key. Addresses are shortened to their last two bytes.
"""

from __future__ import annotations

from collections import Counter, deque
from datetime import UTC, datetime
import logging
from typing import Any

HISTORY_SIZE = 150


def short_address(address: str) -> str:
    """Keep enough of an address to tell devices apart in a log."""
    return f"…{address[-5:]}" if len(address) > 5 else address


class Trace:
    """Log events for one device and remember the most recent ones."""

    def __init__(self, logger: logging.Logger, label: str) -> None:
        """Initialise the trace."""
        self._logger = logger
        self.label = label
        self.history: deque[str] = deque(maxlen=HISTORY_SIZE)
        self.counters: Counter[str] = Counter()
        self.last_error: str | None = None

    def event(
        self,
        message: str,
        *args: Any,
        level: int = logging.DEBUG,
        count: str | None = None,
    ) -> None:
        """Record one event."""
        text = message % args if args else message
        stamp = datetime.now(UTC).isoformat(timespec="milliseconds")
        self.history.append(f"{stamp} {text}")
        if count:
            self.counters[count] += 1
        if level >= logging.WARNING:
            self.last_error = f"{stamp} {text}"
        self._logger.log(level, "[%s] %s", self.label, text)

    def as_dict(self) -> dict[str, Any]:
        """Return what goes into the diagnostics file."""
        return {
            "counters": dict(self.counters),
            "last_error": self.last_error,
            "recent_events": list(self.history),
        }


class SecretFilter(logging.Filter):
    """Keep secrets out of a third-party library's debug output."""

    # Lines that print key material whatever the key is.
    _DROP = ("session key", "nonce", "Session IV", "local key")

    def __init__(self) -> None:
        """Initialise the filter."""
        super().__init__()
        self._secrets: set[str] = set()

    def add(self, secret: str) -> None:
        """Hide this value wherever it appears."""
        if secret:
            self._secrets.add(secret)

    def filter(self, record: logging.LogRecord) -> bool:
        """Drop key-material lines and mask known secrets."""
        try:
            text = record.getMessage()
        except Exception:  # noqa: BLE001 - a bad record shouldn't break logging
            return True
        if any(marker in text for marker in self._DROP):
            return False
        masked = text
        for secret in self._secrets:
            masked = masked.replace(secret, "**REDACTED**")
        if masked != text:
            record.msg, record.args = masked, None
        return True

    def attach(self, prefix: str) -> None:
        """Attach to the logger and every child logger that exists already."""
        names = [prefix] + [
            name
            for name in logging.Logger.manager.loggerDict
            if name.startswith(f"{prefix}.")
        ]
        for name in names:
            logger = logging.getLogger(name)
            if self not in logger.filters:
                logger.addFilter(self)
