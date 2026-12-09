"""One search run, in code (spec #27, ADR-0015): search, deduplicate, open, filter, store.

Navigation is plain Python over `BrowserGateway`; the model only reads page text (typed output,
no tools) and judges stack and location. Before each step the loop checks that the run and the
profile still exist. Logs carry counts and reason codes only: never a title, a company, page text
or a profile value (NFR-P6).

A browser block ends the run *blocked* and a budget stop ends it *stopped*, each with its reason;
the vacancies not yet opened stay *found* with the reason, so a resume (R14) or the next run takes
them again. A resumed run keeps its counters and never exceeds 2 search pages or 25 vacancies.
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
    StaleCardError,
)
from jobfinder.domain.dossiers import (
    DOSSIER_RETENTION,
    Dossier,
    StoredDossier,
    group_by_company,
)
from jobfinder.domain.files import UploadRejected, read_upload
from jobfinder.domain.filters import company_excluded, evaluate, refilter
from jobfinder.domain.keys import company_key, title_key
from jobfinder.domain.profiles import Profile, RequirementsFields
from jobfinder.domain.resumes import RESUME_RETENTION, ContactItem, StoredResume, strip_contacts
from jobfinder.domain.runs import Reason, Run, RunStatus, retention_for
from jobfinder.domain.vacancies import (
    DossierStatus,
    FailReason,
    FitVerdict,
    FoundReason,
    ResumeStatus,
    SearchCard,
    SkipReason,
    Vacancy,
    VacancyStatus,
    link_for,
    match_key_for,
)
from jobfinder.llm.dossier import research_company
from jobfinder.llm.extraction import ExtractionError
from jobfinder.llm.gateway import BudgetExceeded, LlmError, LlmGateway
from jobfinder.llm.resume import review_resume, tailor_resume
from jobfinder.llm.vacancy_extraction import extract_search, extract_vacancy, judge_fit
from jobfinder.pipeline.resume_phase import (
    MIN_RESUME_FAILURES_FOR_RUN_FAILED,
    TAILOR_LIMIT,
    finish,
    run_loop,
)
from jobfinder.storage.dossiers_repo import DossierRepository
from jobfinder.storage.file_store import FileStore
from jobfinder.storage.profiles_repo import ProfileRepository
from jobfinder.storage.resumes_repo import ResumeRepository
from jobfinder.storage.runs_repo import RunRepository
from jobfinder.storage.vacancies_repo import VacancyRepository

log = logging.getLogger(__name__)

SEARCH_PAGES = 2  # NFR-B2
MAX_OPENED = 25  # NFR-B2
MIN_ATTEMPTS_FOR_ALL_FAILED = 3
EMPLOYER_LIMIT = 20  # NFR-B4, ADR-0016
MIN_DOSSIER_FAILURES_FOR_RUN_FAILED = 2  # #28 R10
COUNTERS = (
    "attempts",
    "pages_read",
    "cards",
    "already_seen",
    "opened",
    "matched",
    "filtered",
    "failed",
    "not_opened",
    "employers_researched",
    "resumes_prepared",
    "resumes_not_truthful",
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
    dossiers: DossierRepository
    resumes: ResumeRepository
    files: FileStore
    browser: BrowserGateway
    llm: LlmGateway
    clock: Callable[[], datetime]


def error_code(error: Exception) -> str:
    """The class of an error, never its message: a message can carry a path or file content."""
    return type(error).__name__


class _Abandoned(Exception):
    """The run or its profile is gone (a deleted profile): stop without writing."""


class _SearchFailed(Exception):
    pass


class _DossierFailed(Exception):
    """Two employers could not be researched in this execution (#28 R10)."""


class _ResumeFailed(Exception):
    """The base resume cannot be read, or two resumes failed in this execution (#29 R9)."""


class _Run:
    def __init__(self, deps: SearchDeps, run: Run) -> None:
        self.deps = deps
        self.run = run
        self.counters: dict[str, int] = {**dict.fromkeys(COUNTERS, 0), **run.counters}
        self.known_titles: set[str] = set()
        self.resumed: set[str] = set()  # vacancies read in an earlier execution of this run
        self.known_ids: set[str] = set()
        self.again_by_title: dict[str, Vacancy] = {}
        self.again_by_id: dict[str, Vacancy] = {}
        self.dossier_failures = 0  # this execution only
        self.resume_failures = 0  # this execution only

    def checkpoint(self) -> Profile:
        """Before each step: the run and its profile must still exist."""
        if self.run.profile_id is None or self.deps.runs.get(self.run.id) is None:
            raise _Abandoned
        profile = self.deps.profiles.get(self.run.profile_id)
        if profile is None:
            raise _Abandoned
        return profile

    def save(self) -> None:
        if self.deps.runs.get(self.run.id) is None:  # deleted with its profile (R17)
            raise _Abandoned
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
        if not self.run.remember_seen:
            # #114: ignore matched and skipped records of other runs. This run's own records stay
            # seen, so a resumed run does not open a vacancy it already decided; `page_unreadable`
            # failures (the only failed records in `seen`) stay seen too.
            seen = [v for v in seen if v.run_id == self.run.id or v.status == VacancyStatus.FAILED]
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
        self.save()
        return result.cards

    def deduplicate(self, cards: list[SearchCard], profile: Profile, page: int) -> list[Vacancy]:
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
                vacancy.page = page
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
                earlier.page = page
                earlier.status = VacancyStatus.FOUND
                earlier.reason = None
                self.deps.vacancies.update(earlier)
                pending.append(earlier)
                continue
            vacancy = self.new_vacancy(card, profile)
            vacancy.page = page
            self.deps.vacancies.add(vacancy)
            pending.append(vacancy)
        return pending

    async def open_all(self, pending: list[Vacancy]) -> None:
        for position, vacancy in enumerate(pending):
            if self.counters["attempts"] >= MAX_OPENED:
                for rest in pending[position:]:
                    self._set(rest, VacancyStatus.FOUND, FoundReason.LIMIT.value)
                return
            profile = self.checkpoint()
            self.counters["attempts"] += 1
            try:
                await self._open_one(vacancy, profile)
            except BrowserBlockedError, BudgetExceeded:
                if vacancy.status == VacancyStatus.FOUND and vacancy.reason is None:
                    self.counters["attempts"] -= 1  # not done: a resume tries it again
                raise
            try:
                self.checkpoint()
            except _Abandoned:
                # The profile was deleted while this page was open: remove what was just written.
                self.deps.vacancies.delete_for_profile(profile.id)
                raise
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
        except StaleCardError:
            # The browser lost the card twice: not "seen"; the next run takes it again.
            self._set(vacancy, VacancyStatus.FOUND, FoundReason.STALE_CARD.value)
            return
        except CardNotFoundError, ClickRefusedError:
            if vacancy.id in self.resumed:
                # The list shifted since the block: not "seen"; the next run takes it again.
                self._set(vacancy, VacancyStatus.FOUND, FoundReason.NOT_FOUND_ON_RESUME.value)
            else:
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

    def all_failed(self) -> bool:
        """At least three vacancies were tried and every one failed: the layout or the model has
        changed, which is a run-level problem (ADR-0014), not three unlucky vacancies."""
        attempts = self.counters["attempts"]
        return attempts >= MIN_ATTEMPTS_FOR_ALL_FAILED and self.counters["failed"] >= attempts

    def _stamp(
        self, group: list[Vacancy], status: DossierStatus, dossier_id: str | None = None
    ) -> None:
        for vacancy in group:
            vacancy.dossier_status = status
            vacancy.dossier_id = dossier_id
            self.deps.vacancies.update(vacancy)

    def _refilter(
        self, group: list[Vacancy], dossier: Dossier, requirements: RequirementsFields
    ) -> None:
        """R8: a vacancy with no stated salary of its own may now fall below the minimum."""
        for vacancy in group:
            if vacancy.fields is None:
                continue
            skipped = refilter(vacancy.fields, requirements, dossier)
            if skipped is not None:
                self._set(vacancy, VacancyStatus.SKIPPED_BY_FILTER, skipped.value)
                self.counters["matched"] -= 1
                self.counters["filtered"] += 1

    async def research_employers(self) -> None:
        """#28 R2, R8-R10: one dossier per company among this run's matched vacancies, the first
        `EMPLOYER_LIMIT` companies in match order; the others are `skipped_limit`. A company
        already stamped in an earlier execution (a resumed run) is not researched again. A
        `BudgetExceeded` is not a dossier failure: it reaches `execute()` and ends the run
        *stopped*."""
        matched = [
            v for v in self.deps.vacancies.by_run(self.run.id) if v.status == VacancyStatus.MATCHED
        ]
        for position, group in enumerate(group_by_company(matched)):
            todo = [v for v in group if v.dossier_status is None]
            if not todo:
                continue
            if position >= EMPLOYER_LIMIT:
                self._stamp(todo, DossierStatus.SKIPPED_LIMIT)
                continue
            profile = self.checkpoint()
            key = company_key(group[0].company)
            stored = self.deps.dossiers.by_run_and_company(self.run.id, key)
            if stored is None:
                stored = await self._research(group, key, profile)
                if stored is None:
                    self._stamp(todo, DossierStatus.FAILED)
                    if self.dossier_failures >= MIN_DOSSIER_FAILURES_FOR_RUN_FAILED:
                        self.save()
                        raise _DossierFailed
                    continue
            self._stamp(todo, DossierStatus.BUILT, stored.id)
            self._refilter(todo, stored.dossier, profile.requirements)
            self.save()

    async def _research(
        self, group: list[Vacancy], key: str, profile: Profile
    ) -> StoredDossier | None:
        first = group[0]
        fields = first.fields
        salary_known = any(
            v.fields is not None
            and (v.fields.salary.min is not None or v.fields.salary.max is not None)
            for v in group
        )
        try:
            dossier = await research_company(
                self.deps.llm,
                first.company,
                (fields.title if fields else None) or first.title,
                (fields.location if fields else None) or first.location,
                salary_known=salary_known,
            )
        except LlmError:
            self.dossier_failures += 1
            log.warning(
                "run %s: an employer dossier failed (%d)", self.run.id, self.dossier_failures
            )
            return None
        now = self.deps.clock()
        stored = StoredDossier(
            id=uuid.uuid4().hex,
            run_id=self.run.id,
            profile_id=profile.id,
            company_key=key,
            dossier=dossier,
            created_at=now,
            expire_at=now + DOSSIER_RETENTION,
        )
        self.deps.dossiers.add(stored)
        self.counters["employers_researched"] += 1
        return stored

    def _stamp_resume(
        self, vacancy: Vacancy, status: ResumeStatus, resume_id: str | None = None
    ) -> None:
        vacancy.resume_status = status
        vacancy.resume_id = resume_id
        self.deps.vacancies.update(vacancy)

    def read_base_resume(self, profile: Profile) -> tuple[str, list[ContactItem]]:
        """The base resume's text, read again from the profile's file (never stored) with its
        contact data removed before any prompt (R2); an unreadable file ends the run (R9)."""
        try:
            data = self.deps.files.get(profile.resume_path)
            text = read_upload(profile.resume_path, data)
        except (FileNotFoundError, UploadRejected, OSError) as error:
            log.warning(
                "run %s: the base resume could not be read (%s)", self.run.id, error_code(error)
            )
            raise _ResumeFailed from None
        return strip_contacts(text)

    async def tailor_resumes(self) -> None:
        """#29 R1, R7-R10: a resume for each matched vacancy, in match order, the first
        `TAILOR_LIMIT` of them; the others are `skipped_limit`. A vacancy that already has a status
        (a resumed run) is not done again and counts toward the limit. The base resume is read
        only once a vacancy needs it. A `BudgetExceeded` is not a failure: it reaches `execute()`.
        """
        matched = [
            v for v in self.deps.vacancies.by_run(self.run.id) if v.status == VacancyStatus.MATCHED
        ]
        base: tuple[str, list[ContactItem]] | None = None
        for position, vacancy in enumerate(matched):
            if vacancy.resume_status is not None:
                continue
            if position >= TAILOR_LIMIT:
                self._stamp_resume(vacancy, ResumeStatus.SKIPPED_LIMIT)
                continue
            profile = self.checkpoint()
            if base is None:
                base = self.read_base_resume(profile)
            await self._tailor_one(vacancy, profile, *base)
            self.save()

    async def _tailor_one(
        self, vacancy: Vacancy, profile: Profile, text: str, contacts: list[ContactItem]
    ) -> None:
        stored = self.deps.resumes.by_vacancy(self.run.id, vacancy.id)
        if stored is None:
            if vacancy.fields is None:
                self._stamp_resume(vacancy, ResumeStatus.FAILED)
                return
            fields = vacancy.fields
            try:
                result = await run_loop(
                    self.deps.llm,
                    text,
                    fields,
                    profile.requirements.tailoring_notes,
                    tailor=tailor_resume,
                    review=review_resume,
                )
                outcome = await finish(self.deps.llm, result, text, fields, review=review_resume)
            except LlmError:
                self.resume_failures += 1
                log.warning("run %s: a resume failed (%d)", self.run.id, self.resume_failures)
                self._stamp_resume(vacancy, ResumeStatus.FAILED)
                if self.resume_failures >= MIN_RESUME_FAILURES_FOR_RUN_FAILED:
                    self.save()
                    raise _ResumeFailed from None
                return
            now = self.deps.clock()
            stored = StoredResume(
                id=uuid.uuid4().hex,
                run_id=self.run.id,
                profile_id=profile.id,
                vacancy_id=vacancy.id,
                truthful=outcome.truthful,
                resume=outcome.resume,
                contacts=contacts if outcome.truthful else [],
                issues=outcome.issues,
                rounds=outcome.rounds,
                created_at=now,
                expire_at=now + RESUME_RETENTION,
            )
            self.deps.resumes.add(stored)
            self.counters["resumes_prepared" if outcome.truthful else "resumes_not_truthful"] += 1
        status = ResumeStatus.PREPARED if stored.truthful else ResumeStatus.NOT_TRUTHFUL
        self._stamp_resume(vacancy, status, stored.id)

    def count_not_opened(self) -> None:
        found = self.deps.vacancies.by_run(self.run.id)
        self.counters["not_opened"] = sum(v.status == VacancyStatus.FOUND for v in found)

    async def open_earlier(self, profile: Profile) -> list[Vacancy]:
        """A resumed run opens the vacancies it left *found* first, page by page (R14)."""
        left = [
            v for v in self.deps.vacancies.by_run(self.run.id) if v.status == VacancyStatus.FOUND
        ]
        self.resumed = {v.id for v in left}
        requirements = profile.requirements
        location = requirements.locations[0] if requirements.locations else None
        for page in sorted({v.page or 0 for v in left}):
            if self.counters["attempts"] >= MAX_OPENED:
                break
            self.checkpoint()
            self.deps.browser.open_search_page(requirements.positions, location, page)
            self.deps.browser.snapshot()
            await self.open_all([v for v in left if (v.page or 0) == page])
        return left


async def execute(deps: SearchDeps, run: Run) -> SearchOutcome:
    """Run the search for `run`, or continue it after a block. The caller (the worker) records the
    final status."""
    state = _Run(deps, run)
    pending: list[Vacancy] = []
    try:
        profile = state.checkpoint()
        if not profile.requirements.positions:
            return SearchOutcome(RunStatus.FAILED, Reason.NO_POSITIONS)
        state.load_history(profile)
        pending += await state.open_earlier(profile)
        for page in range(state.counters["pages_read"], SEARCH_PAGES):
            if state.counters["attempts"] >= MAX_OPENED:
                break
            state.checkpoint()
            cards = await state.read_page(profile, page)
            if not cards:
                break
            batch = state.deduplicate(cards, profile, page)
            pending += batch
            await state.open_all(batch)
        await state.research_employers()
        await state.tailor_resumes()
        outcome = SearchOutcome(RunStatus.COMPLETED)
        if state.all_failed():
            outcome = SearchOutcome(RunStatus.FAILED, Reason.ALL_VACANCIES_FAILED)
    except _Abandoned:
        log.info("run %s: the run or its profile is gone; stopped without writing", run.id)
        return SearchOutcome(RunStatus.STOPPED, Reason.PROFILE_DELETED)
    except NoPositionsError:
        return SearchOutcome(RunStatus.FAILED, Reason.NO_POSITIONS)
    except BrowserBlockedError as blocked:
        state.leave_found(pending, FoundReason.BLOCKED)
        outcome = SearchOutcome(RunStatus.BLOCKED, blocked.reason)
    except BudgetExceeded:
        state.leave_found(pending, FoundReason.STOPPED)
        outcome = SearchOutcome(RunStatus.STOPPED, Reason.BUDGET)
    except _SearchFailed:
        outcome = SearchOutcome(RunStatus.FAILED, Reason.INTERNAL_ERROR)
    except _DossierFailed:
        outcome = SearchOutcome(RunStatus.FAILED, Reason.DOSSIER_FAILED)
    except _ResumeFailed:
        outcome = SearchOutcome(RunStatus.FAILED, Reason.RESUME_FAILED)
    state.count_not_opened()
    try:
        state.save()
    except _Abandoned:
        return SearchOutcome(RunStatus.STOPPED, Reason.PROFILE_DELETED)
    log.info("run %s counters %s", run.id, state.counters)
    return outcome
