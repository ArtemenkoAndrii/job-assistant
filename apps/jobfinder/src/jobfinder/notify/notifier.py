"""Notifications (ADR-0010): events go to every enabled channel; one failing channel does not stop
the others. Nothing here logs a recipient, a token or a message body (NFR-P6)."""

import logging
from dataclasses import dataclass
from typing import Protocol

from jobfinder.domain.runs import ACTION_TEXT, DEFAULT_ACTION, REASON_TEXT, Reason

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TestMessage:
    """The test message of the email check (#71)."""

    __test__ = False  # not a pytest test class

    subject: str = "Job Finder test message"
    body: str = "This is a test message from Job Finder.\nThe email sender works.\n"


@dataclass(frozen=True)
class RunProblem:
    """A run-level problem (ADR-0014 point 3): the profile, what happened, what to do, the link.

    No vacancy title, company, page text, resume content, token or host is carried (NFR-P6).
    """

    profile_name: str
    run_id: str
    reason: Reason | None
    public_url: str = ""
    what: str = "A run did not finish"

    @property
    def subject(self) -> str:
        return f"[Job Finder] {self.what}: {self.profile_name}"

    @property
    def link(self) -> str:
        base = self.public_url.rstrip("/")
        return f"{base}/runs/{self.run_id}" if base else ""

    @property
    def body(self) -> str:
        happened = REASON_TEXT.get(self.reason, "Something went wrong.") if self.reason else ""
        todo = ACTION_TEXT.get(self.reason, DEFAULT_ACTION) if self.reason else DEFAULT_ACTION
        link = self.link or "Open the Runs page in Job Finder."
        return (
            f'{self.what} for the profile "{self.profile_name}".\n\n'
            f"What happened: {happened}\nWhat to do: {todo}\n\nRun: {link}\n"
        )


@dataclass(frozen=True)
class RunBlocked(RunProblem):
    what: str = "Run blocked"


@dataclass(frozen=True)
class RunStopped(RunProblem):
    what: str = "Run stopped"


@dataclass(frozen=True)
class RunFailed(RunProblem):
    what: str = "Run failed"


Event = TestMessage | RunBlocked | RunStopped | RunFailed


class ChannelError(Exception):
    """A channel could not deliver. `reason` is the code shown to the owner; no values inside."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason.value)
        self.reason = reason


class Channel(Protocol):
    name: str

    def send(self, event: Event, recipient: str) -> None: ...


@dataclass(frozen=True)
class ChannelResult:
    channel: str
    reason: Reason | None  # None means delivered

    @property
    def ok(self) -> bool:
        return self.reason is None


class Notifier:
    def __init__(self, channels: list[Channel]) -> None:
        self._channels = channels

    def notify(self, event: Event, recipient: str) -> list[ChannelResult]:
        results: list[ChannelResult] = []
        for channel in self._channels:
            try:
                channel.send(event, recipient)
                results.append(ChannelResult(channel.name, None))
            except ChannelError as exc:
                results.append(ChannelResult(channel.name, exc.reason))
            except Exception as exc:
                log.warning("channel %s failed: %s", channel.name, type(exc).__name__)
                results.append(ChannelResult(channel.name, Reason.INTERNAL_ERROR))
        return results
