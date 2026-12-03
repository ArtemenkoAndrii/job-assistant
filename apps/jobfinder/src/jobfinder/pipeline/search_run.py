"""One search run, in code (spec #27, ADR-0015): search, deduplicate, open, filter, store.

Navigation is plain Python over `BrowserGateway`; the model only reads page text (typed output,
no tools) and judges stack and location. Before each step the loop checks that the run and the
profile still exist. Logs carry counts and reason codes only: never a title, a company, page text
or a profile value (NFR-P6).

Until PR3b a browser block or a budget stop ends the run as *failed* with the reason, and the
vacancies not yet opened stay *found* with the reason, so the next run takes them again.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from jobfinder.browser.gateway import (
    BrowserBlockedError,
    BrowserGateway,
    CardNotFoundError,
    ClickRefusedError,
    DetailsNotFoundError,
    NoPositionsError,
)
from jobfinder.domain.filters import company_excluded, evaluate
from jobfinder.domain.keys import title_key
from jobfinder.domain.profiles import Profile
from jobfinder.domain.runs import Reason, Run, RunStatus, retention_for
from jobfinder.domain.vacancies import (
    FailReason,
    FitVerdict,
    FoundReason,
    SearchCard,
    SkipReason,
    Vacancy,
    VacancyStatus,
    link_for,
    match_key_for,
)
from jobfinder.llm.extraction import ExtractionError
from jobfinder.llm.gateway import BudgetExceeded, LlmGateway
from jobfinder.llm.vacancy_extraction import extract_search, extract_vacancy, judge_fit
from jobfinder.storage.profiles_repo import ProfileRepository
from jobfinder.storage.runs_repo import RunRepository
from jobfinder.storage.vacancies_repo import VacancyRepository

log = logging.getLogger(__name__)

SEARCH_PAGES = 2  # NFR-B2
MAX_OPENED = 25  # NFR-B2
COUNTERS = (
    "pages_read",
    "cards",
    "already_seen",
    "opened",
    "matched",
    "filtered",
    "failed",
    "not_opened",
)
_UNREADABLE = {"invalid_output", "too_long"}


@dataclass(frozen=True)
class SearchOutcome:
    status: RunStatus
    reason: Reason | None = None


@dataclass
class SearchDeps:
    runs: RunRepository
    profiles: ProfileRepository
    vacancies: VacancyRepository
    browser: BrowserGateway
    llm: LlmGateway
    clock: Callable[[], datetime]


class _Abandoned(Exception):
    """The run or its profile is gone (a deleted profile): stop without writing."""


class _SearchFailed(Exception):
    pass


class _Run:
    def __init__(self, deps: SearchDeps, run: Run) -> None:
        self.deps = deps
        self.run = run
        self.counters: dict[str, int] = dict.fromkeys(COUNTERS, 0)
        self.attempts = 0  # vacancy pages opened or tried: the limit counts these
        self.known_titles: set[str] = set()
        self.known_ids: set[str] = set()
        self.again_by_title: dict[str, Vacancy] = {}
        self.again_by_id: dict[str, Vacancy] = {}

    def checkpoint(self) -> Profile:
        """Before each step: the run and its profile must still exist."""
        if self.run.profile_id is None or self.deps.runs.get(self.run.id) is None:
            raise _Abandoned
        profile = self.deps.profiles.get(self.run.profile_id)
        if profile is None:
            raise _Abandoned
        return profile

    def save(self) -> None:
        self.deps.runs.save_progress(self.run.id, self.counters, dict(self.deps.llm.cost_by_step))

    def new_vacancy(self, card: SearchCard, profile: Profile) -> Vacancy:
        now = self.deps.clock()
        return Vacancy(
            id=uuid.uuid4().hex,
            profile_id=profile.id,
            run_id=self.run.id,
            title=card.title,
            company=card.company,
            location=card.location,
            title_key=title_key(card.company, card.title),
            status=VacancyStatus.FOUND,
            created_at=now,
            expire_at=now + retention_for(self.run.kind),
            job_id=card.job_id,
            link=link_for(card.job_id) if card.job_id else None,
        )

    def load_history(self, profile: Profile) -> None:
        """One read of the profile's stored vacancies, compared in memory (spec Design, Data)."""
        seen = self.deps.vacancies.seen(profile.id)
        self.known_ids = {v.match_key for v in seen if v.match_key}
        self.known_titles = {v.title_key for v in seen}
        again = self.deps.vacancies.reopenable(profile.id)
        self.again_by_title = {v.title_key: v for v in again}
        self.again_by_id = {v.match_key: v for v in again if v.match_key}

    async def read_page(self, profile: Profile, page: int) -> list[SearchCard]:
        requirements = profile.requirements
        location = requirements.locations[0] if requirements.locations else None
        self.deps.browser.open_search_page(requirements.positions, location, page)
        snapshot = self.deps.browser.snapshot()
        try:
            result = await extract_search(self.deps.llm, snapshot)
        except ExtractionError as error:
            if error.reason == "budget":
                raise BudgetExceeded from None
            raise _SearchFailed from None
        self.counters["pages_read"] += 1
        return result.cards

    def deduplicate(self, cards: list[SearchCard], profile: Profile) -> list[Vacancy]:
        """Drop seen and repeated cards, store excluded ones, return the vacancies to open."""
        pending: list[Vacancy] = []
        for card in cards:
            self.counters["cards"] += 1
            key = title_key(card.company, card.title)
            match = match_key_for(card.job_id)
            if key in self.known_titles or (match and match in self.known_ids):
                self.counters["already_seen"] += 1
                continue
            self.known_titles.add(key)
            if match:
                self.known_ids.add(match)
            if company_excluded(card.company, profile.requirements.excluded_companies):
                vacancy = self.new_vacancy(card, profile)
                vacancy.status = VacancyStatus.SKIPPED_BY_FILTER
                vacancy.reason = SkipReason.EXCLUDED_COMPANY.value
                self.deps.vacancies.add(vacancy)
                self.counters["filtered"] += 1
                continue
            earlier = self.again_by_title.get(key) or (
                self.again_by_id.get(match) if match else None
            )
            if earlier is not None:
                earlier.run_id = self.run.id
                earlier.status = VacancyStatus.FOUND
                earlier.reason = None
                self.deps.vacancies.update(earlier)
                pending.append(earlier)
                continue
            vacancy = self.new_vacancy(card, profile)
            self.deps.vacancies.add(vacancy)
            pending.append(vacancy)
        return pending

    async def open_all(self, pending: list[Vacancy]) -> None:
        for position, vacancy in enumerate(pending):
            if self.attempts >= MAX_OPENED:
                for rest in pending[position:]:
                    self._set(rest, VacancyStatus.FOUND, FoundReason.LIMIT.value)
                    self.counters["not_opened"] += 1
                return
            profile = self.checkpoint()
            self.attempts += 1
            await self._open_one(vacancy, profile)
            self.save()

    def _set(self, vacancy: Vacancy, status: VacancyStatus, reason: str | None) -> None:
        vacancy.status = status
        vacancy.reason = reason
        self.deps.vacancies.update(vacancy)

    def _fail(self, vacancy: Vacancy, reason: FailReason) -> None:
        self._set(vacancy, VacancyStatus.FAILED, reason.value)
        self.counters["failed"] += 1

    async def _open_one(self, vacancy: Vacancy, profile: Profile) -> None:
        browser = self.deps.browser
        try:
            browser.open_card(vacancy.title, vacancy.company)
        except CardNotFoundError, ClickRefusedError:
            self._fail(vacancy, FailReason.CARD_NOT_FOUND)
            return
        self.counters["opened"] += 1
        try:
            snapshot = browser.snapshot("vacancy")
        except DetailsNotFoundError:
            self._fail(vacancy, FailReason.DETAILS_NOT_FOUND)
            return
        job_id = browser.current_job_id()
        if job_id and not vacancy.job_id:
            vacancy.job_id = job_id
            vacancy.link = link_for(job_id)
        try:
            fields = await extract_vacancy(self.deps.llm, snapshot)
        except ExtractionError as error:
            self._extraction_failed(vacancy, error)
            return
        vacancy.fields = fields
        requirements = profile.requirements

        async def judge() -> FitVerdict:
            return await judge_fit(self.deps.llm, requirements, fields)

        try:
            skipped = await evaluate(fields, requirements, judge)
        except ExtractionError as error:
            self._extraction_failed(vacancy, error)
            return
        if skipped is None:
            self._set(vacancy, VacancyStatus.MATCHED, None)
            self.counters["matched"] += 1
        else:
            self._set(vacancy, VacancyStatus.SKIPPED_BY_FILTER, skipped.value)
            self.counters["filtered"] += 1

    def _extraction_failed(self, vacancy: Vacancy, error: ExtractionError) -> None:
        if error.reason == "budget":
            raise BudgetExceeded from None
        reason = FailReason.PAGE_UNREADABLE if error.reason in _UNREADABLE else FailReason.LLM_ERROR
        self._fail(vacancy, reason)

    def leave_found(self, pending: list[Vacancy], reason: FoundReason) -> None:
        """After a block or a stop: what was not opened stays *found*, to be taken again."""
        for vacancy in pending:
            if vacancy.status == VacancyStatus.FOUND and vacancy.reason is None:
                self._set(vacancy, VacancyStatus.FOUND, reason.value)
                self.counters["not_opened"] += 1


