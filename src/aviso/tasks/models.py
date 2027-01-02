from __future__ import annotations

from dataclasses import asdict, dataclass, field

from aviso.errors import AvsError


@dataclass(frozen=True)
class Candidate:
    id: str
    kind: str
    duration: int
    title: str = ""
    hash: str = field(default="", repr=False)


@dataclass(frozen=True)
class Lease:
    task_id: str
    kind: str
    duration: int
    initial_delay_ms: int
    target: str = field(repr=False)
    tab_id: str = field(repr=False)
    report_id: str = field(default="", repr=False)
    hash: str = field(default="", repr=False)
    video_id: str = field(default="", repr=False)

    def private_record(self):
        return asdict(self)


@dataclass(frozen=True)
class Outcome:
    accepted: bool
    message: str
    reward: str | None = None


class TaskRejected(AvsError):
    """A known server rejection, without an ambiguous transport outcome."""


class TaskCooldown(AvsError):
    def __init__(self, message: str, seconds: float):
        super().__init__(message)
        self.seconds = seconds


class OutcomeUnknown(AvsError):
    """A start or confirmation must not be replayed automatically."""
