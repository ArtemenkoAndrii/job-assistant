"""The download route (spec #30: AC3, AC4, AC13, AC14, AC17, AC18)."""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from jobfinder.domain.resumes import StoredResume
from jobfinder.domain.vacancies import ResumeStatus, VacancyStatus
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.resumes_repo import InMemoryResumeRepository, _from_doc, _to_doc
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from tests.unit.pdf_fixtures import stored
from tests.unit.test_web_runs import run_with, vacancy

URL = "/runs/{run}/vacancies/v1/resume.pdf"


def _setup(
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    *,
    resume: StoredResume | None = None,
    status: ResumeStatus = ResumeStatus.PREPARED,
) -> str:
    run_id = run_with(runs_repo, profiles_repo)
    base = resume or stored()
    resumes_repo.add(
        StoredResume(**{**base.__dict__, "id": "s1", "run_id": run_id, "vacancy_id": "v1"})
    )
    vacancies_repo.add(
        vacancy(
            1,
            run_id,
            VacancyStatus.MATCHED,
            company="Acme Ltd",
            resume_id="s1",
            resume_status=status,
        )
    )
    return run_id


def test_ac3_the_owner_gets_an_attachment_pdf_with_the_headers_of_the_spec(
    client: TestClient,
    owner_headers: dict[str, str],
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = _setup(runs_repo, profiles_repo, vacancies_repo, resumes_repo)
    response = client.get(URL.format(run=run_id), headers=owner_headers)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF") and len(response.content) <= 2 * 1024 * 1024
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment; ")
    assert 'filename="Alex Sample - Acme Ltd - 2026-12-09.pdf"' in disposition  # AC12
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    again = client.get(URL.format(run=run_id), headers=owner_headers)
    assert again.headers["content-disposition"] == disposition


def test_ac4_a_resume_read_from_a_stored_document_renders_without_migration(
    client: TestClient,
    owner_headers: dict[str, str],
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    doc = _to_doc(stored())  # the shape #29 wrote
    for key in ("pdf", "pdf_version"):
        assert key not in doc  # nothing of #30 is needed in a stored document
    run_id = _setup(
        runs_repo, profiles_repo, vacancies_repo, resumes_repo, resume=_from_doc("s1", doc)
    )
    assert client.get(URL.format(run=run_id), headers=owner_headers).status_code == 200


def test_ac13_the_url_holds_only_ids_and_no_log_holds_a_name_or_resume_text(
    client: TestClient,
    owner_headers: dict[str, str],
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    caplog: pytest.LogCaptureFixture,
) -> None:
    run_id = _setup(runs_repo, profiles_repo, vacancies_repo, resumes_repo)
    caplog.set_level(logging.DEBUG)
    url = URL.format(run=run_id)
    assert "Alex" not in url and "Acme" not in url
    client.get(url, headers=owner_headers)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    for private in ("Alex", "Sample", "Acme", "alex.sample@example.com", "Backend engineer"):
        assert private not in logged


def test_ac14_no_session_is_refused_like_every_other_route(
    client: TestClient,
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = _setup(runs_repo, profiles_repo, vacancies_repo, resumes_repo)
    assert client.get(URL.format(run=run_id)).status_code in (401, 403)


def test_ac14_unknown_mismatched_unprepared_and_expired_resumes_are_a_plain_404(
    client: TestClient,
    owner_headers: dict[str, str],
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = _setup(runs_repo, profiles_repo, vacancies_repo, resumes_repo)
    for url in (
        "/runs/unknown/vacancies/v1/resume.pdf",
        f"/runs/{run_id}/vacancies/unknown/resume.pdf",
        "/runs/other-run/vacancies/v1/resume.pdf",  # the vacancy belongs to another run
    ):
        response = client.get(url, headers=owner_headers)
        assert response.status_code == 404
        assert "Alex" not in response.text and "pdf" not in response.headers["content-type"]


@pytest.mark.parametrize(
    "case",
    ["not_truthful", "failed", "skipped_limit", "expired_but_present"],
)
def test_ac14_a_resume_that_is_not_downloadable_is_404_with_no_content(
    case: str,
    client: TestClient,
    owner_headers: dict[str, str],
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    status = {
        "not_truthful": ResumeStatus.NOT_TRUTHFUL,
        "failed": ResumeStatus.FAILED,
        "skipped_limit": ResumeStatus.SKIPPED_LIMIT,
    }.get(case, ResumeStatus.PREPARED)
    resume = (
        stored(expire_at=datetime.now(UTC) - timedelta(days=1))
        if case == "expired_but_present"
        else stored(truthful=case != "not_truthful")
    )
    run_id = _setup(
        runs_repo, profiles_repo, vacancies_repo, resumes_repo, resume=resume, status=status
    )
    response = client.get(URL.format(run=run_id), headers=owner_headers)
    assert response.status_code == 404 and "Alex" not in response.text


def test_ac17_a_render_failure_gives_a_plain_error_and_logs_only_ids_and_the_type(
    client: TestClient,
    owner_headers: dict[str, str],
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    run_id = _setup(runs_repo, profiles_repo, vacancies_repo, resumes_repo)

    def broken(_stored: StoredResume) -> bytes:
        raise RuntimeError("Alex Sample alex.sample@example.com")

    monkeypatch.setattr("jobfinder.web.resume_pdf.render_resume_pdf", broken)
    caplog.set_level(logging.DEBUG)
    response = client.get(URL.format(run=run_id), headers=owner_headers)
    assert response.status_code == 500
    assert "Alex" not in response.text and response.headers["content-type"].startswith("text/plain")
    errors = [r.getMessage() for r in caplog.records if "resume pdf failed" in r.getMessage()]
    assert errors == [f"resume pdf failed run={run_id} vacancy=v1 error=RuntimeError"]
    assert all("Alex" not in r.getMessage() for r in caplog.records)
    assert all(r.exc_info is None for r in caplog.records if "resume pdf failed" in r.getMessage())


def test_ac18_after_the_profile_is_deleted_its_pdf_can_no_longer_be_downloaded(
    client: TestClient,
    owner_headers: dict[str, str],
    runs_repo: InMemoryRunRepository,
    profiles_repo: InMemoryProfileRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = _setup(runs_repo, profiles_repo, vacancies_repo, resumes_repo)
    assert client.get(URL.format(run=run_id), headers=owner_headers).status_code == 200
    resumes_repo.delete_for_profile("id0")  # the existing cascade
    assert client.get(URL.format(run=run_id), headers=owner_headers).status_code == 404
