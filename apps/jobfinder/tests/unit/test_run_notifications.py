"""Run-level emails (spec #27: AC43 to AC46; ADR-0014)."""

import base64
import json
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from typing import Any

import httpx
import pytest

from jobfinder.domain.profiles import Profile, RequirementsFields, ResumeFields
from jobfinder.domain.runs import Reason, RunStatus
from jobfinder.llm.gateway import LlmGateway
from jobfinder.notify.email_channel import EmailChannel, EmailCredentials
from jobfinder.notify.notifier import ChannelError, Event, RunBlocked
from jobfinder.storage.lease import InMemoryLease
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.page_loads import InMemoryPageLoadCounter
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.secret_reader import InMemorySecretReader
from jobfinder.storage.settings_repo import InMemorySettingsRepository
from jobfinder.worker.main import Dependencies, run_once
from tests.unit.fake_model import ScriptedModel
from tests.unit.linkedin_fakes import FakeCard, FakeLinkedIn, fake_answers
from tests.unit.test_search_run import BlockingLinkedIn
from tests.unit.test_worker import A1_SECRETS, SENDER_JSON, FakeChannel

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
RECIPIENT = "owner-private@example.test"
URL = "https://jobfinder.example.test"
TITLE, COMPANY = "Unique Vacancy Title Q", "Unique Company Name Q"


class Harness:
    def __init__(
        self,
        pages: list[list[FakeCard]] | None = None,
        *,
        fake: FakeLinkedIn | None = None,
        channel: FakeChannel | None = None,
        spent: float = 0.0,
        llm_crash: bool = False,
        profile_name: str = "Profile One",
        recipient: str | None = RECIPIENT,
    ) -> None:
        self.pages = pages or [[FakeCard(TITLE, COMPANY, job_id="9000000001")]]
        self.fake = fake or FakeLinkedIn(self.pages)
        self.channel = channel or FakeChannel()
        self.runs = InMemoryRunRepository()
        self.profiles = InMemoryProfileRepository()
        self.profiles.create(
            Profile(
                id="p1",
                name=profile_name,
                created_at=NOW,
                resume_path="r",
                requirements_path="q",
                resume=ResumeFields.model_validate({"name": "Resume Person Q"}),
                requirements=RequirementsFields.model_validate({"positions": ["Dev"]}),
            )
        )
        self.run, _ = self.runs.create_search_run("p1", NOW, remember_seen=True)
        self.settings = InMemorySettingsRepository()
        if recipient:
            self.settings.set_notification_email(recipient)
        self.now = NOW
        ledger = InMemoryCostLedger()
        if spent:
            ledger.add("2026-12", "extract-vacancy", 0, 0, spent)
        model = ScriptedModel(fake_answers(self.pages))

        def llm() -> LlmGateway:
            if llm_crash:
                raise RuntimeError("boom")
            return LlmGateway(
                ledger,
                InMemorySecretReader(),
                10.0,
                clock=lambda: NOW,
                model_factory=lambda _s: model.model,
            )

        self.deps = Dependencies(
            runs=self.runs,
            lease=InMemoryLease(),
            secrets=InMemorySecretReader({**A1_SECRETS, "email-sender": SENDER_JSON}),
            settings=self.settings,
            counter=InMemoryPageLoadCounter(),
            session_factory=lambda *_a: self.fake,
            channel_factory=lambda _c: self.channel,  # pyright: ignore[reportArgumentType]
            holder="h",
            clock=lambda: self.now,
            sleep=lambda _s: None,
            uniform=lambda a, _b: a,
            profiles=self.profiles,
            llm_factory=llm,
            public_url=URL,
        )

    def go(self) -> None:
        assert run_once(self.deps) == 0

    @property
    def stored(self) -> Any:
        return self.runs.runs[self.run.id]


def sent_texts(channel: FakeChannel) -> list[str]:
    return [f"{e.subject}\n{e.body}" for e, _ in channel.sent]


def test_ac43_a_blocked_run_sends_one_email_with_profile_reason_action_and_link() -> None:
    pages = [[FakeCard(TITLE, COMPANY, job_id="9000000001")]]
    h = Harness(pages, fake=BlockingLinkedIn(pages, block_on_click=1))
    h.go()
    assert h.stored.status == RunStatus.BLOCKED and h.stored.reason == Reason.LOGIN_WALL
    assert len(h.channel.sent) == 1 and h.channel.sent[0][1] == RECIPIENT
    text = sent_texts(h.channel)[0]
    assert "Profile One" in text and "asked for a sign-in" in text and "Sign in to A-1" in text
    assert f"{URL}/runs/{h.run.id}" in text and text.startswith("[Job Finder]")
    for private in (TITLE, COMPANY, "Resume Person Q", "service-token-value", "client-id-value"):
        assert private not in text
    assert h.stored.delivery["ok"] is True


def test_ac43_a_budget_stop_and_a_crash_each_send_one_email() -> None:
    stopped = Harness(spent=9.99)
    stopped.go()
    assert (stopped.stored.status, stopped.stored.reason) == (RunStatus.STOPPED, Reason.BUDGET)
    assert len(stopped.channel.sent) == 1
    assert "budget" in sent_texts(stopped.channel)[0]
    crashed = Harness(llm_crash=True)
    crashed.go()
    assert crashed.stored.status == RunStatus.FAILED
    assert len(crashed.channel.sent) == 1 and "failed" in sent_texts(crashed.channel)[0]


