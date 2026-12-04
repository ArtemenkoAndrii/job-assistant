"""The search run pipeline on a fake LinkedIn and a fake model (spec #27: AC24 to AC29, AC31 to
AC33, AC47, AC50 and the failed-until-PR3b paths)."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest

from jobfinder.browser.gateway import BrowserGateway
from jobfinder.domain.keys import title_key
from jobfinder.domain.profiles import Profile, RequirementsFields, ResumeFields
from jobfinder.domain.runs import RETENTION_SEARCH, Reason, Run, RunStatus
from jobfinder.domain.vacancies import FailReason, FoundReason, Vacancy, VacancyStatus
from jobfinder.llm.gateway import LlmGateway
from jobfinder.pipeline.search_run import MAX_OPENED, SearchDeps, execute
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.page_loads import InMemoryPageLoadCounter
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.secret_reader import InMemorySecretReader
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from tests.unit.fake_model import ScriptedModel
from tests.unit.linkedin_fakes import FakeCard, FakeLinkedIn, fake_answers

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
PHONE = "+34 600 123 456"
EMAIL = "alex.private@example.com"


@dataclass
class Setup:
    deps: SearchDeps
    run: Run
    fake: FakeLinkedIn
    model: ScriptedModel
    ledger: InMemoryCostLedger
    profile: Profile

    def go(self) -> Any:
        return asyncio.run(execute(self.deps, self.run))

    def go_resumed(self) -> Any:
        """The run again, as the worker would: read from the repository after the resume."""
        run = self.deps.runs.get(self.run.id)
        assert run is not None
        return asyncio.run(execute(self.deps, run))

    @property
    def vacancies(self) -> dict[str, Vacancy]:
        return {v.title: v for v in self.deps.vacancies.by_run(self.run.id)}  # type: ignore[attr-defined]

    @property
    def fit_calls(self) -> int:
        return sum(p.startswith("<profile>") for p in self.model.prompts)


def cards(*names: str, company: str = "Acme", **change: Any) -> list[FakeCard]:
    return [
        FakeCard(n, company, job_id=str(9_000_000_000 + i), **change) for i, n in enumerate(names)
    ]


def setup(
    pages: list[list[FakeCard]],
    requirements: dict[str, Any] | None = None,
    *,
    fit: dict[str, str] | None = None,
    answer: Any = None,
    fake: FakeLinkedIn | None = None,
    spent: float = 0.0,
) -> Setup:
    runs, profiles, vacancies = (
        InMemoryRunRepository(),
        InMemoryProfileRepository(),
        InMemoryVacancyRepository(),
    )
    profile = Profile(
        id="p1",
        name="Profile One",
        created_at=NOW,
        resume_path="r.pdf",
        requirements_path="q.md",
        resume=ResumeFields.model_validate(
            {"name": "Alex Example", "email": EMAIL, "phone": PHONE}
        ),
        requirements=RequirementsFields.model_validate(
            {"positions": ["Backend Engineer"], "locations": ["Madrid"], **(requirements or {})}
        ),
    )
    profiles.create(profile)
    run, _ = runs.create_search_run(profile.id, NOW)
    fake = fake or FakeLinkedIn(pages)
    model = ScriptedModel(answer or fake_answers(pages, fit))
    ledger = InMemoryCostLedger()
    if spent:
        ledger.add("2026-12", "extract-vacancy", 0, 0, spent)
    llm = LlmGateway(
        ledger,
        InMemorySecretReader(),
        10.0,
        clock=lambda: NOW,
        model_factory=lambda _step: model.model,
    )
    browser = BrowserGateway(
        fake,
        InMemoryPageLoadCounter(),
        sleep=lambda _s: None,
        uniform=lambda a, _b: a,
        clock=lambda: NOW,
        redact_values=("Profile One", EMAIL),
    )
    deps = SearchDeps(runs, profiles, vacancies, browser, llm, lambda: NOW)
    return Setup(deps, run, fake, model, ledger, profile)


def stored(
    s: Setup, title: str, status: VacancyStatus, reason: str | None = None, company: str = "Acme"
) -> None:
    s.deps.vacancies.add(
        Vacancy(
            id=f"old-{title}",
            profile_id="p1",
            run_id="old-run",
            title=title,
            company=company,
            title_key=title_key(company, title),
            status=status,
            reason=reason,
            created_at=NOW,
            expire_at=NOW + RETENTION_SEARCH,
        )
    )


def test_ac24_exactly_two_search_pages_are_loaded() -> None:
    s = setup([cards("A1"), cards("B1"), cards("C1")])
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    starts = [u.split("start=")[1].split("&")[0] for u in s.fake.navigations]
    assert starts == ["0", "25"]
    assert s.deps.runs.get(s.run.id).counters["pages_read"] == 2  # type: ignore[union-attr]


def test_ac25_seen_vacancies_are_not_opened_or_stored_again() -> None:
    s = setup([cards("M", "S", "P")])
    stored(s, "M", VacancyStatus.MATCHED)
    stored(s, "S", VacancyStatus.SKIPPED_BY_FILTER, "salary")
    stored(s, "P", VacancyStatus.FAILED, FailReason.PAGE_UNREADABLE.value)
    s.go()
    run = s.deps.runs.get(s.run.id)
    assert run is not None and run.counters["already_seen"] == 3
    assert s.fake.clicks == [] and s.vacancies == {}


def test_ac26_vacancies_left_found_are_candidates_again() -> None:
    s = setup([cards("L1", "L2")])
    stored(s, "L1", VacancyStatus.FOUND, FoundReason.LIMIT.value)
    stored(s, "L2", VacancyStatus.FOUND, FoundReason.BLOCKED.value)
    s.go()
    assert len(s.fake.clicks) == 2
    assert {v.status for v in s.vacancies.values()} == {VacancyStatus.MATCHED}
    assert len(s.deps.vacancies.vacancies) == 2  # type: ignore[attr-defined]  # reused, not added


def test_ac26a_llm_error_and_card_not_found_are_tried_again() -> None:
    s = setup([cards("Retry", "Gone")])
    stored(s, "Retry", VacancyStatus.FAILED, FailReason.LLM_ERROR.value)
    stored(s, "Gone", VacancyStatus.FAILED, FailReason.CARD_NOT_FOUND.value)
    s.go()
    assert [c["target"] for c in s.fake.clicks] == ["c0", "c1"]
    assert {v.status for v in s.vacancies.values()} == {VacancyStatus.MATCHED}


def test_ac27_a_repeated_card_is_dropped_once_and_other_titles_stay() -> None:
    page = [
        FakeCard("Same", "Acme Inc.", job_id="9000000001"),
        FakeCard("Same", "ACME", job_id="9000000001"),
        FakeCard("Other", "Acme", job_id="9000000002"),
    ]
    s = setup([page])
    s.go()
    assert sorted(s.vacancies) == ["Other", "Same"]
    run = s.deps.runs.get(s.run.id)
    assert run is not None and run.counters["already_seen"] == 1


def test_ac28_the_limit_counts_opened_vacancies_and_not_seen_ones() -> None:
    first, second = cards(*[f"A{i}" for i in range(20)]), cards(*[f"B{i}" for i in range(20)])
    s = setup([first, second])
    for card in first[:10]:
        stored(s, card.title, VacancyStatus.MATCHED)
    s.go()
    states = [v.status for v in s.vacancies.values()]
    assert len(s.fake.clicks) == MAX_OPENED == 25
    assert states.count(VacancyStatus.FOUND) == 5
    assert {v.reason for v in s.vacancies.values() if v.status == VacancyStatus.FOUND} == {"limit"}
    run = s.deps.runs.get(s.run.id)
    assert run is not None and run.counters["not_opened"] == 5


def test_ac29_an_excluded_company_is_stored_without_opening_its_page() -> None:
    page = [FakeCard("Role", "Contoso Inc."), FakeCard("Fine", "Acme", job_id="9000000002")]
    s = setup([page], {"excluded_companies": ["Contoso"]})
    s.go()
    assert s.vacancies["Role"].status == VacancyStatus.SKIPPED_BY_FILTER
    assert s.vacancies["Role"].reason == "excluded_company"
    assert [c["target"] for c in s.fake.clicks] == ["c1"]


def test_ac31_ac32_the_job_id_comes_from_the_url_and_only_typed_fields_are_stored() -> None:
    page = [
        FakeCard(
            "Role",
            "Acme",
            job_id="4012345678",
            body="SECRET DESCRIPTION TEXT",
            answer={"seniority": "senior", "stack_required": [["Python"]]},
        )
    ]
    s = setup([page])
    s.go()
    vacancy = s.vacancies["Role"]
    assert vacancy.job_id == "4012345678"
    assert vacancy.link == "https://www.linkedin.com/jobs/view/4012345678"
    assert vacancy.fields is not None and vacancy.fields.stack_required == [["Python"]]
    assert vacancy.status == VacancyStatus.MATCHED
    assert "SECRET DESCRIPTION TEXT" not in repr(vacancy)


def test_ac32_the_status_comes_from_the_filters() -> None:
    page = [
        FakeCard("Junior role", "Acme", job_id="9000000001", answer={"seniority": "junior"}),
        FakeCard("Wrong stack", "Beta", job_id="9000000002"),
    ]
    s = setup([page], {"seniority": ["senior"]}, fit={"stack": "no_fit", "location": "fit"})
    s.go()
    assert (s.vacancies["Junior role"].status, s.vacancies["Junior role"].reason) == (
        VacancyStatus.SKIPPED_BY_FILTER,
        "seniority",
    )
    assert s.vacancies["Wrong stack"].reason == "stack"
    assert s.fit_calls == 1  # the model was not asked about the vacancy a code filter dropped


def test_ac33_an_unreadable_page_fails_that_vacancy_and_the_run_goes_on() -> None:
    page = [
        FakeCard("Broken", "Acme", job_id="9000000001", answer={"work_mode": "office"}),
        FakeCard("Fine", "Beta", job_id="9000000002"),
    ]
    s = setup([page])
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    assert s.vacancies["Broken"].reason == FailReason.PAGE_UNREADABLE.value
    assert s.vacancies["Fine"].status == VacancyStatus.MATCHED


def test_a_model_error_is_llm_error_and_the_card_not_found_is_its_own_reason() -> None:
    page = [FakeCard("Role", "Acme", job_id="9000000001", clickable=False)]
    s = setup([page])
    s.go()
    assert s.vacancies["Role"].reason == FailReason.CARD_NOT_FOUND.value
    page2 = [FakeCard("Role", "Acme", job_id="9000000001")]
    s2 = setup([page2])
    original = s2.model.answer

    def answer(prompt: str) -> dict[str, Any]:
        if "About the job" in prompt:
            raise RuntimeError("boom")
        return original(prompt)  # type: ignore[operator]

    s2.model.answer = answer
    s2.go()
    assert s2.vacancies["Role"].reason == FailReason.LLM_ERROR.value


def test_ac47_the_run_holds_the_cost_per_step_and_the_ledger_the_same() -> None:
    s = setup([cards("A", "B")])
    s.go()
    run = s.deps.runs.get(s.run.id)
    assert run is not None
    assert set(run.cost_by_step) == {"extract-search", "extract-vacancy", "judge-fit"}
    assert sum(run.cost_by_step.values()) == pytest.approx(s.ledger.month_total("2026-12"))


def test_ac50_logs_hold_no_title_company_page_text_profile_value_or_email(
    caplog: pytest.LogCaptureFixture,
) -> None:
    page = [FakeCard("Unique Title Zed", "Unique Company Zed", body="UNIQUE PAGE TEXT Zed")]
    s = setup([page])
    with caplog.at_level(logging.DEBUG):
        s.go()
    text = caplog.text
    for secret in (
        "Unique Title Zed",
        "Unique Company Zed",
        "UNIQUE PAGE TEXT",
        "Profile One",
        "Alex Example",
        EMAIL,
        PHONE,
        "Madrid",
    ):
        assert secret not in text


def test_a_profile_without_positions_fails_with_a_reason_and_opens_nothing() -> None:
    s = setup([cards("A")], {"positions": []})
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.FAILED, Reason.NO_POSITIONS)
    assert s.fake.calls == []


class BlockingLinkedIn(FakeLinkedIn):
    def __init__(self, pages: list[list[FakeCard]], block_on_click: int) -> None:
        super().__init__(pages)
        self._block_on = block_on_click

    def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        result = super().call_tool(name, arguments)
        if name == "browser_click" and len(self.clicks) == self._block_on:
            result = type(result)(
                "### Page\n- Page URL: https://www.linkedin.com/authwall?x=1\n"
                "- Page Title: Sign in | LinkedIn\n### Snapshot\n- text: Sign in to view"
            )
        return result


def test_a_block_ends_the_run_blocked_and_leaves_the_rest_found_for_the_next_run() -> None:
    pages = [cards("A", "B", "C")]
    s = setup(pages, fake=BlockingLinkedIn(pages, block_on_click=2))
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.BLOCKED, Reason.LOGIN_WALL)
    assert s.vacancies["A"].status == VacancyStatus.MATCHED
    for title in ("B", "C"):
        assert (s.vacancies[title].status, s.vacancies[title].reason) == (
            VacancyStatus.FOUND,
            "blocked",
        )


def test_a_budget_stop_ends_the_run_stopped_and_leaves_vacancies_found() -> None:
    s = setup([cards("A", "B")], spent=9.99)
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.STOPPED, Reason.BUDGET)
    assert s.fake.clicks == []


def test_a_deleted_profile_stops_the_run_at_the_next_step_with_no_further_write() -> None:
    pages = [cards("A", "B", "C")]
    fake = FakeLinkedIn(pages)
    s = setup(pages, fake=fake)
    original = fake.call_tool

    def call_tool(name: str, arguments: dict[str, Any]) -> Any:
        result = original(name, arguments)
        if name == "browser_click":
            s.deps.profiles.delete("p1")
        return result

    fake.call_tool = call_tool  # type: ignore[method-assign]
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.STOPPED, Reason.PROFILE_DELETED)
    assert len(fake.clicks) == 1
    assert s.vacancies == {}  # nothing of the deleted profile is left behind


def test_a_vacancy_whose_details_pane_is_not_found_fails_and_is_tried_again_next_run() -> None:
    page = [FakeCard("Hidden pane", "Acme", job_id="9000000009", heading="Something else")]
    s = setup([page])
    s.go()
    vacancy = s.vacancies["Hidden pane"]
    assert (vacancy.status, vacancy.reason) == (VacancyStatus.FAILED, "details_not_found")
    # the model was never given the page as if it were the vacancy
    assert not any("currentJobId=9000000009" in p for p in s.model.prompts)
    # a layout change must not burn the vacancy: the next run takes the card again
    assert s.deps.vacancies.seen("p1") == []
    assert [v.id for v in s.deps.vacancies.reopenable("p1")] == [vacancy.id]
    page2 = [FakeCard("Hidden pane", "Acme", job_id="9000000009")]
    again = setup([page2])
    again.deps.vacancies.add(vacancy)
    again.go()
    assert again.deps.vacancies.vacancies[vacancy.id].status == VacancyStatus.MATCHED  # type: ignore[attr-defined]


def test_a_profile_deleted_while_a_page_is_read_ends_the_run_without_a_write() -> None:
    s = setup([cards("A", "B")])
    original = s.fake.call_tool

    def call_tool(name: str, arguments: dict[str, Any]) -> Any:
        result = original(name, arguments)
        if name == "browser_snapshot":
            s.deps.runs.delete_for_profile("p1")
        return result

    s.fake.call_tool = call_tool  # type: ignore[method-assign]
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.STOPPED, Reason.PROFILE_DELETED)
    assert s.vacancies == {} and s.fake.clicks == []


def test_a_card_that_stays_stale_stays_found_with_stale_card_and_is_taken_again_next_run() -> None:
    s = setup([cards("A", "B")])
    s.fake.stale_clicks = 2  # both clicks on A fail
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    assert (s.vacancies["A"].status, s.vacancies["A"].reason) == (VacancyStatus.FOUND, "stale_card")
    assert s.vacancies["B"].status == VacancyStatus.MATCHED
    assert not s.vacancies["A"].seen  # a later run opens it again (R5)


@pytest.mark.parametrize("shape", ["button_title_first", "button_company_first", "button_unnamed"])
def test_ai_search_cards_are_opened_and_read_in_every_shape(shape: str) -> None:
    s = setup([cards("Alpha", "Beta", shape=shape)])
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    assert [c["target"] for c in s.fake.clicks] == ["c0", "c1"]  # the card button, never x/z
    assert {v.status for v in s.vacancies.values()} == {VacancyStatus.MATCHED}


def test_three_attempts_that_all_failed_end_the_run_failed() -> None:
    s = setup([cards("A", "B", "C", clickable=False)])
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.FAILED, Reason.ALL_VACANCIES_FAILED)
    assert {v.reason for v in s.vacancies.values()} == {FailReason.CARD_NOT_FOUND.value}


def test_two_failed_attempts_or_one_success_do_not_end_the_run_failed() -> None:
    assert setup([cards("A", "B", clickable=False)]).go().status == RunStatus.COMPLETED
    mixed = cards("A", "B", clickable=False) + cards("C")
    assert setup([mixed]).go().status == RunStatus.COMPLETED
