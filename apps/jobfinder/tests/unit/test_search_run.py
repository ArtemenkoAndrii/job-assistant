"""The search run pipeline on a fake LinkedIn and a fake model (spec #27: AC24 to AC29, AC31 to
AC33, AC47, AC50 and the failed-until-PR3b paths)."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import jobfinder.pipeline.search_run as search_run_module
from jobfinder.browser.gateway import BrowserGateway
from jobfinder.domain.dossiers import Dossier, DossierFact, SalaryBasis, SalaryEstimate
from jobfinder.domain.keys import company_key, title_key
from jobfinder.domain.profiles import Profile, RequirementsFields, ResumeFields
from jobfinder.domain.resumes import (
    ExperienceEntry,
    ReviewIssue,
    ReviewVerdict,
    TailoredResume,
    Verdict,
    strip_contacts,
)
from jobfinder.domain.runs import RETENTION_SEARCH, Reason, Run, RunStatus, is_run_problem
from jobfinder.domain.vacancies import (
    DossierStatus,
    FailReason,
    FoundReason,
    ResumeStatus,
    SalaryPeriod,
    Vacancy,
    VacancySalary,
    VacancyStatus,
)
from jobfinder.llm.gateway import BudgetExceeded, LlmError, LlmGateway
from jobfinder.llm.resume import review_resume as real_review
from jobfinder.llm.resume import tailor_resume as real_tailor
from jobfinder.pipeline.resume_phase import TAILOR_LIMIT
from jobfinder.pipeline.search_run import EMPLOYER_LIMIT, MAX_OPENED, SearchDeps, execute
from jobfinder.storage.dossiers_repo import InMemoryDossierRepository
from jobfinder.storage.file_store import InMemoryFileStore
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.page_loads import InMemoryPageLoadCounter
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.resumes_repo import InMemoryResumeRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.secret_reader import InMemorySecretReader
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from tests.unit.fake_model import ScriptedModel
from tests.unit.linkedin_fakes import FakeCard, FakeLinkedIn, fake_answers
from tests.unit.test_resume_models import BASE, resume

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
PHONE = "+34 600 123 456"
EMAIL = "alex.private@example.com"


class FakeResearch:
    """Stands in for `research_company`: records each call, answers a canned dossier per company
    and raises on demand. `research_company` itself is tested in test_dossier_llm."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None, bool]] = []
        self.dossiers: dict[str, Dossier] = {}
        self.errors: dict[str, Exception] = {}

    async def __call__(
        self,
        _gateway: LlmGateway,
        company: str,
        title: str,
        location: str | None,
        *,
        salary_known: bool,
    ) -> Dossier:
        self.calls.append((company, title, location, salary_known))
        if company in self.errors:
            raise self.errors[company]
        return self.dossiers.get(
            company, Dossier(business=[DossierFact(text="Does things.", url="https://e.com/a")])
        )


@pytest.fixture(autouse=True)
def research(monkeypatch: pytest.MonkeyPatch) -> FakeResearch:
    fake = FakeResearch()
    monkeypatch.setattr(search_run_module, "research_company", fake)
    return fake


RESUME_PATH = "r.md"
RESUME_EMAILS = ["jane.private@example.com", "jane.second@example.com"]
RESUME_PHONE = "+34 611 222 333"
RESUME_URLS = ["https://www.linkedin.com/in/jane-example", "github.com/jane-example"]
RESUME_FILE = (
    BASE + f"{RESUME_EMAILS[0]} | {RESUME_PHONE} | {RESUME_URLS[0]}\n"
    f"{RESUME_URLS[1]} | {RESUME_EMAILS[1]}\n"
)


class FakeTailoring:
    """Stands in for `tailor_resume` and `review_resume` (tested in test_resume_llm): records every
    call and prompt input, and can raise on demand."""

    def __init__(self) -> None:
        self.tailor_calls: list[tuple[str, str]] = []  # base text, vacancy title
        self.review_calls = 0
        self.tailor_errors: list[Exception] = []  # raised by the next calls, in order
        self.review_errors: list[Exception] = []
        self.output: TailoredResume = resume()

    async def tailor(
        self,
        _gateway: LlmGateway,
        base: str,
        fields: Any,
        _notes: str | None,
        _issues: list[ReviewIssue],
    ) -> TailoredResume:
        self.tailor_calls.append((base, fields.title))
        if self.tailor_errors:
            raise self.tailor_errors.pop(0)
        return self.output

    async def review(
        self, _gateway: LlmGateway, _base: str, _resume: TailoredResume, _fields: Any
    ) -> ReviewVerdict:
        self.review_calls += 1
        if self.review_errors:
            raise self.review_errors.pop(0)
        return ReviewVerdict(verdict=Verdict.OK)


