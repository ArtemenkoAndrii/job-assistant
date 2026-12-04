"""Run pages and buttons (spec #27: AC53 to AC60, AC63)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from jobfinder.domain.keys import title_key
from jobfinder.domain.profiles import RequirementsFields
from jobfinder.domain.runs import RETENTION_SEARCH, Reason, RunStatus
from jobfinder.domain.vacancies import Vacancy, VacancyStatus
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from tests.conftest import FakeJobStarter
from tests.unit.test_web_profiles import make_profile
from tests.unit.web_helpers import post_headers

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


def vacancy(n: int, run: str, status: VacancyStatus, **change: object) -> Vacancy:
    values: dict[str, object] = {
        "id": f"v{n}",
        "profile_id": "id0",
        "run_id": run,
        "title": f"Title {n}",
        "company": f"Company {n}",
        "title_key": title_key(f"Company {n}", f"Title {n}"),
        "status": status,
        "created_at": NOW,
        "expire_at": NOW + RETENTION_SEARCH,
    }
    values.update(change)
    return Vacancy(**values)  # type: ignore[arg-type]


def test_ac53_run_now_is_a_button_and_is_disabled_with_a_reason_without_a_position(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    profiles_repo.create(make_profile(0))
    nopos = make_profile(1)
    nopos.requirements = RequirementsFields()
    profiles_repo.create(nopos)
    html = client.get("/profiles", headers=owner_headers).text
    assert 'action="/profiles/id0/runs"' in html
    assert 'action="/profiles/id1/runs"' not in html
    assert "has no position to search for" in html and "disabled" in html


def test_ac54_run_now_queues_one_run_starts_the_worker_and_lands_on_its_page(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    job_starter: FakeJobStarter,
) -> None:
    profiles_repo.create(make_profile(0))
    response = client.post("/profiles/id0/runs", headers=post_headers(owner_headers))
    assert response.status_code == 303
    (run,) = runs_repo.runs.values()
    assert response.headers["location"] == f"/runs/{run.id}" and job_starter.calls == 1
    page = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "Waiting for the worker" in page and 'hx-trigger="every 3s"' in page
    again = client.post("/profiles/id0/runs", headers=post_headers(owner_headers))
    assert again.headers["location"] == f"/runs/{run.id}" and len(runs_repo.runs) == 1
    assert job_starter.calls == 2  # a queued run is started again by hand (R1)
    assert 'href="/runs/' in client.get("/profiles", headers=owner_headers).text  # "View run"
    runs_repo.mark_running(run.id, NOW)
    assert "Running" in client.get(f"/runs/{run.id}", headers=owner_headers).text
    client.post("/profiles/id0/runs", headers=post_headers(owner_headers))
    assert job_starter.calls == 2  # a running run is not started again


def test_ac54_a_start_failure_is_shown_and_the_same_button_starts_it_again(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    job_starter: FakeJobStarter,
) -> None:
    profiles_repo.create(make_profile(0))
    job_starter.fail = True
    client.post("/profiles/id0/runs", headers=post_headers(owner_headers))
    (run,) = runs_repo.runs.values()
    page = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "The worker could not be started" in page and 'action="/profiles/id0/runs"' in page
    job_starter.fail = False
    client.post("/profiles/id0/runs", headers=post_headers(owner_headers))
    assert "could not be started" not in client.get(f"/runs/{run.id}", headers=owner_headers).text


def test_run_now_for_a_missing_profile_or_without_a_position_is_refused(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    headers = post_headers(owner_headers)
    assert client.post("/profiles/nope/runs", headers=headers).status_code == 404
    nopos = make_profile(0)
    nopos.requirements = RequirementsFields()
    profiles_repo.create(nopos)
    assert client.post("/profiles/id0/runs", headers=headers).status_code == 400


def test_ac55_a_finished_run_shows_counts_cost_rows_and_a_separate_not_opened_group(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW)
    runs_repo.mark_running(run.id, NOW)
    runs_repo.save_progress(
        run.id,
        {
            "cards": 9,
            "already_seen": 2,
            "opened": 5,
            "matched": 1,
            "filtered": 2,
            "failed": 1,
            "not_opened": 1,
        },
        {"extract-vacancy": 0.0123, "judge-fit": 0.0010},
    )
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    vacancies_repo.add(
        vacancy(1, run.id, VacancyStatus.MATCHED, job_id="4000000001", location="Lakeside")
    )
    vacancies_repo.add(vacancy(2, run.id, VacancyStatus.SKIPPED_BY_FILTER, reason="salary"))
    vacancies_repo.add(vacancy(3, run.id, VacancyStatus.FAILED, reason="page_unreadable"))
    vacancies_repo.add(vacancy(4, run.id, VacancyStatus.FOUND, reason="limit", job_id="4000000004"))
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "Profile 0" in html and "Completed" in html and "$0.0133" in html
    for label, value in (
        ("Cards read", 9),
        ("Already seen", 2),
        ("Opened", 5),
        ("Matched", 1),
        ("Skipped by filter", 2),
        ("Failed", 1),
        ("Not opened", 1),
    ):
        assert re.search(rf"<dt>{label}</dt><dd>{value}</dd>", html)
    assert "Title 1" in html and "Company 1 · Lakeside" in html and "Salary below" in html
    assert "The page could not be read" in html
    head, _, tail = html.partition("<h2>Not opened</h2>")
    assert "Title 4" in tail and "Title 4" not in head and "Over the limit" in tail
    assert "https://www.linkedin.com/jobs/view/4000000001" in html
    assert "hx-trigger" not in html  # a finished run does not poll


def test_ac56_only_a_blocked_run_offers_resume_with_what_to_do(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    job_starter: FakeJobStarter,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW)
    runs_repo.finish(run.id, RunStatus.BLOCKED, NOW, reason=Reason.LOGIN_WALL)
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "Sign in to A-1" in html and "then resume the run" in html and "Resume run" in html
    response = client.post(f"/runs/{run.id}/resume", headers=post_headers(owner_headers))
    assert response.status_code == 303 and job_starter.calls == 1
    assert runs_repo.runs[run.id].status == RunStatus.QUEUED
    runs_repo.finish(run.id, RunStatus.FAILED, NOW, reason=Reason.INTERNAL_ERROR)
    assert "Resume run" not in client.get(f"/runs/{run.id}", headers=owner_headers).text
    client.post(f"/runs/{run.id}/resume", headers=post_headers(owner_headers))
    assert runs_repo.runs[run.id].status == RunStatus.FAILED and job_starter.calls == 1
    missing = client.post("/runs/nope/resume", headers=post_headers(owner_headers))
    assert missing.status_code == 404


def test_ac57_values_are_escaped_and_only_digit_ids_become_links(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW)
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    vacancies_repo.add(
        vacancy(
            1,
            run.id,
            VacancyStatus.MATCHED,
            title="<script>alert(1)</script>",
            company='"><img src=x>',
            job_id="123",
            link="javascript:alert(1)",
        )
    )
    vacancies_repo.add(
        vacancy(
            2, run.id, VacancyStatus.MATCHED, job_id="12/../x", link="https://evil.example.test/"
        )
    )
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "<script>alert" not in html and "<img src=x>" not in html
    assert "&lt;script&gt;" in html
    hrefs = re.findall(r'href="(https?:[^"]*)"', html)
    assert hrefs == ["https://www.linkedin.com/jobs/view/123"]
    assert "javascript:" not in html and "evil.example" not in html


def test_ac58_the_list_is_empty_or_holds_the_latest_twenty_newest_first(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    assert "No runs yet" in client.get("/runs", headers=owner_headers).text
    profiles_repo.create(make_profile(0))
    for n in range(22):
        run, _ = runs_repo.create_search_run("id0", NOW.replace(day=1 + n // 2, hour=n % 2))
        runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    html = client.get("/runs", headers=owner_headers).text
    assert html.count('class="card"') == 20 and "Profile 0" in html and "Completed" in html
    dates = re.findall(r"<p>(\d+ Dec 2026, \d\d:\d\d UTC)</p>", html)
    assert dates[0].startswith("11 Dec") and dates == sorted(dates, key=_key, reverse=True)


def _key(text: str) -> tuple[int, str]:
    return int(text.split()[0]), text.split(", ")[1]


def test_ac59_the_delete_page_names_the_profile_and_what_goes(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    profiles_repo.create(make_profile(0))
    html = client.get("/profiles/id0/delete", headers=owner_headers).text
    assert "Profile 0" in html and "its runs and the vacancies they found are deleted" in html
    assert "files" in html


def test_ac60_a_missing_run_is_404_and_the_fragment_is_the_body_only(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    assert client.get("/runs/nope", headers=owner_headers).status_code == 404
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW)
    fragment = client.get(f"/runs/{run.id}", headers={**owner_headers, "hx-request": "true"})
    assert "<html" not in fragment.text and 'id="run"' in fragment.text
    assert fragment.headers["cache-control"] == "no-store"


def test_every_found_reason_has_words_on_the_run_page() -> None:
    from jobfinder.domain.vacancies import FoundReason
    from jobfinder.web.run_view import VACANCY_REASON_TEXT

    assert all(reason.value in VACANCY_REASON_TEXT for reason in FoundReason)


def test_a_stale_card_is_shown_in_the_not_opened_group(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW)
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    vacancies_repo.add(vacancy(1, run.id, VacancyStatus.FOUND, reason="stale_card"))
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert (
        "The browser lost the card; the next run tries again"
        in html.partition("Not opened</h2>")[2]
    )
