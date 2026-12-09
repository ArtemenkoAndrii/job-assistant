"""Deleting a profile deletes its runs and vacancies (spec #27: AC49, R17)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from jobfinder.domain.dossiers import DOSSIER_RETENTION, Dossier, StoredDossier
from jobfinder.domain.keys import title_key
from jobfinder.domain.resumes import RESUME_RETENTION, StoredResume
from jobfinder.domain.runs import RETENTION_SEARCH, RunStatus
from jobfinder.domain.vacancies import Vacancy, VacancyStatus
from jobfinder.storage.dossiers_repo import InMemoryDossierRepository
from jobfinder.storage.file_store import InMemoryFileStore
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.resumes_repo import InMemoryResumeRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from tests.unit.test_web_profiles import make_profile
from tests.unit.web_helpers import post_headers

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


def vacancy(n: int, profile: str, run: str) -> Vacancy:
    return Vacancy(
        id=f"v{n}",
        profile_id=profile,
        run_id=run,
        title=f"T{n}",
        company="Acme",
        title_key=title_key("Acme", f"T{n}"),
        status=VacancyStatus.MATCHED,
        created_at=NOW,
        expire_at=NOW + RETENTION_SEARCH,
    )


def dossier(n: int, profile: str, run: str) -> StoredDossier:
    return StoredDossier(
        id=f"d{n}",
        run_id=run,
        profile_id=profile,
        company_key="acme",
        dossier=Dossier(),
        created_at=NOW,
        expire_at=NOW + DOSSIER_RETENTION,
    )


def test_ac18_the_delete_removes_the_profiles_dossiers_with_its_runs_and_vacancies(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
    dossiers_repo: InMemoryDossierRepository,
) -> None:
    for n in range(2):
        profiles_repo.create(make_profile(n))
        file_store.put(f"profiles/id{n}/resume.txt", b"r")
        file_store.put(f"profiles/id{n}/requirements.md", b"q")
    mine, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    other, _ = runs_repo.create_search_run("id1", NOW, remember_seen=True)
    vacancies_repo.add(vacancy(1, "id0", mine.id))
    vacancies_repo.add(vacancy(2, "id1", other.id))
    dossiers_repo.add(dossier(1, "id0", mine.id))
    dossiers_repo.add(dossier(2, "id1", other.id))

    response = client.post("/profiles/id0/delete", headers=post_headers(owner_headers))
    assert response.status_code == 303
    assert set(dossiers_repo.dossiers) == {"d2"}


def test_ac18_a_second_delete_after_a_failure_still_removes_the_dossiers(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    runs_repo: InMemoryRunRepository,
    dossiers_repo: InMemoryDossierRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    file_store.put("profiles/id0/resume.txt", b"r")
    file_store.put("profiles/id0/requirements.md", b"q")
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    dossiers_repo.add(dossier(1, "id0", run.id))
    real = dossiers_repo.delete_for_profile
    failing = {"on": True}

    def flaky(profile_id: str) -> int:
        if failing["on"]:
            raise OSError("firestore down")
        return real(profile_id)

    dossiers_repo.delete_for_profile = flaky  # type: ignore[method-assign]
    headers = post_headers(owner_headers)
    assert client.post("/profiles/id0/delete", headers=headers).status_code == 500
    assert profiles_repo.list() != []  # the profile stays until everything is gone
    failing["on"] = False
    assert client.post("/profiles/id0/delete", headers=headers).status_code == 303
    assert dossiers_repo.dossiers == {} and profiles_repo.list() == []


def test_ac49_the_delete_removes_runs_and_vacancies_of_that_profile_only(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    for n in range(2):
        profiles_repo.create(make_profile(n))
        file_store.put(f"profiles/id{n}/resume.txt", b"r")
        file_store.put(f"profiles/id{n}/requirements.md", b"q")
    done, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    runs_repo.finish(done.id, RunStatus.COMPLETED, NOW)
    active, _ = runs_repo.create_search_run("id0", NOW + timedelta(days=7), remember_seen=True)
    runs_repo.mark_running(active.id, NOW)
    other, _ = runs_repo.create_search_run("id1", NOW, remember_seen=True)
    vacancies_repo.add(vacancy(1, "id0", done.id))
    vacancies_repo.add(vacancy(2, "id0", active.id))
    vacancies_repo.add(vacancy(3, "id1", other.id))

    response = client.post("/profiles/id0/delete", headers=post_headers(owner_headers))
    assert response.status_code == 303
    assert set(runs_repo.runs) == {other.id}  # the running run is gone: it stops at its next step
    assert set(vacancies_repo.vacancies) == {"v3"}
    assert [p.id for p in profiles_repo.list()] == ["id1"]


def test_ac49_a_second_delete_after_a_failure_completes(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    runs_repo: InMemoryRunRepository,
    vacancies_repo: InMemoryVacancyRepository,
) -> None:
    profiles_repo.create(make_profile(0))
    file_store.put("profiles/id0/resume.txt", b"r")
    file_store.put("profiles/id0/requirements.md", b"q")
    run, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    vacancies_repo.add(vacancy(1, "id0", run.id))
    real = file_store.delete
    failing = {"on": True}

    def flaky(path: str) -> None:
        if failing["on"]:
            raise OSError("storage down")
        real(path)

    file_store.delete = flaky  # type: ignore[method-assign]
    headers = post_headers(owner_headers)
    assert client.post("/profiles/id0/delete", headers=headers).status_code == 500
    assert runs_repo.runs == {} and vacancies_repo.vacancies == {}  # already gone, not an error
    failing["on"] = False
    assert client.post("/profiles/id0/delete", headers=headers).status_code == 303
    assert profiles_repo.list() == [] and file_store.files == {}


def test_a_worker_whose_run_was_deleted_records_nothing() -> None:
    from tests.unit.test_run_notifications import Harness

    h = Harness()
    original = h.fake.call_tool

    def call_tool(name: str, arguments: dict[str, object]):  # type: ignore[no-untyped-def]
        if name == "browser_click":
            h.runs.delete_for_profile("p1")
            h.profiles.delete("p1")
        return original(name, arguments)

    h.fake.call_tool = call_tool  # type: ignore[method-assign]
    h.go()
    assert h.runs.runs == {} and h.channel.sent == []


def stored_resume(n: int, profile: str, run: str) -> StoredResume:
    return StoredResume(
        id=f"s{n}",
        run_id=run,
        profile_id=profile,
        vacancy_id=f"v{n}",
        truthful=False,
        resume=None,
        contacts=[],
        issues=[],
        rounds=0,
        created_at=NOW,
        expire_at=NOW + RESUME_RETENTION,
    )


def test_ac29_the_delete_removes_the_profiles_resumes_only_and_a_repeat_is_not_an_error(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    runs_repo: InMemoryRunRepository,
    resumes_repo: InMemoryResumeRepository,
) -> None:
    for n in range(2):
        profiles_repo.create(make_profile(n))
        file_store.put(f"profiles/id{n}/resume.txt", b"r")
        file_store.put(f"profiles/id{n}/requirements.md", b"q")
    mine, _ = runs_repo.create_search_run("id0", NOW, remember_seen=True)
    other, _ = runs_repo.create_search_run("id1", NOW, remember_seen=True)
    resumes_repo.add(stored_resume(1, "id0", mine.id))
    resumes_repo.add(stored_resume(2, "id1", other.id))
    response = client.post("/profiles/id0/delete", headers=post_headers(owner_headers))
    assert response.status_code == 303
    assert set(resumes_repo.resumes) == {"s2"}
    assert resumes_repo.delete_for_profile("id0") == 0  # a repeat completes