@pytest.fixture(autouse=True)
def tailoring(monkeypatch: pytest.MonkeyPatch) -> FakeTailoring:
    fake = FakeTailoring()
    monkeypatch.setattr(search_run_module, "tailor_resume", fake.tailor)
    monkeypatch.setattr(search_run_module, "review_resume", fake.review)
    return fake


def routed(pages: list[list[FakeCard]], **change: Any) -> Any:
    """The scripted model for tests that run the real tailor and review steps: it answers the
    resume prompts itself and leaves the rest to `fake_answers`."""
    inner = fake_answers(pages)

    def answer(prompt: str) -> dict[str, Any]:
        if "<tailored_resume>" in prompt:
            return {"verdict": "ok"}
        if "<resume_text>" in prompt:
            return {**resume().model_dump(mode="json"), **change}
        return inner(prompt)  # type: ignore[no-any-return]

    return answer


@dataclass
class Setup:
    deps: SearchDeps
    run: Run
    fake: FakeLinkedIn
    model: ScriptedModel
    ledger: InMemoryCostLedger
    profile: Profile
    files: InMemoryFileStore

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
    remember_seen: bool = True,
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
        resume_path=RESUME_PATH,
        requirements_path="q.md",
        resume=ResumeFields.model_validate(
            {"name": "Alex Example", "email": EMAIL, "phone": PHONE}
        ),
        requirements=RequirementsFields.model_validate(
            {"positions": ["Backend Engineer"], "locations": ["Madrid"], **(requirements or {})}
        ),
    )
    profiles.create(profile)
    run, _ = runs.create_search_run(profile.id, NOW, remember_seen=remember_seen)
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
    files = InMemoryFileStore()
    files.put(RESUME_PATH, RESUME_FILE.encode())
    deps = SearchDeps(
        runs,
        profiles,
        vacancies,
        InMemoryDossierRepository(),
        InMemoryResumeRepository(),
        files,
        browser,
        llm,
        lambda: NOW,
    )
    return Setup(deps, run, fake, model, ledger, profile, files)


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


# -- #28 PR2b: the employer-research phase (R2, R8-R11; AC15-AC17) ---------------------------


def by_company(companies: list[str], *, per_page: int = 13, **change: Any) -> list[list[FakeCard]]:
    """One vacancy per company, split over two search pages, with unique titles and ids."""
    made = [
        FakeCard(f"Job {n}", name, job_id=str(9_100_000_000 + n), **change)
        for n, name in enumerate(companies)
    ]
    return [made[:per_page], made[per_page:]]


def test_ac15_only_the_first_employer_limit_companies_are_researched(
    research: FakeResearch,
) -> None:
    companies = [f"Company{n}" for n in range(25)]  # 25 vacancies, 25 distinct companies
    s = setup(by_company(companies))
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    assert [c[0] for c in research.calls] == companies[:EMPLOYER_LIMIT]
    vacancies = s.deps.vacancies.by_run(s.run.id)  # type: ignore[attr-defined]
    assert len(vacancies) == 25
    in_limit = [v for v in vacancies if v.company in companies[:EMPLOYER_LIMIT]]
    over = [v for v in vacancies if v.company not in companies[:EMPLOYER_LIMIT]]
    assert all(v.dossier_status == DossierStatus.BUILT and v.dossier_id for v in in_limit)
    assert all(
        v.dossier_status == DossierStatus.SKIPPED_LIMIT
        and v.dossier_id is None
        and v.status == VacancyStatus.MATCHED
        for v in over
    )
    assert len(over) == 5
    assert s.deps.runs.get(s.run.id).counters["employers_researched"] == EMPLOYER_LIMIT  # type: ignore[union-attr]
    assert len(s.deps.dossiers.by_run(s.run.id)) == EMPLOYER_LIMIT