def test_ac44_no_email_for_a_completed_run_even_with_failed_vacancies_or_no_match() -> None:
    page = [FakeCard("Broken", "Acme", job_id="9000000002", answer={"work_mode": "office"})]
    broken = Harness([page])
    broken.go()
    assert broken.stored.status == RunStatus.COMPLETED and broken.stored.counters["failed"] == 1
    assert broken.channel.sent == []
    empty = Harness([[]])
    empty.go()
    assert empty.stored.status == RunStatus.COMPLETED and empty.channel.sent == []


def test_ac45_a_failed_delivery_is_recorded_and_sent_again_within_a_day() -> None:
    pages = [[FakeCard(TITLE, COMPANY, job_id="9000000001")]]
    channel = FakeChannel(error=ChannelError(Reason.EMAIL_SEND_FAILED))
    h = Harness(pages, fake=BlockingLinkedIn(pages, block_on_click=1), channel=channel)
    h.go()
    assert h.stored.delivery["ok"] is False and h.stored.delivery["error"] == "email_send_failed"
    channel.error = None
    h.now = NOW + timedelta(hours=3)
    h.go()  # the next execution: no queued run, but the problem is sent again once
    assert len(channel.sent) == 1 and h.stored.delivery["ok"] is True
    h.now = NOW + timedelta(hours=5)
    h.go()
    assert len(channel.sent) == 1  # delivered: not sent again


def test_ac45_a_problem_older_than_a_day_is_not_sent_again() -> None:
    pages = [[FakeCard(TITLE, COMPANY, job_id="9000000001")]]
    channel = FakeChannel(error=ChannelError(Reason.EMAIL_SEND_FAILED))
    h = Harness(pages, fake=BlockingLinkedIn(pages, block_on_click=1), channel=channel)
    h.go()
    channel.error = None
    h.now = NOW + timedelta(days=1, minutes=1)
    h.go()
    assert channel.sent == []


def test_a_missing_notification_email_is_recorded_on_the_run() -> None:
    pages = [[FakeCard(TITLE, COMPANY, job_id="9000000001")]]
    h = Harness(pages, fake=BlockingLinkedIn(pages, block_on_click=1), recipient=None)
    h.go()
    assert h.stored.delivery["ok"] is False
    assert h.stored.delivery["error"] == "no_notification_email"


def test_ac46_cr_and_lf_in_the_profile_name_do_not_reach_a_header() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "token" in str(request.url):
            return httpx.Response(200, json={"access_token": "t"})
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={})

    channel = EmailChannel(
        EmailCredentials("c", "s", "r", "sender@example.test"),
        transport=httpx.MockTransport(handler),
    )
    event: Event = RunBlocked(
        profile_name="Evil\r\nBcc: attacker@example.test", run_id="r1", reason=Reason.LOGIN_WALL
    )
    channel.send(event, "owner@example.test")
    raw = base64.urlsafe_b64decode(captured[0]["raw"])
    message = message_from_bytes(raw)
    assert "attacker" not in "".join(f"{k}{v}" for k, v in message.items() if k != "Subject")
    assert "\n" not in str(message["Subject"]) and "\r" not in str(message["Subject"])
    assert message.get("Bcc") is None


def test_a_second_failed_delivery_is_not_sent_a_third_time() -> None:
    pages = [[FakeCard(TITLE, COMPANY, job_id="9000000001")]]
    channel = FakeChannel(error=ChannelError(Reason.EMAIL_SEND_FAILED))
    h = Harness(pages, fake=BlockingLinkedIn(pages, block_on_click=1), channel=channel)
    h.go()
    for hours in (1, 2, 3):
        h.now = NOW + timedelta(hours=hours)
        h.go()
    assert h.stored.delivery["resent"] is True and h.stored.delivery["ok"] is False
    assert (
        channel.sent == []
    )  # the failing channel was called once at the end and once for the re-send


def test_a_run_where_every_vacancy_failed_emails_the_owner() -> None:
    page = [FakeCard(f"Title {n}", COMPANY, clickable=False) for n in "ABC"]
    h = Harness([page])
    h.go()
    assert (h.stored.status, h.stored.reason) == (RunStatus.FAILED, Reason.ALL_VACANCIES_FAILED)
    assert len(h.channel.sent) == 1
    assert h.stored.delivery and h.stored.delivery["ok"] is True


def test_a_run_where_two_employers_could_not_be_researched_emails_the_owner_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import jobfinder.pipeline.search_run as search_run
    from jobfinder.llm.gateway import LlmError

    async def failing(*_args: Any, **_kwargs: Any) -> Any:
        raise LlmError("model_error")

    monkeypatch.setattr(search_run, "research_company", failing)
    pages = [
        [FakeCard("Job A", "First Co", job_id="9000000001")],
        [FakeCard("Job B", "Second Co", job_id="9000000002")],
    ]
    h = Harness(pages)
    h.go()
    assert (h.stored.status, h.stored.reason) == (RunStatus.FAILED, Reason.DOSSIER_FAILED)
    assert len(h.channel.sent) == 1
    assert h.stored.delivery and h.stored.delivery["ok"] is True
