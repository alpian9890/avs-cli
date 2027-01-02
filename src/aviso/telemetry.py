"""Numeric-only request events and application traffic accounting."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from aviso.errors import AvsError

COUNTERS = ("requests", "bytes_received", "bytes_sent", "total_elapsed_ms",
            "retries", "redirects", "http_errors", "transport_errors", "partial_measurements")


def empty_counters() -> dict[str, int]:
    return dict.fromkeys(COUNTERS, 0)


def add_counters(target: dict, source: dict) -> None:
    for key in COUNTERS:
        target[key] += source[key]


@dataclass(frozen=True)
class AttemptMetrics:
    bytes_received: int
    bytes_sent: int
    elapsed_ms: int
    status: int | None
    retry: bool = False
    partial: bool = False
    transport_error: bool = False
    completed_at: datetime | None = None

    def counters(self) -> dict[str, int]:
        return {
            "requests": 1, "bytes_received": self.bytes_received, "bytes_sent": self.bytes_sent,
            "total_elapsed_ms": self.elapsed_ms, "retries": int(self.retry),
            "redirects": int(self.status in (301, 302, 303, 307, 308)),
            "http_errors": int(self.status is not None and self.status >= 400),
            "transport_errors": int(self.transport_error), "partial_measurements": int(self.partial),
        }


class UsageTracker:
    def __init__(self, store, command: str, warning: Callable[[str], None] | None = None):
        self.store, self.command = store, command
        self.writer = uuid.uuid4().hex
        self.sequence = 0
        self.pending: list[tuple[int, datetime, dict]] = []
        self.total = empty_counters()
        self.warning = warning or (lambda _message: None)
        self.warned = False

    def record(self, event: AttemptMetrics) -> None:
        self.sequence += 1
        counters = event.counters()
        add_counters(self.total, counters)
        self.pending.append((self.sequence, event.completed_at or datetime.now(timezone.utc), counters))

    def flush(self) -> None:
        if not self.pending:
            return
        snapshot = list(self.pending)
        try:
            self.store.commit(self.writer, self.command, snapshot)
        except (OSError, ValueError, AvsError):
            # Accounting must never cause a second server request.
            if not self.warned:
                self.warning("Statistik jaringan belum tersimpan lengkap; data lama dipertahankan.")
                self.warned = True
            return
        self.pending = self.pending[len(snapshot):]

    def summary(self) -> dict:
        return {"measurement": "http_estimate_v1", **self.total,
                "total_bytes": self.total["bytes_received"] + self.total["bytes_sent"],
                "persisted": not self.pending}