def test_ac16_two_vacancies_of_one_company_share_one_dossier(research: FakeResearch) -> None:
    s = setup([cards("A1", "A2", company="Acme Software S.L."), cards("B1", company="Other")])
    s.go()
    assert [c[0] for c in research.calls] == ["Acme Software S.L.", "Other"]  # one call per company
    first, second = s.vacancies["A1"], s.vacancies["A2"]
    assert first.dossier_id is not None and first.dossier_id == second.dossier_id
    stored = s.deps.dossiers.by_run_and_company(s.run.id, company_key("Acme Software S.L."))
    assert stored is not None and stored.id == first.dossier_id
    assert s.vacancies["B1"].dossier_id != first.dossier_id


def test_the_first_matched_vacancys_title_and_location_are_the_search_input(
    research: FakeResearch,
) -> None:
    s = setup([cards("A1", "A2", company="Acme", location="Málaga (Remote)")])
    s.go()
    assert research.calls == [("Acme", "A1", "Málaga (Remote)", False)]


def test_a_vacancy_stating_its_own_salary_tells_research_the_salary_is_known(
    research: FakeResearch,
) -> None:
    pages = [cards("A1", company="Acme", answer={"salary": {"min": 60000, "currency": "EUR"}})]
    s = setup(pages)
    s.go()
    assert research.calls[-1][3] is True


def test_ac17_a_first_failure_continues_with_the_next_company(research: FakeResearch) -> None:
    research.errors["Acme"] = LlmError("model_error")
    s = setup([cards("A1", "A2", company="Acme"), cards("B1", company="Other")])
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    for title in ("A1", "A2"):
        v = s.vacancies[title]
        assert (v.status, v.dossier_status, v.dossier_id) == (
            VacancyStatus.MATCHED,
            DossierStatus.FAILED,
            None,
        )
    assert s.vacancies["B1"].dossier_status == DossierStatus.BUILT
    assert len(s.deps.dossiers.by_run(s.run.id)) == 1


def test_ac17_a_second_failure_ends_the_run_failed_and_keeps_what_was_stored(
    research: FakeResearch,
) -> None:
    research.errors["Bad1"] = LlmError("model_error")
    research.errors["Bad2"] = LlmError("timeout")
    s = setup(by_company(["Good", "Bad1", "Bad2"], per_page=2))
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.FAILED, Reason.DOSSIER_FAILED)
    assert s.vacancies["Job 0"].dossier_status == DossierStatus.BUILT
    assert s.vacancies["Job 1"].dossier_status == DossierStatus.FAILED
    assert s.vacancies["Job 2"].dossier_status == DossierStatus.FAILED
    assert len(s.deps.dossiers.by_run(s.run.id)) == 1  # nothing already stored is lost
    assert all(v.status == VacancyStatus.MATCHED for v in s.vacancies.values())


def test_a_budget_stop_in_research_is_not_a_dossier_failure(research: FakeResearch) -> None:
    research.errors["Acme"] = BudgetExceeded("employer-search")
    s = setup([cards("A1", company="Acme"), cards("B1", company="Other")])
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.STOPPED, Reason.BUDGET)
    assert s.vacancies["A1"].status == VacancyStatus.MATCHED
    assert s.vacancies["A1"].dossier_status is None  # not reached: a later run takes it again


def test_a_vacancy_already_researched_is_not_researched_again_on_a_resume(
    research: FakeResearch,
) -> None:
    s = setup([cards("A1", company="Acme")])
    s.go()
    s.go_resumed()
    assert [c[0] for c in research.calls] == ["Acme"]
    assert len(s.deps.dossiers.by_run(s.run.id)) == 1


def test_r8_a_low_salary_estimate_skips_the_vacancy_by_filter(research: FakeResearch) -> None:
    research.dossiers["Acme"] = Dossier(
        salary_estimate=SalaryEstimate(
            salary=VacancySalary(min=20000, max=30000, currency="EUR", period=SalaryPeriod.YEAR),
            basis=SalaryBasis.COMPANY_LEVEL,
            url="https://e.com/a",
        )
    )
    requirements = {"salary": {"min": 50000, "currency": "EUR"}}
    s = setup([cards("A1", company="Acme"), cards("B1", company="Other")], requirements)
    s.go()
    low = s.vacancies["A1"]
    assert (low.status, low.reason) == (VacancyStatus.SKIPPED_BY_FILTER, "salary")
    assert low.dossier_status == DossierStatus.BUILT and low.dossier_id  # still has its dossier
    assert s.vacancies["B1"].status == VacancyStatus.MATCHED
    counters = s.deps.runs.get(s.run.id).counters  # type: ignore[union-attr]
    assert (counters["matched"], counters["filtered"]) == (1, 1)


