"""UI checks of the profile and settings pages at 360, 768 and 1280 px (spec #26: AC52-AC55)."""

from collections.abc import Callable
from typing import Any

import pytest
from axe_playwright_python.sync_playwright import Axe

from tests.ui.conftest import VIEWPORTS, Live, add_profile
from tests.unit.web_helpers import REQUIREMENTS_TEXT, RESUME_TEXT

pytestmark = pytest.mark.ui

AXE_OPTIONS = {
    "runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}
}


def open_page(browser: Any, width: int, height: int) -> Any:
    context = browser.new_context(viewport={"width": width, "height": height})
    return context.new_page()


def fill_and_preview(page: Any, live: Live) -> None:
    page.goto(f"{live.base}/profiles/new")
    page.fill("#name", "Backend roles")
    page.set_input_files(
        "#resume", {"name": "resume.txt", "mimeType": "text/plain", "buffer": RESUME_TEXT.encode()}
    )
    page.set_input_files(
        "#requirements",
        {
            "name": "requirements.md",
            "mimeType": "text/markdown",
            "buffer": REQUIREMENTS_TEXT.encode(),
        },
    )
    page.click("text=Preview")
    page.wait_for_selector("text=From your requirements")


def states(live: Live) -> dict[str, Callable[[Any], None]]:
    """Each state of each page: how to get a page into it."""

    def empty(page: Any) -> None:
        page.goto(f"{live.base}/profiles")

    def two(page: Any) -> None:
        add_profile(live, 0, active=True)
        add_profile(live, 1)
        page.goto(f"{live.base}/profiles")

    def off(page: Any) -> None:
        add_profile(live, 0, remember_seen=False)
        add_profile(live, 1)
        page.goto(f"{live.base}/profiles")
        assert page.locator("text=Re-opens already-seen vacancies").count() == 1

    def full(page: Any) -> None:
        for n in range(3):
            add_profile(live, n)
        page.goto(f"{live.base}/profiles")

    def new_empty(page: Any) -> None:
        page.goto(f"{live.base}/profiles/new")

    def new_error(page: Any) -> None:
        page.goto(f"{live.base}/profiles/new")
        page.set_input_files("#resume", {"name": "resume.docx", "mimeType": "x/y", "buffer": b"x"})
        page.set_input_files(
            "#requirements", {"name": "r.md", "mimeType": "text/markdown", "buffer": b"REQ"}
        )
        page.click("text=Preview")
        page.wait_for_selector("text=Use a PDF, TXT or Markdown")

    def new_preview(page: Any) -> None:
        fill_and_preview(page, live)

    def delete(page: Any) -> None:
        add_profile(live, 0)
        page.goto(f"{live.base}/profiles/p0/delete")

    def settings(page: Any) -> None:
        page.goto(f"{live.base}/settings")

    return {
        "profiles-empty": empty,
        "profiles-two": two,
        "profiles-off": off,
        "profiles-full": full,
        "new-empty": new_empty,
        "new-error": new_error,
        "new-preview": new_preview,
        "delete": delete,
        "settings": settings,
    }


STATE_NAMES = [
    "profiles-empty",
    "profiles-two",
    "profiles-off",
    "profiles-full",
    "new-empty",
    "new-error",
    "new-preview",
    "delete",
    "settings",
]


@pytest.mark.parametrize("state", STATE_NAMES)
@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac52_no_horizontal_scrolling(browser: Any, live: Live, state: str, viewport: str) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    states(live)[state](page)
    widths = page.evaluate(
        "({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})"
    )
    assert widths["scroll"] <= widths["inner"], (state, viewport, widths)


@pytest.mark.parametrize("state", STATE_NAMES)
@pytest.mark.parametrize("viewport", list(VIEWPORTS))
def test_ac53_axe_reports_no_violations(
    browser: Any, live: Live, state: str, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    states(live)[state](page)
    results = Axe().run(page, options=AXE_OPTIONS)
    assert results.violations_count == 0, results.generate_report()


@pytest.mark.parametrize("state", STATE_NAMES)
def test_ac54_targets_are_44_px_and_every_input_has_a_label(
    browser: Any, live: Live, state: str
) -> None:
    page = open_page(browser, *VIEWPORTS["360"])
    states(live)[state](page)
    too_small = page.evaluate(
        """() => [...document.querySelectorAll('a, button, input:not([type=hidden])')]
          .filter(el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden')
          .map(el => ({tag: el.tagName, text: (el.innerText || el.name || '').trim(),
                       w: el.getBoundingClientRect().width, h: el.getBoundingClientRect().height}))
          .filter(m => m.w < 44 || m.h < 44)"""
    )
    assert too_small == [], too_small
    unlabelled = page.evaluate(
        """() => [...document.querySelectorAll('input:not([type=hidden])')]
          .filter(el => !el.labels || el.labels.length === 0 || !el.labels[0].innerText.trim())
          .map(el => el.name)"""
    )
    assert unlabelled == [], unlabelled
    for label in page.locator("label").all():
        assert label.is_visible()


def test_ac55_activate_and_delete_are_one_tap_on_a_phone_card(browser: Any, live: Live) -> None:
    page = open_page(browser, *VIEWPORTS["360"])
    states(live)["profiles-two"](page)
    card = page.locator(".card").first
    for control in (
        card.get_by_role("button", name="Deactivate"),
        card.get_by_role("link", name="Delete"),
    ):
        assert control.is_visible()
        box = control.bounding_box()
        assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 360
    card.get_by_role("button", name="Deactivate").click()
    page.wait_for_selector("text=Inactive")
    assert live.profiles.get("p0").active is False  # type: ignore[union-attr]
