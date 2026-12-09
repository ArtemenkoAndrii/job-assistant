"""The worker's run loop (ADR-0007): take the lease, execute one queued run, release the lease.

One run per execution keeps every run inside the job timeout. Logs carry run ids, kinds and reason
codes only: never an address, a token, a host or a page (NFR-P6).
"""

import asyncio
import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from jobfinder.browser.gateway import BrowserBlockedError, BrowserGateway
from jobfinder.browser.mcp_session import McpSession
from jobfinder.domain.runs import Reason, Run, RunKind, RunStatus, is_run_problem
from jobfinder.llm.gateway import LlmGateway
from jobfinder.notify.email_channel import EmailCredentials, parse_credentials
from jobfinder.notify.notifier import (
    Channel,
    ChannelError,
    Event,
    Notifier,
    RunBlocked,
    RunFailed,
    RunStopped,
    TestMessage,
)
from jobfinder.pipeline.search_run import SearchDeps, execute
from jobfinder.storage.dossiers_repo import DossierRepository, InMemoryDossierRepository
from jobfinder.storage.file_store import FileStore, InMemoryFileStore
from jobfinder.storage.lease import RENEW_EVERY, Lease
from jobfinder.storage.page_loads import PageLoadCounter
from jobfinder.storage.profiles_repo import InMemoryProfileRepository, ProfileRepository
from jobfinder.storage.resumes_repo import InMemoryResumeRepository, ResumeRepository
from jobfinder.storage.runs_repo import RunRepository
from jobfinder.storage.secret_reader import (
    A1_CLIENT_ID,
    A1_CLIENT_SECRET,
    A1_URL,
    EMAIL_SENDER,
    NotConfiguredError,
    SecretReader,
    SecretReadError,
)
from jobfinder.storage.settings_repo import SettingsRepository
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository, VacancyRepository

log = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Dependencies:
    runs: RunRepository
    lease: Lease
    secrets: SecretReader
    settings: SettingsRepository
    counter: PageLoadCounter
    session_factory: Callable[[str, str, str], McpSession]
    channel_factory: Callable[[EmailCredentials], Channel]
    holder: str
    profiles: ProfileRepository = field(default_factory=InMemoryProfileRepository)
    vacancies: VacancyRepository = field(default_factory=InMemoryVacancyRepository)
    dossiers: DossierRepository = field(default_factory=InMemoryDossierRepository)
    resumes: ResumeRepository = field(default_factory=InMemoryResumeRepository)
    files: FileStore = field(default_factory=InMemoryFileStore)
    llm_factory: Callable[[], LlmGateway] | None = None
    public_url: str = ""
    clock: Callable[[], datetime] = _utcnow
    renew_every_seconds: float = RENEW_EVERY.total_seconds()
    sleep: Callable[[float], None] = time.sleep
    uniform: Callable[[float, float], float] = random.uniform


@dataclass(frozen=True)
class Outcome:
    status: RunStatus
    reason: Reason | None = None
    snapshot_chars: int | None = None
    sent: bool | None = None


def run_once(deps: Dependencies) -> int:
    """Execute at most one queued run. Returns the process exit code."""
    if not deps.lease.take(deps.holder, deps.clock()):
        log.info("another worker holds the lease; exiting")
        return 0
    lost = threading.Event()
    stop = threading.Event()
    renewer = threading.Thread(target=_renew, args=(deps, lost, stop), daemon=True)
    renewer.start()
    try:
        stale = deps.runs.fail_stale_running(deps.clock())
        if stale:
            log.warning("marked %d crashed run(s) as failed", stale)
        _resend_problems(deps)
        run = deps.runs.oldest_queued()
        if run is None:
            log.info("no queued run")
            return 0
        deps.runs.mark_running(run.id, deps.clock())
        outcome = _execute(deps, run)
        if lost.is_set():
            outcome = Outcome(RunStatus.STOPPED, Reason.LEASE_LOST)
        if deps.runs.get(run.id) is None:  # its profile was deleted while it ran (R17)
            log.info("run %s: removed while running; nothing recorded", run.id)
            return 0
        deps.runs.finish(
            run.id,
            outcome.status,
            deps.clock(),
            reason=outcome.reason,
            snapshot_chars=outcome.snapshot_chars,
            sent=outcome.sent,
        )
        if run.kind == RunKind.SEARCH and is_run_problem(outcome.status, outcome.reason):
            _deliver(deps, run.id)
        log.info(
            "run %s (%s): %s %s", run.id, run.kind.value, outcome.status.value, outcome.reason or ""
        )
        return 0
    finally:
        stop.set()
        renewer.join(timeout=5)
        deps.lease.release(deps.holder)


RESEND_WINDOW = timedelta(days=1)


