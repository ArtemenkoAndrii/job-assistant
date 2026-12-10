"""Run pages and buttons (spec #27: AC53 to AC60, AC63)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from jobfinder.domain.dossiers import (
    DOSSIER_RETENTION,
    Dossier,
    DossierFact,
    SalaryBasis,
    SalaryEstimate,
    StoredDossier,
)
from jobfinder.domain.keys import title_key
from jobfinder.domain.profiles import RequirementsFields
from jobfinder.domain.resumes import (
    RESUME_RETENTION,
    AddedSkill,
    ContactItem,
    ContactKind,
    EducationEntry,
    ExperienceEntry,
    IssueKind,
    OtherSection,
    ReviewIssue,
    SkillGroup,
    StoredResume,
    TailoredResume,
)
from jobfinder.domain.runs import RETENTION_SEARCH, Reason, RunStatus
from jobfinder.domain.vacancies import (
    DossierStatus,
    ResumeStatus,
    SalaryPeriod,
    Vacancy,
    VacancyFields,
    VacancySalary,
    VacancyStatus,
)
from jobfinder.storage.dossiers_repo import InMemoryDossierRepository
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.resumes_repo import InMemoryResumeRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from jobfinder.web.run_view import estimate_row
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
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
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
    stated = VacancyFields(
        title="Title 2", company="Company 2", salary=VacancySalary(min=30000, currency="EUR")
    )
    vacancies_repo.add(
        vacancy(2, run.id, VacancyStatus.SKIPPED_BY_FILTER, reason="salary", fields=stated)
    )
    vacancies_repo.add(vacancy(3, run.id, VacancyStatus.FAILED, reason="page_unreadable"))
    vacancies_repo.add(vacancy(4, run.id, VacancyStatus.FOUND, reason="limit", job_id="4000000004"))
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "Profile 0" in html and "Completed" in html and "$0.0133" in html
    assert "1 matched of 5 opened · 0 resumes ready" in re.sub(
        r"<[^>]+>", "", html
    )  # the lead is split into spans
    for label, value in (
        ("Cards read", 9),
        ("Already seen", 2),
        ("Opened", 5),
        ("Skipped by filter", 2),
        ("Failed", 1),
        ("Not opened", 1),
    ):
        assert re.search(rf"<dt>{label}</dt><dd>{value}</dd>", html)
    assert "<dt>Matched</dt>" not in html  # Matched leads the page, it is not in the strip
    assert "Title 1" in html and "Company 1 · Lakeside" in html
    assert "Title 2" not in html and "Title 3" not in html  # other tabs
    head, _, tail = html.partition('<details class="not-opened">')
    assert "Title 4" in tail and "Title 4" not in head and "Over the limit" in tail
    assert "https://www.linkedin.com/jobs/view/4000000001" in html
    assert 'hx-trigger="every 3s"' not in html  # a finished run does not poll
    skipped = client.get(f"/runs/{run.id}?tab=skipped", headers=owner_headers).text
    assert "Title 2" in skipped and "Salary below your minimum" in skipped
    assert "Title 1" not in skipped
    failed = client.get(f"/runs/{run.id}?tab=failed", headers=owner_headers).text
    assert "Title 3" in failed and "The page could not be read" in failed


def test_ac56_only_a_blocked_run_offers_resume_with_what_to_do(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    job_starter: FakeJobStarter,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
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


def test_a_browser_tool_error_run_page_shows_the_message_and_the_hint(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.finish(run.id, RunStatus.BLOCKED, NOW, reason=Reason.BROWSER_TOOL_ERROR)
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "A-1 answered with an error from a browser tool." in html
    assert "Check A-1&#39;s logs, then resume the run." in html and "Resume run" in html


def test_ac57_values_are_escaped_and_only_digit_ids_become_links(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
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
        run, _ = runs_repo.create_search_run(
            "id0", NOW.replace(day=1 + n // 2, hour=n % 2), remember_seen=True
        )
        runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    html = client.get("/runs", headers=owner_headers).text
    assert html.count('<li class="row">') == 20 and "Profile 0" in html and "Completed" in html
    assert html.count("<tr>") == 21  # the header row and the latest twenty
    dates = re.findall(r'<td><a href="/runs/[^"]+">(\d+ Dec, \d\d:\d\d Madrid)</a>', html)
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
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    for path, marker in (("status", 'id="run-status"'), ("vacancies", 'id="run-vacancies"')):
        fragment = client.get(
            f"/runs/{run.id}/{path}", headers={**owner_headers, "hx-request": "true"}
        )
        assert "<html" not in fragment.text and marker in fragment.text
        assert fragment.headers["cache-control"] == "no-store"
        assert client.get(f"/runs/nope/{path}", headers=owner_headers).status_code == 404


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
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    vacancies_repo.add(vacancy(1, run.id, VacancyStatus.FOUND, reason="stale_card"))
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert (
        "The browser lost the card; the next run tries again"
        in html.partition('<details class="not-opened">')[2]
    )


# -- #28 PR3: the employer dossier on the run page (AC19 to AC24) ----------------------------


def stored_dossier(n: int, run: str, dossier: Dossier) -> StoredDossier:
    return StoredDossier(
        id=f"d{n}",
        run_id=run,
        profile_id="id0",
        company_key="acme",
        dossier=dossier,
        created_at=NOW,
        expire_at=NOW + DOSSIER_RETENTION,
    )


def run_with(runs_repo: InMemoryRunRepository, profiles_repo: InMemoryProfileRepository) -> str:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    return run.id


def fact(text: str, url: str = "https://example.com/a") -> DossierFact:
    return DossierFact(text=text, url=url)


def test_ac19_a_built_dossier_is_a_disclosure_with_every_facet_and_source_links(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    dossiers_repo: InMemoryDossierRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    dossiers_repo.add(
        stored_dossier(
            1,
            run_id,
            Dossier(
                business=[fact("Makes widgets.", "https://example.com/biz")],
                rating=[fact("Rated 4.1 out of 5.")],
                pros=[fact("Good team.")],
                interview=[fact("Two rounds.")],
            ),
        )
    )
    vacancies_repo.add(
        vacancy(
            1, run_id, VacancyStatus.MATCHED, dossier_id="d1", dossier_status=DossierStatus.BUILT
        )
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert (
        '<details class="dossier-disclosure">' in html
        and '<details class="dossier-disclosure" open' not in html
    )
    for label in ("Business", "Rating", "Pros", "Cons", "Pay", "Interview"):
        assert f"<dt>{label}</dt>" in html
    assert 'href="https://example.com/biz"' in html and "Makes widgets." in html
    # A facet with nothing found says so, in one line, naming no site.
    assert html.count('<dd class="empty">Nothing found</dd>') == 2  # cons and pay
    assert "Employers researched" in html


def test_the_pay_facet_shows_the_estimate_even_when_salary_notes_are_empty(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    dossiers_repo: InMemoryDossierRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    estimate = SalaryEstimate(
        salary=VacancySalary(min=50000, max=70000, currency="EUR", period=SalaryPeriod.YEAR),
        basis=SalaryBasis.COMPANY_LEVEL,
        url="https://example.com/pay",
    )
    dossiers_repo.add(stored_dossier(1, run_id, Dossier(salary_estimate=estimate)))
    vacancies_repo.add(
        vacancy(
            1, run_id, VacancyStatus.MATCHED, dossier_id="d1", dossier_status=DossierStatus.BUILT
        )
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert "Estimated pay: 50,000 to 70,000 EUR per year (company-level estimate)" in html
    assert 'href="https://example.com/pay"' in html
    assert html.count('<dd class="empty">Nothing found</dd>') == 5  # every facet but Pay


def test_a_role_specific_estimate_is_not_called_company_level() -> None:
    estimate = SalaryEstimate(
        salary=VacancySalary(min=60000, currency="EUR", period=SalaryPeriod.YEAR),
        basis=SalaryBasis.ROLE_SPECIFIC,
        url="https://example.com/pay",
    )
    row = estimate_row(estimate)
    assert row is not None and row.text == "Estimated pay: from 60,000 EUR per year"


def test_an_estimate_with_no_amount_adds_no_pay_line() -> None:
    estimate = SalaryEstimate(
        salary=VacancySalary(currency="EUR"),
        basis=SalaryBasis.COMPANY_LEVEL,
        url="https://example.com/pay",
    )
    assert estimate_row(estimate) is None


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (DossierStatus.SKIPPED_LIMIT, "Not researched this run"),
        (DossierStatus.FAILED, "Employer research could not be completed"),
    ],
)
def test_ac20_a_skipped_or_failed_dossier_is_one_line_and_no_content(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    status: DossierStatus,
    text: str,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    vacancies_repo.add(vacancy(1, run_id, VacancyStatus.MATCHED, dossier_status=status))
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert text in html and "dossier-disclosure" not in html


def test_a_vacancy_never_reached_shows_no_dossier_line(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    vacancies_repo.add(vacancy(1, run_id, VacancyStatus.MATCHED))
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert "dossier-note" not in html and "dossier-disclosure" not in html


def test_a_dossier_that_expired_shows_one_line_not_an_error(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    vacancies_repo.add(
        vacancy(
            1,
            run_id,
            VacancyStatus.MATCHED,
            dossier_id="gone",
            dossier_status=DossierStatus.BUILT,
        )
    )
    response = client.get(f"/runs/{run_id}", headers=owner_headers)
    assert response.status_code == 200
    assert "Employer details expired" in response.text
    assert "dossier-disclosure" not in response.text


def test_ac19_a_refiltered_vacancy_has_its_own_wording_and_a_hard_skip_keeps_its_own(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    dossiers_repo: InMemoryDossierRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    dossiers_repo.add(stored_dossier(1, run_id, Dossier(business=[fact("Makes widgets.")])))
    vacancies_repo.add(
        vacancy(
            1,
            run_id,
            VacancyStatus.SKIPPED_BY_FILTER,
            reason="salary",
            dossier_id="d1",
            dossier_status=DossierStatus.BUILT,
        )
    )
    hard = vacancy(
        2,
        run_id,
        VacancyStatus.SKIPPED_BY_FILTER,
        reason="salary",
        fields=VacancyFields(
            title="Title 2",
            company="Company 2",
            salary=VacancySalary(min=30000, currency="EUR", period=SalaryPeriod.YEAR),
        ),
    )
    vacancies_repo.add(hard)
    html = client.get(f"/runs/{run_id}?tab=skipped", headers=owner_headers).text
    assert html.count("Estimated pay below your minimum (employer research)") == 1
    assert html.count("Salary below your minimum") == 1
    assert "Skipped" in html


def test_ac22_dossier_text_is_escaped_and_only_https_sources_are_links(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    dossiers_repo: InMemoryDossierRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    dossiers_repo.add(
        stored_dossier(
            1,
            run_id,
            Dossier(
                business=[fact("<script>alert(1)</script>", "javascript:alert(1)")],
                pros=[fact('"><img src=x>', "http://example.com/plain")],
                rating=[fact("ok", "https://example.com/ok")],
            ),
        )
    )
    vacancies_repo.add(
        vacancy(
            1, run_id, VacancyStatus.MATCHED, dossier_id="d1", dossier_status=DossierStatus.BUILT
        )
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert "<script>" not in html and "<img" not in html
    assert "&lt;script&gt;" in html
    assert "javascript:" not in html and "http://example.com" not in html
    assert 'href="https://example.com/ok"' in html


def test_ac24_the_dossier_page_makes_no_network_call() -> None:
    import socket

    from tests.conftest import NetworkBlockedError

    with socket.socket() as sock, pytest.raises(NetworkBlockedError):
        sock.connect(("example.com", 443))  # the autouse guard is on for every test in this file


def test_114_run_now_copies_the_setting_and_the_page_shows_the_line_only_when_off(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    line = "Already-seen vacancies were opened again (profile setting)"
    profiles_repo.create(make_profile(0))
    profiles_repo.set_remember_seen("id0", False)
    client.post("/profiles/id0/runs", headers=post_headers(owner_headers))
    (run,) = runs_repo.runs.values()
    assert run.remember_seen is False
    assert line in client.get(f"/runs/{run.id}", headers=owner_headers).text
    profiles_repo.set_remember_seen("id0", True)  # a later change does not change the run
    assert line in client.get(f"/runs/{run.id}", headers=owner_headers).text
    on, _ = runs_repo.create_search_run("id1", NOW, remember_seen=True)
    assert line not in client.get(f"/runs/{on.id}", headers=owner_headers).text


# -- #29 PR3: the tailored resume on the run page (AC33 to AC39) ------------------------------

CONTACTS = [
    ContactItem(ContactKind.EMAIL, "jane.private@example.com"),
    ContactItem(ContactKind.PHONE, "+34 600 000 000"),
    ContactItem(ContactKind.URL, "https://www.linkedin.com/in/jane-example"),
    ContactItem(ContactKind.URL, "github.com/jane-example"),
]


def full_resume(**change: object) -> TailoredResume:
    data: dict[str, object] = {
        "name": "Jane Example",
        "headline": "Senior Backend Engineer",
        "summary": "Builds billing services.",
        "skills": [SkillGroup(label="Tools", items=["Python", "Docker", "Kubernetes"])],
        "experience": [
            ExperienceEntry(
                employer="Acme Corp",
                role="Senior Engineer",
                period="2019 - 2023",
                location="Madrid",
                bullets=["Built a billing service", "Led 3 engineers"],
            )
        ],
        "education": [EducationEntry(institution="State University", qualification="BSc")],
        "other_sections": [OtherSection(title="Languages", items=["English", "Spanish"])],
        "added_skills": [
            AddedSkill(
                skill="Kubernetes", why_needed="Required.", what_to_learn="Pods and deployments."
            )
        ],
    }
    data.update(change)
    return TailoredResume.model_validate(data)


def stored_resume(
    n: int,
    run: str,
    *,
    truthful: bool = True,
    resume: TailoredResume | None = None,
    issues: list[ReviewIssue] | None = None,
    contacts: list[ContactItem] | None = None,
) -> StoredResume:
    return StoredResume(
        id=f"s{n}",
        run_id=run,
        profile_id="id0",
        vacancy_id=f"v{n}",
        truthful=truthful,
        resume=(resume or full_resume()) if truthful else None,
        contacts=CONTACTS if contacts is None else contacts,
        issues=issues or [],
        rounds=0,
        created_at=NOW,
        expire_at=NOW + RESUME_RETENTION,
    )


def with_resume(
    run_id: str,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    stored: StoredResume,
    status: ResumeStatus,
    **change: object,
) -> None:
    resumes_repo.add(stored)
    vacancies_repo.add(
        vacancy(
            1, run_id, VacancyStatus.MATCHED, resume_id=stored.id, resume_status=status, **change
        )
    )


def test_ac33_a_prepared_resume_is_a_closed_disclosure_with_sections_and_added_skills(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    issue = ReviewIssue(kind=IssueKind.QUALITY, note="The summary is wordy.")
    with_resume(
        run_id,
        vacancies_repo,
        resumes_repo,
        stored_resume(1, run_id, issues=[issue]),
        ResumeStatus.PREPARED,
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert '<details class="resume-disclosure">' in html
    assert '<details class="resume-disclosure" open' not in html
    assert "<summary>Tailored resume</summary>" in html
    for text in (
        "Builds billing services.",
        "Senior Engineer, Acme Corp",
        "2019 - 2023 · Madrid",
        "Led 3 engineers",
        "BSc · State University",
        "Languages",
        "English",
        "Reviewer notes",
        "The summary is wordy.",
    ):
        assert text in html
    # The added skill is marked with the word "Added", its note follows, and it is not repeated
    # as an ordinary skill item.
    assert '<mark class="added-skill"><strong>Added</strong>: Kubernetes</mark>' in html
    assert "To learn: Pods and deployments." in html
    assert "Python, Docker</p>" in html


def test_ac13_the_chip_outside_the_closed_disclosure_says_the_reviewer_left_notes(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    issue = ReviewIssue(kind=IssueKind.QUALITY, note="Wordy.")
    with_resume(
        run_id,
        vacancies_repo,
        resumes_repo,
        stored_resume(1, run_id, issues=[issue]),
        ResumeStatus.PREPARED,
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert "Reviewer notes" in html.partition("resume-disclosure")[0]  # the chip, outside it
    assert "resume-notes-box" in html
    clean_run = run_with(runs_repo, profiles_repo)
    clean = stored_resume(2, clean_run)
    resumes_repo.add(clean)
    vacancies_repo.add(
        vacancy(
            2,
            clean_run,
            VacancyStatus.MATCHED,
            resume_id=clean.id,
            resume_status=ResumeStatus.PREPARED,
        )
    )
    html = client.get(f"/runs/{clean_run}", headers=owner_headers).text
    assert "Reviewer notes" not in html and "Resume ready" in html
    assert "resume-disclosure" in html


def test_ac45_the_header_shows_the_name_and_exactly_the_stored_contacts_as_text(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    with_resume(
        run_id, vacancies_repo, resumes_repo, stored_resume(1, run_id), ResumeStatus.PREPARED
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    header = html.split('<header class="resume-header">')[1].split("</header>")[0]
    assert "Jane Example" in header
    assert re.findall(r"<li>([^<]*)</li>", header) == [c.text for c in CONTACTS]
    assert "<a " not in header and "mailto:" not in html and "tel:" not in html
    # No contacts and no name: the header is empty, not wrong.
    run2 = run_with(runs_repo, profiles_repo)
    bare = stored_resume(2, run2, contacts=[], resume=full_resume(name=None))
    resumes_repo.add(bare)
    vacancies_repo.add(
        vacancy(2, run2, VacancyStatus.MATCHED, resume_id="s2", resume_status=ResumeStatus.PREPARED)
    )
    html2 = client.get(f"/runs/{run2}", headers=owner_headers).text
    assert "resume-contacts" not in html2 and "resume-name" not in html2


def test_ac35_not_truthful_shows_the_stored_codes_and_no_disclosure(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    issues = [
        ReviewIssue(kind=IssueKind.INVENTED_EXPERIENCE, where="experience[2].period"),
        ReviewIssue(kind=IssueKind.INVENTED_EXPERIENCE, where="summary"),
    ]
    with_resume(
        run_id,
        vacancies_repo,
        resumes_repo,
        stored_resume(1, run_id, truthful=False, issues=issues),
        ResumeStatus.NOT_TRUTHFUL,
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert "Not made truthful" in html
    assert (
        "Issue codes: invented_experience: experience[2].period; invented_experience: summary"
    ) in html
    assert "resume-disclosure" not in html


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (ResumeStatus.FAILED, "Could not be completed"),
        (ResumeStatus.SKIPPED_LIMIT, "Not prepared this run"),
        (None, "Not prepared this run"),  # a finished run that never reached it
    ],
)
def test_ac35_failed_skipped_and_unreached_are_one_line_and_no_disclosure(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    status: ResumeStatus | None,
    text: str,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    vacancies_repo.add(vacancy(1, run_id, VacancyStatus.MATCHED, resume_status=status))
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert text in html and "resume-disclosure" not in html


def test_ac35_an_active_run_shows_no_line_for_a_vacancy_not_yet_reached(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)  # queued: still active
    vacancies_repo.add(vacancy(1, run.id, VacancyStatus.MATCHED))
    html = client.get(f"/runs/{run.id}", headers=owner_headers).text
    assert "Not prepared this run" not in html and "chip-muted" not in html.partition("<h3>")[2]


def test_ac35_an_expired_resume_shows_one_line_not_an_error(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    vacancies_repo.add(
        vacancy(
            1, run_id, VacancyStatus.MATCHED, resume_id="gone", resume_status=ResumeStatus.PREPARED
        )
    )
    response = client.get(f"/runs/{run_id}", headers=owner_headers)
    assert response.status_code == 200
    assert "Expired" in response.text
    assert "resume-disclosure" not in response.text


def test_only_matched_vacancies_show_a_resume_line(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    vacancies_repo.add(vacancy(1, run_id, VacancyStatus.SKIPPED_BY_FILTER, reason="salary"))
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert "Resume not prepared" not in html


def test_ac37_resume_text_and_issue_notes_are_shown_as_text(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    evil = "<script>alert(1)</script>"
    resume = full_resume(
        name=evil,
        summary=f"<img src=x onerror=alert(1)> {evil}",
        experience=[ExperienceEntry(employer=evil, role=evil, period=evil, bullets=[evil])],
        added_skills=[AddedSkill(skill=evil, why_needed=evil, what_to_learn=evil)],
    )
    stored = stored_resume(
        1,
        run_id,
        resume=resume,
        issues=[ReviewIssue(kind=IssueKind.QUALITY, note=evil)],
        contacts=[ContactItem(ContactKind.URL, 'https://x.example/"><script>alert(2)</script>')],
    )
    with_resume(run_id, vacancies_repo, resumes_repo, stored, ResumeStatus.PREPARED)
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    assert "<script>" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html and "&lt;img src=x" in html


def test_ac38_the_disclosure_has_no_control_and_the_one_pdf_link_sits_outside_it(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    dossiers_repo: InMemoryDossierRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    dossiers_repo.add(stored_dossier(1, run_id, Dossier(business=[fact("Makes widgets.")])))
    resumes_repo.add(stored_resume(1, run_id))
    vacancies_repo.add(
        vacancy(
            1,
            run_id,
            VacancyStatus.MATCHED,
            resume_id="s1",
            resume_status=ResumeStatus.PREPARED,
            dossier_id="d1",
            dossier_status=DossierStatus.BUILT,
        )
    )
    html = client.get(f"/runs/{run_id}", headers=owner_headers).text
    section = html.split('<details class="resume-disclosure">')[1].split("</details>")[0]
    assert "<button" not in section and "<form" not in section and "<a " not in section
    assert "contenteditable" not in html and 'aria-label="Copy' not in html
    assert html.count("resume.pdf") == 1  # #30: one Download PDF link, outside the disclosure
    assert '<details class="dossier-disclosure">' in html  # #28 is unchanged
    assert "Makes widgets." in html


def test_ac39_the_run_page_still_needs_a_session_and_only_its_two_fragments_were_added(
    client: TestClient,
) -> None:
    from jobfinder.web.runs import router

    assert client.get("/runs/anything").status_code in (401, 403)
    assert sorted(getattr(r, "path", "") for r in router.routes) == [
        "/profiles/{profile_id}/runs",
        "/runs",
        "/runs/{run_id}",
        "/runs/{run_id}/resume",
        "/runs/{run_id}/status",
        "/runs/{run_id}/vacancies",
    ]  # the PDF route is its own router (#30); #95 added the page's two fragments
