"""When a resume can be downloaded (spec #30: AC2, AC14; one predicate for page and route)."""

from datetime import UTC, datetime, timedelta

import pytest

from jobfinder.domain.vacancies import ResumeStatus, Vacancy, VacancyStatus
from jobfinder.pdf.availability import pdf_available
from jobfinder.web.run_view import RESUME_EXPIRED_TEXT, row
from tests.unit.pdf_fixtures import stored
from tests.unit.test_web_runs import vacancy

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _vacancy(status: ResumeStatus | None = ResumeStatus.PREPARED) -> Vacancy:
    return vacancy(1, "r1", VacancyStatus.MATCHED, resume_id="s1", resume_status=status)


def test_ac2_a_prepared_truthful_unexpired_resume_is_available() -> None:
    assert pdf_available(_vacancy(), stored(expire_at=NOW + timedelta(days=1)), NOW)


@pytest.mark.parametrize(
    "status",
    [ResumeStatus.NOT_TRUTHFUL, ResumeStatus.FAILED, ResumeStatus.SKIPPED_LIMIT, None],
)
def test_ac2_any_other_status_is_not_available(status: ResumeStatus | None) -> None:
    assert not pdf_available(_vacancy(status), stored(expire_at=NOW + timedelta(days=1)), NOW)


def test_ac2_a_removed_untruthful_empty_or_expired_resume_is_not_available() -> None:
    future = NOW + timedelta(days=1)
    assert not pdf_available(_vacancy(), None, NOW)
    assert not pdf_available(_vacancy(), stored(truthful=False, expire_at=future), NOW)
    assert not pdf_available(_vacancy(), stored(expire_at=NOW), NOW)  # expire_at == now
    assert not pdf_available(_vacancy(), stored(expire_at=NOW - timedelta(seconds=1)), NOW)


def test_ac2_the_page_and_the_route_predicate_agree_for_every_case() -> None:
    future = NOW + timedelta(days=1)
    cases = [
        (_vacancy(), stored(expire_at=future)),
        (_vacancy(), stored(expire_at=NOW - timedelta(days=1))),  # expired, not yet removed
        (_vacancy(), stored(truthful=False, expire_at=future)),
        (_vacancy(ResumeStatus.NOT_TRUTHFUL), stored(truthful=False, expire_at=future)),
        (_vacancy(ResumeStatus.FAILED), stored(expire_at=future)),
    ]
    for vac, resume in cases:
        shown = row(vac, None, {resume.id: resume}, False, NOW).resume_pdf_link is not None
        assert shown == pdf_available(vac, resume, NOW)


def test_ac2_an_expired_resume_that_is_still_stored_shows_the_expired_line_and_no_link() -> None:
    expired = stored(expire_at=NOW - timedelta(days=1))
    shown = row(_vacancy(), None, {expired.id: expired}, False, NOW)
    assert shown.resume is None and shown.resume_pdf_link is None
    assert shown.resume_note == RESUME_EXPIRED_TEXT


def test_ac1_a_prepared_resume_links_to_its_pdf_route() -> None:
    good = stored(expire_at=NOW + timedelta(days=1))
    shown = row(_vacancy(), None, {good.id: good}, False, NOW)
    assert shown.resume_pdf_link == "/runs/r1/vacancies/v1/resume.pdf"
