"""UI checks of the run pages at 360, 768 and 1280 px (spec #27: AC61, AC62)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from axe_playwright_python.sync_playwright import Axe

from jobfinder.domain.dossiers import (
    DOSSIER_RETENTION,
    Dossier,
    DossierFact,
    SalaryBasis,
    SalaryEstimate,
    StoredDossier,
)
from jobfinder.domain.keys import title_key
from jobfinder.domain.resumes import (
    RESUME_RETENTION,
    AddedSkill,
    ContactItem,
    ContactKind,
    EducationEntry,
    ExperienceEntry,
    IssueKind,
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
    VacancySalary,
    VacancyStatus,
)
from tests.ui.conftest import VIEWPORTS, Live, add_profile
from tests.ui.test_profile_pages import AXE_OPTIONS, open_page

pytestmark = pytest.mark.ui

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
LONG = "Senior Principal Staff Software Engineer, Platform Reliability and Developer Experience"


def add_dossier(live: Live, run_id: str) -> str:
    """A built dossier with every facet filled, long text and a pay estimate."""
    dossier_id = f"d-{run_id}"
    fact = lambda text: DossierFact(text=text, url="https://example.com/source")  # noqa: E731
    live.dossiers.add(
        StoredDossier(
            id=dossier_id,
            run_id=run_id,
            profile_id="p0",
            company_key="example company",
            dossier=Dossier(
                business=[fact("Builds logistics software for retailers across several regions.")],
                rating=[fact("Rated 3.9 out of 5 by Unbroken" + "x" * 60)],
                pros=[fact("Reviews mention a supportive team and flexible hours.")],
                cons=[fact("Reviews mention slow promotion.")],
                interview=[fact("Two rounds: a call and a technical task.")],
                salary_estimate=SalaryEstimate(
                    salary=VacancySalary(
                        min=50000, max=70000, currency="EUR", period=SalaryPeriod.YEAR
                    ),
                    basis=SalaryBasis.COMPANY_LEVEL,
                    url="https://example.com/pay",
                ),
            ),
            created_at=NOW,
            expire_at=NOW + DOSSIER_RETENTION,
        )
    )
    return dossier_id


LONG_URL = "https://www.linkedin.com/in/" + "a-very-long-profile-name-" * 6 + "example"
LONG_EMAIL = "a.very.long.email.address.for.a.test@a-very-long-example-domain-name.example.com"


def add_resume(live: Live, run_id: str) -> str:
    """A prepared resume with a long header, long bullets, one added skill and one note."""
    bullet = "Reduced the nightly billing run from three hours to forty minutes " * 3
    resume = TailoredResume(
        name="Jane Example",
        headline=LONG,
        summary="Backend engineer " * 40,
        skills=[SkillGroup(label="Tools", items=["Python", "Docker", "Kubernetes"])],
        experience=[
            ExperienceEntry(
                employer="Example Company with a Rather Long Name Ltd",
                role=LONG,
                period="2019 - 2023",
                location="Lakeside (Remote)",
                bullets=[bullet] * 6,
            )
        ],
        education=[EducationEntry(institution="State University", qualification="BSc")],
        added_skills=[
            AddedSkill(skill="Kubernetes", why_needed="Required.", what_to_learn="Pods " * 20)
        ],
    )
    live.resumes.add(
        StoredResume(
            id=f"s-{run_id}",
            run_id=run_id,
            profile_id="p0",
            vacancy_id="v0",
            truthful=True,
            resume=resume,
            contacts=[
                ContactItem(ContactKind.EMAIL, LONG_EMAIL),
                ContactItem(ContactKind.PHONE, "+34 600 000 000"),
                ContactItem(ContactKind.URL, LONG_URL),
            ],
            issues=[ReviewIssue(kind=IssueKind.QUALITY, note="The summary is a little long.")],
            rounds=1,
            created_at=NOW,
            expire_at=NOW + RESUME_RETENTION,
        )
    )
    return f"s-{run_id}"


def add_vacancies(live: Live, run_id: str) -> None:
    dossier_id = add_dossier(live, run_id)
    resume_id = add_resume(live, run_id)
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
                resume_id=resume_id if n == 0 else None,
                resume_status=ResumeStatus.PREPARED if n == 0 else None,
                dossier_id=dossier_id if n == 0 else None,
                dossier_status=(
                    DossierStatus.BUILT
                    if n == 0
                    else DossierStatus.SKIPPED_LIMIT
                    if n == 1
                    else None
                ),
            )
        )


def states(live: Live) -> dict[str, Callable[[Any], None]]:
    def run_in(status: RunStatus, reason: Reason | None = None, remember_seen: bool = True) -> str:
        add_profile(live, 0, active=True)
        run, _ = live.runs.create_search_run("p0", NOW, remember_seen=remember_seen)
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

    def finished_off(page: Any) -> None:
        page.goto(f"{live.base}/runs/{run_in(RunStatus.COMPLETED, remember_seen=False)}")
        assert page.locator("text=Already-seen vacancies were opened again").count() == 1

    def blocked(page: Any) -> None:
        page.goto(f"{live.base}/runs/{run_in(RunStatus.BLOCKED, Reason.LOGIN_WALL)}")

    def finished(page: Any) -> None:
        page.goto(f"{live.base}/runs/{run_in(RunStatus.COMPLETED)}")

    def start_error(page: Any) -> None:
        add_profile(live, 0, active=True)
        run, _ = live.runs.create_search_run("p0", NOW, remember_seen=True)
        live.runs.set_start_error(run.id)
        page.goto(f"{live.base}/runs/{run.id}")
        assert page.locator("text=The worker could not be started.").count() == 1

    def listing(page: Any) -> None:
        run_in(RunStatus.COMPLETED)
        page.goto(f"{live.base}/runs")

    def listing_busy(page: Any) -> None:
        run_in(RunStatus.COMPLETED)
        add_profile(live, 1)
        for status, reason in (
            (RunStatus.BLOCKED, Reason.BROWSER_TOOL_ERROR),
            (RunStatus.FAILED, Reason.ALL_VACANCIES_FAILED),
        ):
            run, _ = (
                live.runs.create_search_run("p1", NOW, remember_seen=True)
                if status == RunStatus.BLOCKED
                else live.runs.create_search_run("p1", NOW.replace(minute=5), remember_seen=True)
            )
            live.runs.finish(run.id, status, NOW, reason=reason)
        busy, _ = live.runs.create_search_run("p0", NOW.replace(minute=9), remember_seen=True)
        live.runs.mark_running(busy.id, NOW)
        page.goto(f"{live.base}/runs")
        assert page.locator("text=View progress").count() == 1
        assert page.locator("text=A-1 answered with an error from a browser tool.").count() >= 1

    def profiles(page: Any) -> None:
        add_profile(live, 0, active=True)
        add_profile(live, 1)
        run_in_active = live.runs.create_search_run("p1", NOW, remember_seen=True)[0]
        assert run_in_active
        page.goto(f"{live.base}/profiles")

    return {
        "run-running": running,
        "run-blocked": blocked,
        "run-finished": finished,
        "run-finished-off": finished_off,
        "run-start-error": start_error,
        "runs-list": listing,
        "runs-list-busy": listing_busy,
        "profiles-with-runs": profiles,
    }


STATE_NAMES = [
    "run-running",
    "run-blocked",
    "run-finished",
    "run-finished-off",
    "run-start-error",
    "runs-list",
    "runs-list-busy",
    "profiles-with-runs",
]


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
          const h = card.querySelector('h3'), badge = card.querySelector('.chip');
          return {titleAbove: r(h).bottom <= r(badge).top + 1, w: r(card).width};
        })"""
    )
    assert boxes and all(b["titleAbove"] and b["w"] <= 360 for b in boxes), boxes
    small = page.evaluate(
        """() => [...document.querySelectorAll('a, button')]
          .filter(el => el.getClientRects().length)
          .filter(el => !el.closest('details:not([open])'))  // a closed disclosure is not a target
          .map(el => ({text: (el.innerText || '').trim(),
                       w: el.getBoundingClientRect().width, h: el.getBoundingClientRect().height}))
          .filter(m => m.w < 44 || m.h < 44 || !m.text)"""
    )
    assert small == [], small
    names = page.evaluate(
        "[...document.querySelectorAll('.card-actions > a')].map(a => a.innerText.trim())"
    )
    assert names and all(n.startswith(("Open on LinkedIn", "Download PDF")) for n in names)  # #30


