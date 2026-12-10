"""The run page after the UX polish (spec #95: AC5-AC18, AC31): headline, tabs, matched card,
polled status fragment and the one-off vacancy refresh."""

import logging
import re
from collections.abc import Callable
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from jobfinder.domain.runs import RunStatus
from jobfinder.domain.vacancies import ResumeStatus, VacancyStatus
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.resumes_repo import InMemoryResumeRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from jobfinder.web.run_view import duration_text, select_tab
from tests.unit.test_web_profiles import make_profile
from tests.unit.test_web_runs import (
    CONTACTS,
    NOW,
    run_with,
    stored_resume,
    vacancy,
    with_resume,
)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


def text_of(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def get(client: TestClient, headers: dict[str, str], path: str) -> str:
    return client.get(path, headers=headers).text


def test_ac5_the_headline_leads_with_matched_and_the_strip_keeps_resume_counts(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    runs_repo.save_progress(
        run_id,
        {"opened": 9, "matched": 3, "resumes_prepared": 2, "resumes_not_truthful": 1},
        {"judge-fit": 0.21},
    )
    html = get(client, owner_headers, f"/runs/{run_id}")
    assert '<p class="headline">3 matched of 9 opened · 2 resumes ready</p>' in html
    for label, value in (("Resumes prepared", 2), ("Resumes not made truthful", 1)):
        assert f"<dt>{label}</dt><dd>{value}</dd>" in html
    assert "<dt>Cost</dt><dd>$0.2100</dd>" in html and "<dt>Matched</dt>" not in html
    runs_repo.save_progress(run_id, {"resumes_prepared": 1}, {})
    assert "1 resume ready" in get(client, owner_headers, f"/runs/{run_id}")


def test_ac6_the_counts_sit_in_a_closed_all_counts_disclosure(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    html = get(client, owner_headers, f"/runs/{run_with(runs_repo, profiles_repo)}")
    disclosure = re.search(r'<details class="counts-disclosure">(.*?)</details>', html, re.S)
    assert disclosure and "<summary>All counts</summary>" in disclosure.group(1)
    assert 'id="run-counts"' in disclosure.group(1)


def test_ac7_the_seen_notice_is_one_small_line_under_the_status(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=False)
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    html = get(client, owner_headers, f"/runs/{run.id}")
    assert 'class="info-line"' in html and 'class="notice"' not in html
    assert "Already-seen vacancies were opened again" in html
    on = run_with(runs_repo, profiles_repo)
    assert "Already-seen" not in get(client, owner_headers, f"/runs/{on}")


def test_ac8_a_finished_run_says_took_a_running_one_running_for_and_a_queued_none(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    queued = get(client, owner_headers, f"/runs/{run.id}")
    assert "took" not in queued and "running for" not in queued
    runs_repo.mark_running(run.id, NOW)
    assert duration_text(runs_repo.runs[run.id], NOW + timedelta(minutes=3)) == "running for 3 min"
    assert duration_text(runs_repo.runs[run.id], NOW + timedelta(seconds=20)) == (
        "running for under 1 min"
    )
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW + timedelta(minutes=7))
    finished = runs_repo.runs[run.id]
    assert duration_text(finished, NOW + timedelta(hours=9)) == "took 7 min"
    html = get(client, owner_headers, f"/runs/{run.id}")
    assert "took 7 min" in html
    assert '<a class="back" href="/runs">Runs</a>' in html
    long_run, _ = runs_repo.create_search_run("id0", NOW + timedelta(days=1), remember_seen=True)
    runs_repo.mark_running(long_run.id, NOW)
    runs_repo.finish(long_run.id, RunStatus.COMPLETED, NOW + timedelta(minutes=65))
    assert duration_text(runs_repo.runs[long_run.id], NOW) == "took 1 h 5 min"


def make_vacancies(run_id: str, vacancies_repo: InMemoryVacancyRepository) -> None:
    vacancies_repo.add(vacancy(1, run_id, VacancyStatus.MATCHED, job_id="4000000001"))
    vacancies_repo.add(vacancy(2, run_id, VacancyStatus.SKIPPED_BY_FILTER, reason="stack"))
    vacancies_repo.add(vacancy(3, run_id, VacancyStatus.FAILED, reason="page_unreadable"))
    vacancies_repo.add(vacancy(4, run_id, VacancyStatus.FOUND, reason="stale_card"))


def test_ac9_tabs_are_links_with_counts_and_the_default_is_matched(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    make_vacancies(run_id, vacancies_repo)
    html = get(client, owner_headers, f"/runs/{run_id}")
    tabs = re.findall(
        r'<a class="tab" href="([^"]+)"( aria-current="page")?>(\w+) <span[^>]*>(\d+)', html
    )
    assert [(t[0], bool(t[1]), t[2], t[3]) for t in tabs] == [
        (f"/runs/{run_id}?tab=matched", True, "Matched", "1"),
        (f"/runs/{run_id}?tab=skipped", False, "Skipped", "1"),
        (f"/runs/{run_id}?tab=failed", False, "Failed", "1"),
    ]
    assert "Title 1" in html and "Title 2" not in html and "Title 3" not in html
    skipped = get(client, owner_headers, f"/runs/{run_id}?tab=skipped")
    assert re.search(r'href="[^"]*tab=skipped" aria-current="page"', skipped)
    assert "Title 2" in skipped and "Title 1" not in skipped
    assert get(client, owner_headers, f"/runs/{run_id}?tab=nonsense") == html
    assert select_tab("failed") == "failed" and select_tab(None) == "matched"


def test_ac10_skipped_and_failed_vacancies_are_compact_rows_with_the_reason(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    make_vacancies(run_id, vacancies_repo)
    for tab, reason in (
        ("skipped", "Technology does not fit"),
        ("failed", "The page could not be read"),
    ):
        html = get(client, owner_headers, f"/runs/{run_id}?tab={tab}")
        rows = html.partition('<ul class="rows">')[2].partition("</ul>")[0]
        assert reason in rows and 'class="chip' in rows
        assert "<details" not in rows and "<button" not in rows and "<a " not in rows


def test_ac11_not_opened_is_a_collapsed_block_on_every_tab_and_not_a_tab(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    make_vacancies(run_id, vacancies_repo)
    for tab in ("matched", "skipped", "failed"):
        html = get(client, owner_headers, f"/runs/{run_id}?tab={tab}")
        block = re.search(r'<details class="not-opened">(.*?)</details>', html, re.S)
        assert block and "Not opened" in block.group(1) and "Title 4" in block.group(1)
        assert "The browser lost the card" in block.group(1)
        assert " open" not in html.partition('<details class="not-opened"')[2][:5]
        assert html.count('href="/runs/') == 3  # the three tabs, none for Not opened
        assert len(re.findall(r'href="[^"]*\?tab=', html)) == 3


def test_ac12_ac14_the_card_has_its_actions_before_two_closed_disclosures(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    from jobfinder.domain.dossiers import Dossier
    from jobfinder.domain.vacancies import DossierStatus
    from tests.unit.test_web_runs import (
        InMemoryDossierRepository,
        fact,
        stored_dossier,
    )

    run_id = run_with(runs_repo, profiles_repo)
    with_resume(
        run_id,
        vacancies_repo,
        resumes_repo,
        stored_resume(1, run_id),
        ResumeStatus.PREPARED,
        job_id="4000000001",
        dossier_id="d1",
        dossier_status=DossierStatus.BUILT,
    )
    dossiers = client.app.state.dossiers  # type: ignore[attr-defined]
    assert isinstance(dossiers, InMemoryDossierRepository)
    dossiers.add(stored_dossier(1, run_id, Dossier(business=[fact("Makes widgets.")])))
    html = get(client, owner_headers, f"/runs/{run_id}")
    card = html.partition('<li class="card">')[2]
    pdf, linkedin = card.index("Download PDF"), card.index("Open on LinkedIn")
    resume, dossier = (
        card.index('<details class="resume-disclosure"'),
        card.index('<details class="dossier-disclosure"'),
    )
    assert pdf < linkedin < resume < dossier
    actions = re.search(r'<div class="card-actions">(.*?)</div>', card, re.S)
    assert actions and "<details" not in actions.group(1)
    assert '<details class="resume-disclosure" open' not in html and " open>" not in card
    assert "Resume ready" in card.partition("card-actions")[0]


@pytest.mark.parametrize(
    ("status", "kind", "text", "has_pdf"),
    [
        (ResumeStatus.PREPARED, "ok", "Resume ready", True),
        (ResumeStatus.FAILED, "muted", "Could not be completed", False),
        (ResumeStatus.SKIPPED_LIMIT, "muted", "Not prepared this run", False),
    ],
)
def test_ac13_the_resume_chip_matches_the_state_and_the_pdf_follows_it(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    status: ResumeStatus,
    kind: str,
    text: str,
    has_pdf: bool,
) -> None:
    run_id = run_with(runs_repo, profiles_repo)
    if status == ResumeStatus.PREPARED:
        with_resume(run_id, vacancies_repo, resumes_repo, stored_resume(1, run_id), status)
    else:
        vacancies_repo.add(vacancy(1, run_id, VacancyStatus.MATCHED, resume_status=status))
    html = get(client, owner_headers, f"/runs/{run_id}")
    assert f'class="chip chip-{kind}"' in html and text in html
    assert ("Download PDF" in html) is has_pdf


def test_ac15_the_resume_reads_like_the_pdf_with_the_notes_box_last(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    from jobfinder.domain.resumes import IssueKind, ReviewIssue

    run_id = run_with(runs_repo, profiles_repo)
    with_resume(
        run_id,
        vacancies_repo,
        resumes_repo,
        stored_resume(1, run_id, issues=[ReviewIssue(kind=IssueKind.QUALITY, note="Wordy.")]),
        ResumeStatus.PREPARED,
    )
    html = get(client, owner_headers, f"/runs/{run_id}")
    resume = html.partition('<div class="resume">')[2].partition("</details>")[0]
    order = [
        resume.index(f"<h4>{h}</h4>") for h in ("Summary", "Skills", "Experience", "Education")
    ]
    assert order == sorted(order)
    assert resume.index('class="resume-header"') < order[0]
    assert resume.rindex("resume-notes-box") > order[-1] and "Wordy." in resume
    assert "<mark" in resume and "Added" in resume  # the owner's highlight stays
    assert not re.search(r'<a [^>]*href="(mailto:|tel:)', resume)
    assert all(c.text in resume for c in CONTACTS)


def test_ac16_only_the_status_part_polls_and_the_counts_update_out_of_band(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.mark_running(run.id, NOW)
    make_vacancies(run.id, vacancies_repo)
    page = get(client, owner_headers, f"/runs/{run.id}")
    polls = re.findall(r'hx-trigger="every 3s"', page)
    assert len(polls) == 1
    status_part = page.partition('<section id="run-status"')[2].partition("</section>")[0]
    assert f'hx-get="/runs/{run.id}/status"' in page.partition("</section>")[0] + status_part
    vacancies_part = page.partition('<section id="run-vacancies"')[2]
    assert "every 3s" not in vacancies_part
    assert 'hx-trigger="run-finished from:body"' in vacancies_part
    fragment = client.get(f"/runs/{run.id}/status", headers={**owner_headers, "hx-request": "true"})
    assert 'hx-swap-oob="true"' in fragment.text and 'id="run-counts"' in fragment.text
    assert "run-finished" not in fragment.headers.get("hx-trigger", "")  # still running
    assert "<details" not in fragment.text  # nothing the owner may have opened is replaced


def test_ac17_a_finished_run_stops_polling_and_triggers_one_vacancy_refresh(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.mark_running(run.id, NOW)
    make_vacancies(run.id, vacancies_repo)
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)  # it ended before the next poll
    poll = client.get(f"/runs/{run.id}/status", headers={**owner_headers, "hx-request": "true"})
    assert poll.headers["hx-trigger"] == "run-finished"
    assert "every 3s" not in poll.text and "Completed" in poll.text
    refreshed = client.get(f"/runs/{run.id}/vacancies?tab=skipped", headers=owner_headers)
    assert 'id="run-vacancies"' in refreshed.text and "<html" not in refreshed.text
    assert "Title 2" in refreshed.text and "Title 1" not in refreshed.text
    assert (
        f"/runs/{run.id}/vacancies?tab=skipped" in refreshed.text
    )  # the next refresh keeps the tab


def test_ac18_a_run_whose_worker_did_not_start_does_not_poll(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.set_start_error(run.id)
    html = get(client, owner_headers, f"/runs/{run.id}")
    assert "every 3s" not in html
    assert "The worker could not be started." in html and "Run now" in html


def test_ac31_urls_hold_only_the_run_id_and_the_tab_and_the_log_no_resume_text(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    run_id = run_with(runs_repo, profiles_repo)
    with_resume(
        run_id, vacancies_repo, resumes_repo, stored_resume(1, run_id), ResumeStatus.PREPARED
    )
    html = get(client, owner_headers, f"/runs/{run_id}")
    get(client, owner_headers, f"/runs/{run_id}/status")
    get(client, owner_headers, f"/runs/{run_id}/vacancies?tab=matched")
    urls = re.findall(r'(?:hx-get|href)="(/runs/[^"]*)"', html)
    allowed = re.compile(
        rf"^/runs(/{run_id}(/status|/vacancies(/v\d+/resume\.pdf)?)?(\?tab=(matched|skipped|failed))?)?$"
    )
    assert urls and all(allowed.match(u) for u in urls), urls
    leaked = [c.text for c in CONTACTS if c.text in caplog.text]
    assert leaked == [] and "Reduced" not in caplog.text


def test_a_status_poll_reads_no_vacancy_dossier_or_resume(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    resumes_repo: InMemoryResumeRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from jobfinder.storage.dossiers_repo import InMemoryDossierRepository

    profiles_repo.create(make_profile(0))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.mark_running(run.id, NOW)
    make_vacancies(run.id, vacancies_repo)
    dossiers = client.app.state.dossiers  # type: ignore[attr-defined]
    assert isinstance(dossiers, InMemoryDossierRepository)

    def boom(*_: object, **__: object) -> None:
        raise AssertionError("a status poll must not read vacancies, dossiers or resumes")

    for repo in (vacancies_repo, dossiers, resumes_repo):
        monkeypatch.setattr(repo, "by_run", boom)
    response = client.get(f"/runs/{run.id}/status", headers={**owner_headers, "hx-request": "true"})
    assert response.status_code == 200 and 'id="run-status"' in response.text
    assert "matched of" in text_of(response.text)
    assert client.get("/runs/nope/status", headers=owner_headers).status_code == 404