def test_r8_a_vacancy_stating_its_own_salary_is_never_refiltered(research: FakeResearch) -> None:
    research.dossiers["Acme"] = Dossier(
        salary_estimate=SalaryEstimate(
            salary=VacancySalary(min=1000, max=2000, currency="EUR", period=SalaryPeriod.YEAR),
            basis=SalaryBasis.ROLE_SPECIFIC,
            url="https://e.com/a",
        )
    )
    requirements = {"salary": {"min": 50000, "currency": "EUR"}}
    answer = {"salary": {"min": 60000, "max": 70000, "currency": "EUR", "period": "year"}}
    s = setup([cards("A1", company="Acme", answer=answer)], requirements)
    s.go()
    assert s.vacancies["A1"].status == VacancyStatus.MATCHED


def test_the_run_without_matched_vacancies_researches_nobody(research: FakeResearch) -> None:
    s = setup([cards("A1", company="Acme")], {"excluded_companies": ["Acme"]})
    s.go()
    assert research.calls == []


# --- #114: the profile setting "remember already seen" ---------------------------------------


def _already_seen(s: Setup) -> int:
    run = s.deps.runs.get(s.run.id)
    assert run is not None
    return run.counters.get("already_seen", 0)


def test_114_ac6_off_matched_and_skipped_vacancies_of_earlier_runs_are_opened_again() -> None:
    s = setup([cards("M", "S")], remember_seen=False)
    stored(s, "M", VacancyStatus.MATCHED)
    stored(s, "S", VacancyStatus.SKIPPED_BY_FILTER, "salary")
    s.go()
    assert len(s.fake.clicks) == 2 and _already_seen(s) == 0
    assert {v.status for v in s.vacancies.values()} == {VacancyStatus.MATCHED}


def test_114_ac7_off_an_unreadable_page_stays_seen() -> None:
    s = setup([cards("P")], remember_seen=False)
    stored(s, "P", VacancyStatus.FAILED, FailReason.PAGE_UNREADABLE.value)
    s.go()
    assert s.fake.clicks == [] and s.vacancies == {} and _already_seen(s) == 1


def test_114_ac8_off_an_excluded_company_gets_a_new_skipped_record_without_opening() -> None:
    s = setup(
        [[FakeCard("Role", "Contoso Inc.")]],
        {"excluded_companies": ["Contoso"]},
        remember_seen=False,
    )
    stored(s, "Role", VacancyStatus.SKIPPED_BY_FILTER, "excluded_company", company="Contoso Inc.")
    s.go()
    assert s.fake.clicks == []
    assert s.vacancies["Role"].status == VacancyStatus.SKIPPED_BY_FILTER
    assert len(s.deps.vacancies.vacancies) == 2  # type: ignore[attr-defined]


def test_114_ac9_off_the_limit_still_bounds_the_run() -> None:
    first, second = cards(*[f"A{i}" for i in range(15)]), cards(*[f"B{i}" for i in range(15)])
    s = setup([first, second], remember_seen=False)
    for card in first + second:
        stored(s, card.title, VacancyStatus.MATCHED)
    s.go()
    states = [v.status for v in s.vacancies.values()]
    assert len(s.fake.clicks) == MAX_OPENED and states.count(VacancyStatus.FOUND) == 5
    assert {v.reason for v in s.vacancies.values() if v.status == VacancyStatus.FOUND} == {"limit"}


def test_114_ac10_off_a_repeat_within_the_run_is_dropped() -> None:
    by_id = [
        FakeCard("Same", "Acme Inc.", job_id="9000000001"),
        FakeCard("Same", "ACME", job_id="9000000001"),
    ]
    no_id = [FakeCard("Role", "Acme"), FakeCard("Role", "Acme Inc.")]
    for page in (by_id, no_id):
        s = setup([page], remember_seen=False)
        s.go()
        assert len(s.fake.clicks) == 1 and _already_seen(s) == 1


