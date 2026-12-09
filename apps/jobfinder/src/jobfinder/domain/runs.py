"""Validation runs (spec #71): kinds, statuses, reason codes and the card text for each reason."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

RETENTION = timedelta(
    days=30
)  # a validation record is operational; ADR-0007 caps runs at 12 months
RETENTION_SEARCH = timedelta(days=365)  # a search run and its vacancies: 12 months (ADR-0007)
TRIGGER_VALIDATION = "validation"
TRIGGER_MANUAL = "manual"


class RunKind(StrEnum):
    A1_CHECK = "a1_check"
    EMAIL_TEST = "email_test"
    SEARCH = "search"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"
    BLOCKED = "blocked"


ACTIVE = frozenset({RunStatus.QUEUED, RunStatus.RUNNING})


class Reason(StrEnum):
    A1_NOT_CONFIGURED = "a1_not_configured"
    A1_UNREACHABLE = "a1_unreachable"
    A1_AUTH = "a1_auth"
    BROWSER_TOOL_ERROR = "browser_tool_error"
    LOGIN_WALL = "login_wall"
    CHALLENGE = "challenge"
    EMPTY_SNAPSHOT = "empty_snapshot"
    DAILY_LIMIT = "daily_limit"
    OFF_POLICY = "off_policy"
    EMAIL_NOT_CONFIGURED = "email_not_configured"
    EMAIL_AUTH = "email_auth"
    EMAIL_SEND_FAILED = "email_send_failed"
    NO_NOTIFICATION_EMAIL = "no_notification_email"
    WORKER_CRASHED = "worker_crashed"
    LEASE_LOST = "lease_lost"
    INTERNAL_ERROR = "internal_error"
    BUDGET = "budget"
    PROFILE_DELETED = "profile_deleted"
    NO_POSITIONS = "no_positions"
    ALL_VACANCIES_FAILED = "all_vacancies_failed"
    DOSSIER_FAILED = "dossier_failed"
    RESUME_FAILED = "resume_failed"


REASON_TEXT: dict[Reason, str] = {
    Reason.A1_NOT_CONFIGURED: "A-1 is not configured.",
    Reason.A1_UNREACHABLE: "A-1 did not answer. Is the home server running?",
    Reason.A1_AUTH: "A-1 refused the service token.",
    Reason.BROWSER_TOOL_ERROR: "A-1 answered with an error from a browser tool.",
    Reason.LOGIN_WALL: "LinkedIn asked for a sign-in. Sign in to A-1's browser again.",
    Reason.CHALLENGE: "LinkedIn showed a human check. Try again later.",
    Reason.EMPTY_SNAPSHOT: "The page came back empty.",
    Reason.DAILY_LIMIT: "The daily page-load limit is reached.",
    Reason.OFF_POLICY: "The browser went to a page that is not allowed.",
    Reason.EMAIL_NOT_CONFIGURED: "The email sender is not configured.",
    Reason.EMAIL_AUTH: "Gmail refused the sender's credential. It needs a new consent.",
    Reason.EMAIL_SEND_FAILED: "Gmail could not send the message.",
    Reason.NO_NOTIFICATION_EMAIL: "No notification email is saved yet.",
    Reason.WORKER_CRASHED: "The worker stopped during the check.",
    Reason.LEASE_LOST: "The worker lost its lock and stopped.",
    Reason.INTERNAL_ERROR: "Something went wrong in the worker.",
    Reason.BUDGET: "The monthly language-model budget is reached.",
    Reason.PROFILE_DELETED: "The profile was deleted while the run was going.",
    Reason.NO_POSITIONS: "The profile has no position to search for.",
    Reason.ALL_VACANCIES_FAILED: "Every vacancy tried failed; the layout may have changed.",
    Reason.DOSSIER_FAILED: "Researching employers failed twice; the vacancies found are kept.",
    Reason.RESUME_FAILED: "Preparing resumes failed; the vacancies found are kept.",
}


# What to do about a run-level problem, one sentence per reason (spec R15, ADR-0014 point 3).
ACTION_TEXT: dict[Reason, str] = {
    Reason.LOGIN_WALL: "Sign in to A-1's browser again, then resume the run.",
    Reason.CHALLENGE: "Wait a while, then resume the run.",
    Reason.EMPTY_SNAPSHOT: "Check that A-1's browser shows LinkedIn, then resume the run.",
    Reason.DAILY_LIMIT: "Resume the run tomorrow.",
    Reason.OFF_POLICY: "Check A-1's browser, then resume the run.",
    Reason.A1_NOT_CONFIGURED: "Add the A-1 address and token in Settings, then start a new run.",
    Reason.A1_UNREACHABLE: "Check that A-1 is running, then resume the run.",
    Reason.A1_AUTH: "Check the A-1 service token, then resume the run.",
    Reason.BROWSER_TOOL_ERROR: "Check A-1's logs, then resume the run.",
    Reason.ALL_VACANCIES_FAILED: "Open the run page for the reasons, then start a new run.",
    Reason.DOSSIER_FAILED: "Open the run page for the vacancies found, then start a new run.",
    Reason.RESUME_FAILED: "Open the run page for the vacancies found, then start a new run.",
    Reason.BUDGET: "The budget starts again next month; the run keeps what it found.",
}
DEFAULT_ACTION = "Open the run page for details, then start a new run."


def is_run_problem(status: RunStatus, reason: Reason | None) -> bool:
    """A run-level problem the owner is emailed about (ADR-0014): blocked, stopped by the budget,
    or failed. A single failed vacancy, a lost lease and a deleted profile are not."""
    if status == RunStatus.BLOCKED or status == RunStatus.FAILED:
        return True
    return status == RunStatus.STOPPED and reason == Reason.BUDGET


@dataclass
class Run:
    id: str
    kind: RunKind
    status: RunStatus
    created_at: datetime
    expire_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    reason: Reason | None = None
    snapshot_chars: int | None = None
    sent: bool | None = None
    start_error: bool = False
    trigger: str = TRIGGER_VALIDATION
    profile_id: str | None = None  # search runs only
    remember_seen: bool = True  # the profile's setting when the run was created (#114)
    counters: dict[str, int] = field(default_factory=dict)
    cost_by_step: dict[str, float] = field(default_factory=dict)
    delivery: dict[str, object] | None = None  # the run-level email (PR3b)

    @property
    def active(self) -> bool:
        return self.status in ACTIVE


def retention_for(kind: RunKind) -> timedelta:
    return RETENTION_SEARCH if kind == RunKind.SEARCH else RETENTION