def dossier_state(page: Any, live: Live) -> None:
    states(live)["run-finished"](page)


DISCLOSURE = "details.dossier-disclosure"


@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac23_the_disclosure_is_closed_and_opens_with_one_44_px_tap(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    assert page.locator(DISCLOSURE).count() == 1
    assert page.evaluate(f"document.querySelector('{DISCLOSURE}').open") is False
    assert not page.locator(f"{DISCLOSURE} dd").first.is_visible()
    box = page.locator(f"{DISCLOSURE} summary").bounding_box()
    assert box is not None and box["width"] >= 44 and box["height"] >= 44, box
    page.locator(f"{DISCLOSURE} summary").click()  # one tap
    assert page.evaluate(f"document.querySelector('{DISCLOSURE}').open") is True
    assert page.locator(f"{DISCLOSURE} dd").first.is_visible()
    assert "company-level estimate" in page.locator(DISCLOSURE).inner_text()


@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac23_open_disclosure_has_no_horizontal_scroll_and_no_axe_violations(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    page.locator(f"{DISCLOSURE} summary").click()
    widths = page.evaluate(
        "({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})"
    )
    assert widths["scroll"] <= widths["inner"], (viewport, widths)
    results = Axe().run(page, options=AXE_OPTIONS)
    assert results.violations_count == 0, results.generate_report()
    small = page.evaluate(
        """() => [...document.querySelectorAll('.dossier a, summary')]
          .filter(el => el.getClientRects().length)
          .map(el => ({w: el.getBoundingClientRect().width, h: el.getBoundingClientRect().height}))
          .filter(m => m.w < 44 || m.h < 44)"""
    )
    assert small == [], small


def test_the_closed_disclosure_shows_a_marker_at_360_px_and_prints_open_without_it(
    browser: Any, live: Live
) -> None:
    page = open_page(browser, *VIEWPORTS["360"])
    dossier_state(page, live)
    marker = page.evaluate(
        f"getComputedStyle(document.querySelector('{DISCLOSURE} summary'), '::before').content"
    )
    assert "\u25b8" in marker, marker
    assert page.locator(f"{DISCLOSURE} summary").inner_text().strip() == "Employer details"
    page.locator(f"{DISCLOSURE} summary").click()
    opened = page.evaluate(
        f"getComputedStyle(document.querySelector('{DISCLOSURE} summary'), '::before').content"
    )
    assert "\u25be" in opened, opened
    page.locator(f"{DISCLOSURE} summary").click()
    page.emulate_media(media="print")
    assert page.evaluate(f"document.querySelector('{DISCLOSURE}').open") is False
    assert page.locator(f"{DISCLOSURE} dd").first.is_visible()
    printed = page.evaluate(
        f"getComputedStyle(document.querySelector('{DISCLOSURE} summary'), '::before').content"
    )
    assert printed in ("none", "normal"), printed  # no marker where it cannot be tapped


RESUME = "details.resume-disclosure"


@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac33_the_resume_disclosure_is_closed_at_every_width_and_opens_with_one_tap(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    assert page.locator(RESUME).count() == 1
    assert page.evaluate(f"document.querySelector('{RESUME}').open") is False
    assert not page.locator(f"{RESUME} .resume").is_visible()  # not forced open, even at 1280 px
    assert page.locator(".chips", has_text="Reviewer notes").first.is_visible()
    box = page.locator(f"{RESUME} summary").bounding_box()
    assert box is not None and box["width"] >= 44 and box["height"] >= 44, box
    page.locator(f"{RESUME} summary").click()
    assert page.locator(f"{RESUME} .resume").is_visible()
    text = page.locator(RESUME).inner_text()
    assert "Added" in text and "To learn:" in text
    assert "reviewer notes" in text.lower()  # the heading is set in capitals (#132, R5)


@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac45_the_header_shows_the_contacts_as_text_and_wraps_without_scrolling(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    page.locator(f"{RESUME} summary").click()
    header = page.locator(f"{RESUME} .resume-header")
    shown = header.inner_text()
    for contact in (LONG_EMAIL, "+34 600 000 000", LONG_URL):
        assert contact in shown
    assert "Jane Example" in shown
    assert header.locator("a").count() == 0  # text, not active links
    widths = page.evaluate(
        "({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})"
    )
    assert widths["scroll"] <= widths["inner"], (viewport, widths)


@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac36_an_open_long_resume_has_no_scroll_44_px_summary_and_no_axe_violations(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    page.locator(f"{RESUME} summary").click()
    page.locator(f"{DISCLOSURE} summary").click()  # the dossier too: the whole row is open
    widths = page.evaluate(
        "({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})"
    )
    assert widths["scroll"] <= widths["inner"], (viewport, widths)
    results = Axe().run(page, options=AXE_OPTIONS)
    assert results.violations_count == 0, results.generate_report()
    height = page.locator(f"{RESUME} summary").bounding_box()
    assert height is not None and height["height"] >= 44
    # An added skill is told apart without colour: the word "Added" and the border of its box.
    mark = page.locator(f"{RESUME} mark.added-skill")
    assert "Added" in mark.inner_text()
    box = page.locator(f"{RESUME} .added-skills li").first
    assert box.evaluate("el => getComputedStyle(el).borderTopWidth") != "0px"
    assert "To learn:" in box.inner_text()  # the why and to-learn lines are inside the box
    if viewport == "1280":
        line = page.locator(f"{RESUME} .resume").bounding_box()
        assert line is not None and line["width"] < 1000  # a readable line length


PDF_LINK = "a[href$='/resume.pdf']"


@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac15_the_download_pdf_link_is_visible_closed_44_px_named_and_axe_clean(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    assert page.evaluate(f"document.querySelector('{RESUME}').open") is False  # disclosure closed
    link = page.locator(PDF_LINK)
    assert link.count() == 1 and link.is_visible()
    assert link.inner_text().startswith("Download PDF")
    href = link.get_attribute("href") or ""
    assert re.fullmatch(r"/runs/[^/]+/vacancies/[^/]+/resume\.pdf", href), href
    box = link.bounding_box()
    assert box is not None and box["width"] >= 44 and box["height"] >= 44
    assert link.locator(".visually-hidden").inner_text().startswith(": ")  # the title follows
    widths = page.evaluate(
        "({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})"
    )
    assert widths["scroll"] <= widths["inner"], (viewport, widths)
    results = Axe().run(page, options=AXE_OPTIONS)
    assert results.violations_count == 0, results.generate_report()


def test_ac38_the_employer_details_disclosure_still_works_beside_the_resume(
    browser: Any, live: Live
) -> None:
    page = open_page(browser, *VIEWPORTS["360"])
    dossier_state(page, live)
    page.locator(f"{DISCLOSURE} summary").click()
    assert page.locator(f"{DISCLOSURE} dd").first.is_visible()
    assert page.evaluate(f"document.querySelector('{RESUME}').open") is False
    assert page.locator(f"{RESUME} button, {RESUME} form").count() == 0


def first_card(page: Any) -> Any:
    return page.locator(".vacancies .card").first


@pytest.mark.parametrize("viewport", ["360", "1280"])
def test_ac12_the_actions_are_under_the_header_side_by_side_wide_and_stacked_on_a_phone(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    card = first_card(page)
    pdf = card.get_by_role("link", name="Download PDF").bounding_box()
    linkedin = card.get_by_role("link", name="Open on LinkedIn").bounding_box()
    header = card.locator(".chips").bounding_box()
    resume = card.locator("summary", has_text="Tailored resume").bounding_box()
    assert pdf and linkedin and header and resume
    assert linkedin["y"] < resume["y"]  # above every disclosure
    if (
        viewport != "1280"
    ):  # from 48rem the actions can sit on the right of the header row (#132, R4)
        assert header["y"] < pdf["y"]
    assert pdf["height"] >= 44 and linkedin["height"] >= 44
    if viewport == "1280":
        assert abs(pdf["y"] - linkedin["y"]) < 2 and pdf["x"] + pdf["width"] <= linkedin["x"]
    else:
        assert pdf["y"] + pdf["height"] <= linkedin["y"] and pdf["width"] > 280


@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac14_both_disclosures_are_closed_on_every_width_resume_first(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    dossier_state(page, live)
    card = first_card(page)
    assert card.locator("details[open]").count() == 0
    assert not card.locator(".dossier").is_visible() and not card.locator(".resume").is_visible()
    names = card.locator("summary").all_inner_texts()
    assert [n.strip() for n in names] == ["Tailored resume", "Employer details"]


def test_ac6_the_counts_are_visible_at_1280_px_and_behind_all_counts_on_a_phone(
    browser: Any, live: Live
) -> None:
    wide = open_page(browser, *VIEWPORTS["1280"])
    dossier_state(wide, live)
    assert wide.locator("#run-counts").is_visible()
    assert not wide.locator(".counts-disclosure summary").is_visible()
    phone = open_page(browser, *VIEWPORTS["360"])
    dossier_state(phone, live)
    assert not phone.locator("#run-counts").is_visible()
    phone.locator(".counts-disclosure summary").click()
    assert phone.locator("#run-counts").is_visible()
    assert phone.locator(".headline").is_visible()


def test_ac28_in_print_closed_disclosures_show_their_content_without_a_marker(
    browser: Any, live: Live
) -> None:
    page = open_page(browser, *VIEWPORTS["1280"])
    dossier_state(page, live)
    assert not page.locator(f"{RESUME} .resume").is_visible()  # on screen, closed
    page.emulate_media(media="print")
    assert page.locator(f"{RESUME} .resume").is_visible()
    assert page.locator(f"{DISCLOSURE} dd").first.is_visible()
    for selector in (RESUME, DISCLOSURE):
        marker = page.evaluate(
            f"getComputedStyle(document.querySelector('{selector} summary'), '::before').content"
        )
        assert marker in ("none", "normal"), marker


def test_ac30_without_javascript_tabs_and_disclosures_work(browser: Any, live: Live) -> None:
    context = browser.new_context(viewport={"width": 390, "height": 740}, java_script_enabled=False)
    page = context.new_page()
    dossier_state(page, live)
    assert page.locator(".tab[aria-current='page']").inner_text().startswith("Matched")
    page.get_by_role("link", name="Skipped").click()
    page.wait_for_url("**tab=skipped")
    assert page.locator(".tab[aria-current='page']").inner_text().startswith("Skipped")
    assert page.locator(".rows .row").count() >= 1
    page.goto(page.url.split("?")[0] + "?tab=matched")
    page.locator(f"{RESUME} summary").click()  # a native disclosure needs no script
    assert page.locator(f"{RESUME} .resume").is_visible()
    context.close()


def test_ac16_an_open_disclosure_survives_the_status_poll(browser: Any, live: Live) -> None:
    page = open_page(browser, *VIEWPORTS["1280"])
    states(live)["run-running"](page)
    page.locator(f"{RESUME} summary").click()
    page.evaluate(
        "document.querySelector('#run-status').dataset.old = '1';"
        "document.querySelector('#run-vacancies').dataset.old = '1'"
    )
    page.wait_for_function(
        "!document.querySelector('#run-status').dataset.old", timeout=8000
    )  # the status part was swapped by a poll ...
    assert page.evaluate("document.querySelector('#run-vacancies').dataset.old") == "1"
    assert page.evaluate(f"document.querySelector('{RESUME}').open") is True  # ... the list was not
    assert page.locator(f"{RESUME} .resume").is_visible()


def test_the_tabs_stay_inside_the_content_column_at_360_px(browser: Any, live: Live) -> None:
    page = open_page(browser, *VIEWPORTS["360"])
    dossier_state(page, live)
    tabs = page.locator(".tab").all()
    assert len(tabs) == 3
    for tab in tabs:
        box = tab.bounding_box()
        assert box and box["x"] >= 16 - 1 and box["x"] + box["width"] <= 360 - 16 + 1, box
        assert box["height"] >= 44


def test_the_end_of_a_run_shows_the_new_card_after_one_vacancy_fetch(
    browser: Any, live: Live
) -> None:
    add_profile(live, 0, active=True)
    run, _ = live.runs.create_search_run("p0", NOW, remember_seen=True)
    live.runs.mark_running(run.id, NOW)
    page = open_page(browser, *VIEWPORTS["1280"])
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))
    page.goto(f"{live.base}/runs/{run.id}")
    assert page.locator("text=None yet.").count() == 1
    assert not [u for u in requests if "/vacancies" in u]  # the list is never polled
    live.runs.finish(run.id, RunStatus.COMPLETED, NOW)  # the run ends ...
    live.vacancies.add(  # ... having found one match
        Vacancy(
            id="late",
            profile_id="p0",
            run_id=run.id,
            title="Late Match Engineer",
            company="Example Company",
            title_key=title_key("c", "late"),
            status=VacancyStatus.MATCHED,
            created_at=NOW,
            expire_at=NOW + RETENTION_SEARCH,
            job_id="4000000009",
        )
    )
    page.wait_for_selector("text=Late Match Engineer", timeout=8000)  # after the next poll
    page.wait_for_timeout(4000)  # two more poll periods: nothing more is fetched
    assert len([u for u in requests if f"/runs/{run.id}/vacancies?tab=matched" in u]) == 1
    statuses = len([u for u in requests if u.endswith(f"/runs/{run.id}/status")])
    page.wait_for_timeout(3500)
    assert len([u for u in requests if u.endswith(f"/runs/{run.id}/status")]) == statuses
    assert page.locator(".chip", has_text="Completed").first.is_visible()


@pytest.mark.parametrize("viewport", ["768", "1280"])
def test_ac20_the_runs_list_is_a_table_from_48rem_and_rows_on_a_phone(
    browser: Any, live: Live, viewport: str
) -> None:
    wide = open_page(browser, *VIEWPORTS[viewport])
    states(live)["runs-list"](wide)
    assert wide.locator(".runs-table").is_visible() and not wide.locator(".run-rows").is_visible()
    phone = open_page(browser, *VIEWPORTS["360"])
    states(live)["runs-list"](phone)
    assert phone.locator(".run-rows").is_visible() and not phone.locator(".runs-table").is_visible()
