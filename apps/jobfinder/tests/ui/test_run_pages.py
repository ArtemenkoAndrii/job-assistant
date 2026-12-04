"""UI checks of the run pages at 360, 768 and 1280 px (spec #27: AC61, AC62)."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from axe_playwright_python.sync_playwright import Axe

from jobfinder.domain.keys import title_key
from jobfinder.domain.runs import RETENTION_SEARCH, Reason, RunStatus
from jobfinder.domain.vacancies import Vacancy, VacancyStatus
from tests.ui.conftest import VIEWPORTS, Live, add_profile
from tests.ui.test_profile_pages import AXE_OPTIONS, open_page

pytestmark = pytest.mark.ui

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
LONG = "Senior Principal Staff Software Engineer, Platform Reliability and Developer Experience"


def add_vacancies(live: Live, run_id: str) -> None:
    rows = [
        (VacancyStatus.MATCHED, None, "4000000001"),
        (VacancyStatus.SKIPPED_BY_FILTER, "salary", "4000000002"),
        (VacancyStatus.FAILED, "page_unreadable", None),
        (VacancyStatus.FOUND, "blocked", "4000000004"),
    ]
    for n, (status, reason, job_id) in enumerate(rows):
        live.vacancies.add(
            Vacancy(
                id=f"v{n}",
                profile_id="p0",
                run_id=run_id,
                title=LONG if n == 0 else f"Backend Engineer {n}",
                company="Example Company with a Rather Long Name Ltd",
                title_key=title_key("c", f"t{n}"),
                status=status,
                created_at=NOW.replace(minute=n),
                expire_at=NOW + RETENTION_SEARCH,
                location="Lakeside (Remote)",
                reason=reason,
                job_id=job_id,
            )
        )


def states(live: Live) -> dict[str, Callable[[Any], None]]:
    def run_in(status: RunStatus, reason: Reason | None = None) -> str:
        add_profile(live, 0, active=True)
        run, _ = live.runs.create_search_run("p0", NOW)
        if status != RunStatus.QUEUED:
            live.runs.mark_running(run.id, NOW)
        if status not in (RunStatus.QUEUED, RunStatus.RUNNING):
            live.runs.save_progress(
                run.id,
                {"cards": 9, "already_seen": 2, "opened": 4, "matched": 1, "failed": 1},
                {"extract-vacancy": 0.02},
            )
            live.runs.finish(run.id, status, NOW, reason=reason)
        add_vacancies(live, run.id)
        return run.id

    def running(page: Any) -> None:
        page.goto(f"{live.base}/runs/{run_in(RunStatus.RUNNING)}")

    def blocked(page: Any) -> None:
        page.goto(f"{live.base}/runs/{run_in(RunStatus.BLOCKED, Reason.LOGIN_WALL)}")

    def finished(page: Any) -> None:
        page.goto(f"{live.base}/runs/{run_in(RunStatus.COMPLETED)}")

    def listing(page: Any) -> None:
        run_in(RunStatus.COMPLETED)
        page.goto(f"{live.base}/runs")

    def profiles(page: Any) -> None:
        add_profile(live, 0, active=True)
        add_profile(live, 1)
        run_in_active = live.runs.create_search_run("p1", NOW)[0]
        assert run_in_active
        page.goto(f"{live.base}/profiles")

    return {
        "run-running": running,
        "run-blocked": blocked,
        "run-finished": finished,
        "runs-list": listing,
        "profiles-with-runs": profiles,
    }


STATE_NAMES = ["run-running", "run-blocked", "run-finished", "runs-list", "profiles-with-runs"]


@pytest.mark.parametrize("state", STATE_NAMES)
@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac61_no_horizontal_scrolling(browser: Any, live: Live, state: str, viewport: str) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    states(live)[state](page)
    widths = page.evaluate(
        "({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})"
    )
    assert widths["scroll"] <= widths["inner"], (state, viewport, widths)


@pytest.mark.parametrize("state", STATE_NAMES)
@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac61_axe_reports_no_violations(
    browser: Any, live: Live, state: str, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    states(live)[state](page)
    results = Axe().run(page, options=AXE_OPTIONS)
    assert results.violations_count == 0, results.generate_report()


@pytest.mark.parametrize("state", ["run-blocked", "run-finished"])
def test_ac62_vacancies_are_stacked_cards_and_targets_are_44_px_with_a_label(
    browser: Any, live: Live, state: str
) -> None:
    page = open_page(browser, *VIEWPORTS["360"])
    states(live)[state](page)
    boxes = page.evaluate(
        """() => [...document.querySelectorAll('.vacancies .card')].map(card => {
          const r = el => el.getBoundingClientRect();
          const h = card.querySelector('h3'), badge = card.querySelector('.badge');
          return {titleAbove: r(h).bottom <= r(badge).top + 1, w: r(card).width};
        })"""
    )
    assert boxes and all(b["titleAbove"] and b["w"] <= 360 for b in boxes), boxes
    small = page.evaluate(
        """() => [...document.querySelectorAll('a, button')]
          .filter(el => el.getClientRects().length)
          .map(el => ({text: (el.innerText || '').trim(),
                       w: el.getBoundingClientRect().width, h: el.getBoundingClientRect().height}))
          .filter(m => m.w < 44 || m.h < 44 || !m.text)"""
    )
    assert small == [], small
    names = page.evaluate(
        "[...document.querySelectorAll('.vacancies a')].map(a => a.innerText.trim())"
    )
    assert names and all(n.startswith("Open on LinkedIn") for n in names)
