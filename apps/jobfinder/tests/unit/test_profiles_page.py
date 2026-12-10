"""The profile cards and the Settings page after the UX polish (spec #95: AC23-AC26)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from jobfinder.domain.profiles import (
    Period,
    RequirementsFields,
    Salary,
    WorkMode,
)
from jobfinder.domain.runs import RunKind, RunStatus
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.web.profiles import criteria
from tests.unit.test_web_profiles import make_profile

NOW = datetime(2026, 12, 9, 14, 14, tzinfo=UTC)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


def card(html: str, name: str) -> str:
    cards = re.findall(r'<li class="card">(.*?)</li>', html, re.S)
    return next(c for c in cards if f"<h2>{name}</h2>" in c)


def test_criteria_lists_what_the_profile_states_and_leaves_out_the_rest() -> None:
    assert criteria(RequirementsFields()) == []
    full = RequirementsFields(
        positions=["Backend Engineer", "Platform Engineer", "SRE", "Tech Lead"],
        work_mode=[WorkMode.REMOTE, WorkMode.ON_SITE],
        locations=["Madrid"],
        salary=Salary(min=70000, currency="EUR", period=Period.YEAR),
    )
    assert criteria(full) == [
        "Backend Engineer, Platform Engineer, SRE +1 more",
        "Remote, On-site",
        "Madrid",
        "from 70,000 EUR per year",
    ]


def test_ac23_a_card_shows_the_criteria_and_the_last_run_with_a_link(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    profiles_repo.create(make_profile(1))
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.save_progress(run.id, {"matched": 3, "opened": 9}, {})
    runs_repo.finish(run.id, RunStatus.COMPLETED, NOW)
    html = client.get("/profiles", headers=owner_headers).text
    first = card(html, "Profile 0")
    assert re.search(r'<p class="criteria">Backend Engineer · Created \d+ \w+ \d{4}</p>', first)
    assert "Last run" in first and "3 matched" in first
    assert f'href="/runs/{run.id}">9 Dec, 15:14 Madrid' in first  # the date is the link (#132, P2)
    assert "chip-ok" in first.partition("Last run")[2]
    assert "No runs yet" in card(html, "Profile 1") and "Last run" not in card(html, "Profile 1")


def test_ac23_the_last_run_is_the_newest_one(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    runs_repo: InMemoryRunRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    older, _ = runs_repo.create_search_run("id0", NOW.replace(day=1), remember_seen=True)
    runs_repo.finish(older.id, RunStatus.COMPLETED, NOW)
    newer, _ = runs_repo.create_search_run("id0", NOW.replace(day=8), remember_seen=True)
    runs_repo.finish(newer.id, RunStatus.FAILED, NOW)
    first = card(client.get("/profiles", headers=owner_headers).text, "Profile 0")
    assert f'href="/runs/{newer.id}"' in first and f'href="/runs/{older.id}"' not in first


def test_ac24_run_now_activate_and_delete_share_one_row_and_delete_is_outlined(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
) -> None:
    profiles_repo.create(make_profile(0, active=True))
    first = card(client.get("/profiles", headers=owner_headers).text, "Profile 0")
    actions = re.search(r'<div class="card-actions">(.*?)\n    </div>', first, re.S)
    assert actions
    row = actions.group(1)
    assert "Run now" in row and "Deactivate" in row and "Delete" in row
    assert "danger-outline" in row and 'class="button button-link danger"' not in first
    assert "remember-seen" not in row and "remember-seen" in first.partition(row)[2]


def test_ac25_the_email_field_and_save_share_a_row(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    html = client.get("/settings", headers=owner_headers).text
    row = re.search(r'<div class="form-row">(.*?)\n  </div>', html, re.S)
    assert row and 'id="email"' in row.group(1) and ">Save</button>" in row.group(1)


def test_ac26_check_results_are_tinted_by_outcome_and_keep_their_text(
    client: TestClient, owner_headers: dict[str, str], runs_repo: InMemoryRunRepository
) -> None:
    ok, _ = runs_repo.create_if_none_active(RunKind.A1_CHECK, NOW)
    runs_repo.finish(ok.id, RunStatus.COMPLETED, NOW, snapshot_chars=10)
    bad, _ = runs_repo.create_if_none_active(RunKind.EMAIL_TEST, NOW)
    runs_repo.finish(bad.id, RunStatus.FAILED, NOW)
    html = client.get("/checks", headers=owner_headers).text
    assert (
        "check-result check-ok" in html
        and '<strong class="result-label">Passed</strong>' in html
        and "· 9 Dec, 15:14 Madrid" in html
    )
    assert (
        "check-result check-bad" in html and '<strong class="result-label">Failed</strong>' in html
    )
    assert "✓" in html and "✕" in html  # the symbol is a second cue besides the tint


def test_profile_names_and_criteria_are_escaped(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    profile = make_profile(0).model_copy(
        update={
            "name": "<script>alert(1)</script>",
            "requirements": RequirementsFields(positions=["<img src=x onerror=alert(1)>"]),
        }
    )
    profiles_repo.create(profile)
    html = client.get("/profiles", headers=owner_headers).text
    assert "<script>alert" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html and "&lt;img src=x" in html