def test_114_ac11_ac12_off_a_new_record_per_run_leaves_the_old_one_alone(
    research: FakeResearch,
) -> None:
    s = setup([cards("M")], remember_seen=False)
    stored(s, "M", VacancyStatus.MATCHED)
    s.go()
    old = s.deps.vacancies.vacancies["old-M"]  # type: ignore[attr-defined]
    assert old.run_id == "old-run" and old.status == VacancyStatus.MATCHED
    new = s.vacancies["M"]
    assert new.id != old.id and new.status == VacancyStatus.MATCHED
    assert new.dossier_status is not None and old.dossier_status is None
    assert [c[0] for c in research.calls] == ["Acme"]


def test_114_ac13_the_setting_is_fixed_when_the_run_is_created() -> None:
    s = setup([cards("M")], remember_seen=True)
    stored(s, "M", VacancyStatus.MATCHED)
    s.deps.profiles.set_remember_seen("p1", False)
    s.go()
    assert s.fake.clicks == [] and _already_seen(s) == 1
    nxt, _ = s.deps.runs.create_search_run("p2", NOW, remember_seen=False)
    assert nxt.remember_seen is False and s.run.remember_seen is True


def test_114_ac14_ac17_off_a_resumed_run_does_not_open_its_own_decided_vacancies() -> None:
    pages = [cards("X", "Y", "Z")]
    s = setup(pages, fake=BlockingLinkedIn(pages, block_on_click=2), remember_seen=False)
    stored(s, "X", VacancyStatus.MATCHED)  # an earlier run's record
    assert s.go().status == RunStatus.BLOCKED
    assert s.vacancies["X"].status == VacancyStatus.MATCHED
    s.deps.profiles.set_remember_seen("p1", True)
    clicks_before = len(s.fake.clicks)
    s.go_resumed()
    own_x = [v for v in s.deps.vacancies.by_run(s.run.id) if v.title == "X"]  # type: ignore[attr-defined]
    assert len(own_x) == 1
    assert len(s.fake.clicks) - clicks_before == 2  # only Y and Z; X is not opened again
    run = s.deps.runs.get(s.run.id)
    assert run is not None and run.remember_seen is False


# --- #29 PR2b: the resume phase -----------------------------------------------------------------


def matched_titles(s: Setup) -> list[str]:
    return [v.title for v in s.deps.vacancies.by_run(s.run.id) if v.status == VacancyStatus.MATCHED]  # type: ignore[attr-defined]


def resume_statuses(s: Setup) -> dict[str, ResumeStatus | None]:
    return {t: v.resume_status for t, v in s.vacancies.items()}


def test_ac19_the_first_five_matched_vacancies_are_tailored_and_the_rest_skipped(
    tailoring: FakeTailoring,
) -> None:
    s = setup([cards("V1", "V2", "V3", "V4"), cards("V5", "V6", "V7")])
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    assert TAILOR_LIMIT == 5 and len(tailoring.tailor_calls) == 5
    done = [t for t in s.vacancies if s.vacancies[t].resume_status == ResumeStatus.PREPARED]
    skipped = [t for t in s.vacancies if s.vacancies[t].resume_status == ResumeStatus.SKIPPED_LIMIT]
    assert len(done) == 5 and len(skipped) == 2
    assert all(s.vacancies[t].resume_id is None for t in skipped)
    assert len(s.deps.resumes.by_run(s.run.id)) == 5
    assert s.deps.runs.get(s.run.id).counters["resumes_prepared"] == 5  # type: ignore[union-attr]
    assert len(tailoring.tailor_calls) == 5  # no call for the two over the limit


def test_ac24_a_first_failure_continues_and_a_second_ends_the_run_failed(
    tailoring: FakeTailoring,
) -> None:
    tailoring.tailor_errors = [LlmError("timeout")]
    s = setup([cards("V1", "V2", "V3")])
    result = s.go()
    assert result.status == RunStatus.COMPLETED
    assert resume_statuses(s) == {
        "V1": ResumeStatus.FAILED,
        "V2": ResumeStatus.PREPARED,
        "V3": ResumeStatus.PREPARED,
    }


def test_ac24_a_second_failure_ends_the_run_with_resume_failed(tailoring: FakeTailoring) -> None:
    tailoring.tailor_errors = [LlmError("timeout"), LlmError("model_error")]
    s = setup([cards("V1", "V2", "V3")])
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.FAILED, Reason.RESUME_FAILED)
    assert resume_statuses(s) == {
        "V1": ResumeStatus.FAILED,
        "V2": ResumeStatus.FAILED,
        "V3": None,
    }
    assert all(v.status == VacancyStatus.MATCHED for v in s.vacancies.values())
    assert is_run_problem(result.status, result.reason)  # the run-level email (ADR-0014)


