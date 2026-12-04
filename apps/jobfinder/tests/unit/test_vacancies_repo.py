"""The vacancy repository (spec #27: AC25, AC26, AC26a, AC48)."""

from datetime import UTC, datetime, timedelta

from jobfinder.domain.keys import title_key
from jobfinder.domain.runs import RETENTION_SEARCH
from jobfinder.domain.vacancies import (
    FailReason,
    Vacancy,
    VacancyFields,
    VacancyStatus,
)
from jobfinder.storage.vacancies_repo import (
    InMemoryVacancyRepository,
    _from_doc,  # pyright: ignore[reportPrivateUsage]
    _to_doc,  # pyright: ignore[reportPrivateUsage]
)

T0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def vacancy(
    n: int, status: VacancyStatus, reason: str | None = None, profile: str = "p1", run: str = "r1"
) -> Vacancy:
    return Vacancy(
        id=f"v{n}",
        profile_id=profile,
        run_id=run,
        title=f"Title {n}",
        company="Acme",
        title_key=title_key("Acme", f"Title {n}"),
        status=status,
        reason=reason,
        created_at=T0 + timedelta(minutes=n),
        expire_at=T0 + RETENTION_SEARCH,
    )


def test_ac25_matched_skipped_and_unreadable_vacancies_are_seen() -> None:
    repo = InMemoryVacancyRepository()
    for n, (status, reason) in enumerate(
        [
            (VacancyStatus.MATCHED, None),
            (VacancyStatus.SKIPPED_BY_FILTER, "salary"),
            (VacancyStatus.FAILED, FailReason.PAGE_UNREADABLE.value),
        ]
    ):
        repo.add(vacancy(n, status, reason))
    assert len(repo.seen("p1")) == 3 and repo.reopenable("p1") == []


def test_a_vacancy_whose_card_was_not_found_is_a_candidate_again_not_seen() -> None:
    repo = InMemoryVacancyRepository()
    repo.add(vacancy(1, VacancyStatus.FAILED, FailReason.CARD_NOT_FOUND.value))
    assert [v.id for v in repo.reopenable("p1")] == ["v1"]
    assert repo.seen("p1") == []


def test_ac26_ac26a_found_and_llm_error_vacancies_are_candidates_again() -> None:
    repo = InMemoryVacancyRepository()
    repo.add(vacancy(1, VacancyStatus.FOUND, "limit"))
    repo.add(vacancy(2, VacancyStatus.FAILED, FailReason.LLM_ERROR.value))
    repo.add(vacancy(3, VacancyStatus.MATCHED))
    assert {v.id for v in repo.reopenable("p1")} == {"v1", "v2"}
    assert {v.id for v in repo.seen("p1")} == {"v3"}


def test_a_vacancy_whose_details_pane_was_not_found_is_a_candidate_again_not_seen() -> None:
    repo = InMemoryVacancyRepository()
    repo.add(vacancy(1, VacancyStatus.FAILED, FailReason.DETAILS_NOT_FOUND.value))
    assert [v.id for v in repo.reopenable("p1")] == ["v1"]
    assert repo.seen("p1") == []


def test_vacancies_are_per_profile_and_per_run() -> None:
    repo = InMemoryVacancyRepository()
    repo.add(vacancy(1, VacancyStatus.MATCHED, profile="p1", run="r1"))
    repo.add(vacancy(2, VacancyStatus.MATCHED, profile="p2", run="r2"))
    assert [v.id for v in repo.seen("p1")] == ["v1"]
    assert [v.id for v in repo.by_run("r2")] == ["v2"]


def test_ac48_a_vacancy_expires_twelve_months_after_the_run_was_created() -> None:
    assert vacancy(1, VacancyStatus.FOUND).expire_at == T0 + timedelta(days=365)


def test_the_stored_document_holds_typed_fields_and_no_description_or_page_text() -> None:
    fields = VacancyFields.model_validate(
        {
            "title": "Dev",
            "company": "Acme",
            "work_mode": "remote",
            "salary": {"min": 50_000, "currency": "EUR", "period": "year"},
            "stack_required": [["Python"]],
            "visa_sponsorship": "yes",
        }
    )
    stored = vacancy(1, VacancyStatus.MATCHED)
    stored.title = "Dev"  # the header values are the card values, as in a run
    stored.fields = fields
    stored.job_id = "9000000001"
    doc = _to_doc(stored)
    assert doc["match_key"] == "linkedin:9000000001"
    assert not {"description", "page_text", "snapshot", "text"} & set(doc)
    assert _from_doc("v1", doc).fields == fields