def _deliver(deps: Dependencies, run_id: str, *, resend: bool = False) -> None:
    """Email the run-level problem and record the result on the run (ADR-0010, ADR-0014)."""
    run = deps.runs.get(run_id)
    profile = deps.profiles.get(run.profile_id) if run and run.profile_id else None
    if run is None or profile is None:
        return
    fields = {
        "profile_name": profile.name,
        "run_id": run.id,
        "reason": run.reason,
        "public_url": deps.public_url,
    }
    event: Event
    if run.status == RunStatus.BLOCKED:
        event = RunBlocked(**fields)
    elif run.status == RunStatus.STOPPED:
        event = RunStopped(**fields)
    else:
        event = RunFailed(**fields)
    error: Reason | None = None
    try:
        credentials = parse_credentials(deps.secrets.read(EMAIL_SENDER))
        recipient = deps.settings.notification_email()
        if not recipient:
            error = Reason.NO_NOTIFICATION_EMAIL
        else:
            error = Notifier([deps.channel_factory(credentials)]).notify(event, recipient)[0].reason
    except NotConfiguredError:
        error = Reason.EMAIL_NOT_CONFIGURED
    except SecretReadError:
        error = Reason.EMAIL_SEND_FAILED
    except ChannelError as exc:
        error = exc.reason
    delivery: dict[str, object] = {"channel": "email", "ok": error is None, "at": deps.clock()}
    if resend:
        delivery["resent"] = True  # one re-send only (ADR-0014)
    if error is not None:
        delivery["error"] = error.value
    deps.runs.record_delivery(run_id, delivery)
    log.info("run %s: problem email %s", run_id, "sent" if error is None else error.value)


def _resend_problems(deps: Dependencies) -> None:
    """A problem that ended less than a day ago with no successful delivery is sent again."""
    now = deps.clock()
    for run in deps.runs.list_recent(50):
        delivered = bool(run.delivery and (run.delivery.get("ok") or run.delivery.get("resent")))
        recent = run.finished_at is not None and now - run.finished_at < RESEND_WINDOW
        if recent and not delivered and is_run_problem(run.status, run.reason):
            _deliver(deps, run.id, resend=True)


def _renew(deps: Dependencies, lost: threading.Event, stop: threading.Event) -> None:
    while not stop.wait(deps.renew_every_seconds):
        try:
            if not deps.lease.renew(deps.holder, deps.clock()):
                lost.set()
                return
        except Exception as exc:
            log.warning("lease renewal failed: %s", type(exc).__name__)
            lost.set()
            return


def _execute(deps: Dependencies, run: Run) -> Outcome:
    try:
        if run.kind == RunKind.A1_CHECK:
            return _a1_check(deps)
        if run.kind == RunKind.SEARCH:
            return _search(deps, run)
        return _email_test(deps)
    except Exception as exc:
        log.warning("run %s failed: %s", run.id, type(exc).__name__)
        return Outcome(RunStatus.FAILED, Reason.INTERNAL_ERROR)


def _a1_check(deps: Dependencies) -> Outcome:
    try:
        url = deps.secrets.read(A1_URL)
        client_id = deps.secrets.read(A1_CLIENT_ID)
        client_secret = deps.secrets.read(A1_CLIENT_SECRET)
    except NotConfiguredError:
        return Outcome(RunStatus.FAILED, Reason.A1_NOT_CONFIGURED)
    except SecretReadError:
        return Outcome(RunStatus.FAILED, Reason.A1_UNREACHABLE)
    session = deps.session_factory(url, client_id, client_secret)
    try:
        gateway = BrowserGateway(
            session, deps.counter, sleep=deps.sleep, uniform=deps.uniform, clock=deps.clock
        )
        chars = gateway.check_search_page()
    except BrowserBlockedError as blocked:
        return Outcome(RunStatus.FAILED, blocked.reason)
    finally:
        session.close()
    return Outcome(RunStatus.COMPLETED, snapshot_chars=chars)


def _search(deps: Dependencies, run: Run) -> Outcome:
    profile = deps.profiles.get(run.profile_id) if run.profile_id else None
    if profile is None or deps.llm_factory is None:
        return Outcome(RunStatus.STOPPED, Reason.PROFILE_DELETED)
    try:
        url = deps.secrets.read(A1_URL)
        client_id = deps.secrets.read(A1_CLIENT_ID)
        client_secret = deps.secrets.read(A1_CLIENT_SECRET)
    except NotConfiguredError:
        return Outcome(RunStatus.FAILED, Reason.A1_NOT_CONFIGURED)
    except SecretReadError:
        return Outcome(RunStatus.BLOCKED, Reason.A1_UNREACHABLE)
    owned = tuple(v for v in (profile.name, deps.settings.notification_email()) if v)
    session = deps.session_factory(url, client_id, client_secret)
    try:
        browser = BrowserGateway(
            session,
            deps.counter,
            sleep=deps.sleep,
            uniform=deps.uniform,
            clock=deps.clock,
            redact_values=owned,
        )
        search = SearchDeps(
            runs=deps.runs,
            profiles=deps.profiles,
            vacancies=deps.vacancies,
            dossiers=deps.dossiers,
            resumes=deps.resumes,
            files=deps.files,
            browser=browser,
            llm=deps.llm_factory(),
            clock=deps.clock,
        )
        result = asyncio.run(execute(search, run))
    finally:
        session.close()
    return Outcome(result.status, result.reason)


def _email_test(deps: Dependencies) -> Outcome:
    try:
        credentials = parse_credentials(deps.secrets.read(EMAIL_SENDER))
    except NotConfiguredError:
        return Outcome(RunStatus.FAILED, Reason.EMAIL_NOT_CONFIGURED)
    except SecretReadError:
        return Outcome(RunStatus.FAILED, Reason.EMAIL_SEND_FAILED)
    except ChannelError as error:
        return Outcome(RunStatus.FAILED, error.reason)
    recipient = deps.settings.notification_email()
    if not recipient:
        return Outcome(RunStatus.FAILED, Reason.NO_NOTIFICATION_EMAIL)
    result = Notifier([deps.channel_factory(credentials)]).notify(TestMessage(), recipient)[0]
    if result.ok:
        return Outcome(RunStatus.COMPLETED, sent=True)
    return Outcome(RunStatus.FAILED, result.reason, sent=False)