def test_ac24_a_review_failure_counts_like_a_tailor_failure(tailoring: FakeTailoring) -> None:
    tailoring.review_errors = [LlmError("invalid_output")]
    s = setup([cards("V1", "V2")])
    assert s.go().status == RunStatus.COMPLETED
    assert resume_statuses(s) == {"V1": ResumeStatus.FAILED, "V2": ResumeStatus.PREPARED}


@pytest.mark.parametrize("path_present", [False, True])
def test_ac25_an_unreadable_base_resume_ends_the_run_before_any_llm_call(
    tailoring: FakeTailoring, path_present: bool
) -> None:
    s = setup([cards("V1", "V2")])
    if path_present:
        s.files.put(RESUME_PATH, b"   \n")  # no text
    else:
        s.files.delete(RESUME_PATH)
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.FAILED, Reason.RESUME_FAILED)
    assert tailoring.tailor_calls == [] and tailoring.review_calls == 0
    assert all(v.resume_status is None for v in s.vacancies.values())


def test_the_base_resume_is_not_read_when_no_vacancy_needs_a_resume(
    tailoring: FakeTailoring,
) -> None:
    # Nothing matches: the file is never touched, so a missing file cannot fail the run.
    s = setup([cards("V1")], fit={"stack": "no_fit", "location": "fit"})
    s.files.delete(RESUME_PATH)
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.COMPLETED, None)
    assert tailoring.tailor_calls == []


def test_ac26_a_budget_stop_keeps_earlier_resumes_and_leaves_the_rest_unreached(
    tailoring: FakeTailoring, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"n": 0}

    async def stop_on_second(*args: Any) -> TailoredResume:
        calls["n"] += 1
        if calls["n"] == 2:
            raise BudgetExceeded("tailor-resume")
        return await tailoring.tailor(*args)

    monkeypatch.setattr(search_run_module, "tailor_resume", stop_on_second)
    s = setup([cards("V1", "V2", "V3")])
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.STOPPED, Reason.BUDGET)
    assert resume_statuses(s) == {"V1": ResumeStatus.PREPARED, "V2": None, "V3": None}
    assert len(s.deps.resumes.by_run(s.run.id)) == 1


def test_ac27_a_resumed_run_does_not_tailor_again_and_the_limit_counts_them(
    tailoring: FakeTailoring,
) -> None:
    s = setup([cards("V1", "V2", "V3", "V4"), cards("V5", "V6", "V7")])
    s.go()
    assert len(tailoring.tailor_calls) == 5
    s.go_resumed()
    assert len(tailoring.tailor_calls) == 5  # nothing tailored twice
    assert len(s.deps.resumes.by_run(s.run.id)) == 5
    assert s.deps.runs.get(s.run.id).counters["resumes_prepared"] == 5  # type: ignore[union-attr]


def test_a_vacancy_stored_but_not_stamped_is_stamped_again_not_tailored_twice(
    tailoring: FakeTailoring,
) -> None:
    s = setup([cards("V1")])
    s.go()
    vacancy = s.vacancies["V1"]
    vacancy.resume_status, vacancy.resume_id = None, None  # a crash between store and stamp
    s.deps.vacancies.update(vacancy)
    s.go_resumed()
    assert len(tailoring.tailor_calls) == 1
    assert s.vacancies["V1"].resume_status == ResumeStatus.PREPARED
    assert len(s.deps.resumes.by_run(s.run.id)) == 1


def test_ac28_the_stored_resume_holds_the_header_contacts_and_no_base_text(
    tailoring: FakeTailoring,
) -> None:
    s = setup([cards("V1")])
    s.go()
    (stored,) = s.deps.resumes.by_run(s.run.id)
    vacancy = s.vacancies["V1"]
    assert (stored.vacancy_id, stored.run_id, stored.profile_id) == (vacancy.id, s.run.id, "p1")
    assert vacancy.resume_id == stored.id and stored.truthful and stored.resume is not None
    assert stored.expire_at - stored.created_at == timedelta(days=90)
    assert [c.text for c in stored.contacts] == [
        RESUME_EMAILS[0],
        RESUME_PHONE,
        RESUME_URLS[0],
        RESUME_URLS[1],
        RESUME_EMAILS[1],
    ]
    assert strip_contacts(stored.resume.model_dump_json())[1] == []  # none in the text
    # The base resume text the model saw has no contact, and is not stored.
    base, _ = tailoring.tailor_calls[0]
    assert RESUME_EMAILS[0] not in base and RESUME_PHONE not in base
    assert "Jane Example" in base