async def execute(deps: SearchDeps, run: Run) -> SearchOutcome:
    """Run the search for `run`. The caller (the worker) records the final status."""
    state = _Run(deps, run)
    pending: list[Vacancy] = []
    try:
        profile = state.checkpoint()
        if not profile.requirements.positions:
            return SearchOutcome(RunStatus.FAILED, Reason.NO_POSITIONS)
        state.load_history(profile)
        for page in range(SEARCH_PAGES):
            state.checkpoint()
            cards = await state.read_page(profile, page)
            if not cards:
                break
            batch = state.deduplicate(cards, profile)
            pending += batch
            await state.open_all(batch)
            if state.attempts >= MAX_OPENED:
                break
        outcome = SearchOutcome(RunStatus.COMPLETED)
    except _Abandoned:
        log.info("run %s: the run or its profile is gone; stopped without writing", run.id)
        return SearchOutcome(RunStatus.STOPPED, Reason.PROFILE_DELETED)
    except NoPositionsError:
        return SearchOutcome(RunStatus.FAILED, Reason.NO_POSITIONS)
    except BrowserBlockedError as blocked:
        state.leave_found(pending, FoundReason.BLOCKED)
        outcome = SearchOutcome(RunStatus.FAILED, blocked.reason)
    except BudgetExceeded:
        state.leave_found(pending, FoundReason.STOPPED)
        outcome = SearchOutcome(RunStatus.FAILED, Reason.BUDGET)
    except _SearchFailed:
        outcome = SearchOutcome(RunStatus.FAILED, Reason.INTERNAL_ERROR)
    state.save()
    log.info("run %s counters %s", run.id, state.counters)
    return outcome
