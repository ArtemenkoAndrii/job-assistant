"""UI checks (spec #26: AC52-AC55): the app runs on 127.0.0.1 in dev mode with fakes, and Chromium
(installed at image build, F8) opens it. A missing browser or a Playwright version that differs
from the image is a failure with a message, never a skip."""

import importlib.metadata
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
import uvicorn

from jobfinder.config import Settings
from jobfinder.domain.profiles import Profile, RequirementsFields, ResumeFields
from jobfinder.storage.dossiers_repo import InMemoryDossierRepository
from jobfinder.storage.file_store import InMemoryFileStore
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from jobfinder.storage.resumes_repo import InMemoryResumeRepository
from jobfinder.storage.runs_repo import InMemoryRunRepository
from jobfinder.storage.vacancies_repo import InMemoryVacancyRepository
from jobfinder.web.app import create_app
from tests.unit.web_helpers import gateway_for, scripted

VIEWPORTS = {"360": (360, 740), "768": (768, 1024), "1280": (1280, 800)}


@dataclass
class Live:
    base: str
    profiles: InMemoryProfileRepository
    files: InMemoryFileStore
    runs: InMemoryRunRepository
    vacancies: InMemoryVacancyRepository
    dossiers: InMemoryDossierRepository
    resumes: InMemoryResumeRepository


def add_profile(live: Live, n: int, *, active: bool = False, remember_seen: bool = True) -> str:
    profile = Profile(
        id=f"p{n}",
        name=f"Backend roles {n}",
        active=active,
        remember_seen=remember_seen,
        created_at=datetime(2026, 12, 1 + n, tzinfo=UTC),
        resume_path=f"profiles/p{n}/resume.txt",
        requirements_path=f"profiles/p{n}/requirements.md",
        resume=ResumeFields(),
        requirements=RequirementsFields(positions=["Backend Engineer"]),
    )
    live.profiles.create(profile)
    return profile.id


@pytest.fixture(scope="session")
def live() -> Iterator[Live]:
    profiles, files = InMemoryProfileRepository(), InMemoryFileStore()
    runs, vacancies = InMemoryRunRepository(), InMemoryVacancyRepository()
    dossiers = InMemoryDossierRepository()
    resumes = InMemoryResumeRepository()
    app = create_app(
        Settings(environment="dev"),
        profiles=profiles,
        files=files,
        gateway=gateway_for(scripted()),
        runs_repo=runs,
        vacancies_repo=vacancies,
        dossiers_repo=dossiers,
        resumes_repo=resumes,
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "the UI test server did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    yield Live(f"http://127.0.0.1:{port}", profiles, files, runs, vacancies, dossiers, resumes)
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(autouse=True)
def clean(live: Live) -> None:
    for profile in live.profiles.list():
        live.profiles.delete(profile.id)
    live.files.files.clear()
    live.runs.runs.clear()
    live.vacancies.vacancies.clear()


# Module scope on purpose: sync Playwright keeps an event loop running in this thread until it is
# closed, which would break the async unit tests that run after this folder.
@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    expected = os.environ.get("PLAYWRIGHT_VERSION")
    installed = importlib.metadata.version("playwright")
    if expected is not None and expected != installed:
        pytest.fail(
            f"Playwright {installed} is locked but the dev container was built with {expected}: "
            "rebuild the dev container (Chromium builds differ between Playwright releases)."
        )
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch()
        except Error as exc:
            pytest.fail(
                "Chromium is not installed: rebuild the dev container, or run "
                f"`uv run playwright install --with-deps chromium`. ({str(exc).splitlines()[0]})"
            )
        yield chromium
        chromium.close()