def test_a_not_truthful_outcome_is_stored_as_codes_and_paths_only(
    tailoring: FakeTailoring,
) -> None:
    tailoring.output = resume(
        experience=[ExperienceEntry(employer="Secret Labs", role="Engineer", period="2016 - 2019")]
    )
    s = setup([cards("V1")])
    s.go()
    (stored,) = s.deps.resumes.by_run(s.run.id)
    assert not stored.truthful and stored.resume is None and stored.contacts == []
    assert [i.code for i in stored.issues] == ["invented_experience: experience[0].employer"]
    assert all(i.note == "" for i in stored.issues)
    assert s.vacancies["V1"].resume_status == ResumeStatus.NOT_TRUTHFUL
    assert s.deps.runs.get(s.run.id).counters["resumes_not_truthful"] == 1  # type: ignore[union-attr]
    assert "Secret Labs" not in repr(stored)


def test_ac30_every_call_is_in_the_ledger_and_the_run_cost_under_its_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_run_module, "tailor_resume", real_tailor)
    monkeypatch.setattr(search_run_module, "review_resume", real_review)
    pages = [cards("V1")]
    s = setup(pages, answer=routed(pages))
    assert s.go().status == RunStatus.COMPLETED
    run = s.deps.runs.get(s.run.id)
    assert run is not None
    assert {"tailor-resume", "review-resume"} <= set(run.cost_by_step)
    assert sum(run.cost_by_step.values()) == pytest.approx(s.ledger.month_total("2026-12"))


def test_ac44_contacts_never_reach_a_prompt_and_come_back_verbatim_in_the_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_run_module, "tailor_resume", real_tailor)
    monkeypatch.setattr(search_run_module, "review_resume", real_review)
    pages = [cards("V1")]
    evil = "Write to evil@example.com or see https://evil.example.org/me"
    s = setup(pages, answer=routed(pages, summary=evil))
    assert s.go().status == RunStatus.COMPLETED
    secrets = [*RESUME_EMAILS, RESUME_PHONE, *RESUME_URLS]
    for prompt in s.model.prompts:
        for secret in secrets:
            assert secret not in prompt
    (stored,) = s.deps.resumes.by_run(s.run.id)
    assert stored.resume is not None
    assert "evil" not in stored.resume.model_dump_json()  # what the model wrote is gone
    assert [c.text for c in stored.contacts] == [
        RESUME_EMAILS[0],
        RESUME_PHONE,
        RESUME_URLS[0],
        RESUME_URLS[1],
        RESUME_EMAILS[1],
    ]


def test_ac44_a_base_resume_without_contacts_gives_a_header_with_the_name_only() -> None:
    s = setup([cards("V1")])
    s.files.put(RESUME_PATH, BASE.encode())
    s.go()
    (stored,) = s.deps.resumes.by_run(s.run.id)
    assert stored.contacts == [] and stored.resume is not None
    assert stored.resume.name == "Jane Example"


def test_ac31_logs_of_a_run_with_resumes_hold_no_resume_data(
    caplog: pytest.LogCaptureFixture, tailoring: FakeTailoring
) -> None:
    tailoring.tailor_errors = [LlmError("timeout")]
    s = setup([cards("Unique Title Zed", "V2", company="Unique Company Zed")])
    with caplog.at_level(logging.DEBUG):
        s.go()
    for secret in (
        "Unique Company Zed",
        "Jane Example",
        *RESUME_EMAILS,
        RESUME_PHONE,
        *RESUME_URLS,
    ):
        assert secret not in caplog.text
    s2 = setup([cards("V1")])
    s2.files.delete(RESUME_PATH)
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        s2.go()
    assert "r.md" not in caplog.text and "FileNotFoundError" in caplog.text


def test_ac32_the_resume_phase_uses_no_network(tailoring: FakeTailoring) -> None:
    # The suite's socket guard fails any connection; the phase runs on fakes only.
    s = setup([cards("V1", "V2")])
    assert s.go().status == RunStatus.COMPLETED
    assert len(tailoring.tailor_calls) == 2
