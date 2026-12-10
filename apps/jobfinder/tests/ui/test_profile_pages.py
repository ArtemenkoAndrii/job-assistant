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


def settings_page(browser: Any, live: Live, viewport: str) -> Any:
    page = open_page(browser, *VIEWPORTS[viewport])
    page.goto(f"{live.base}/settings")
    return page


def test_ac24_the_actions_are_one_row_wide_and_stacked_on_a_phone(browser: Any, live: Live) -> None:
    for viewport in ("1280", "360"):
        page = open_page(browser, *VIEWPORTS[viewport])
        add_profile(live, 0, active=True)
        page.goto(f"{live.base}/profiles")
        card = page.locator(".card").first
        run = card.get_by_role("button", name="Run now").bounding_box()
        off = card.get_by_role("button", name="Deactivate").bounding_box()
        delete = card.get_by_role("link", name="Delete").bounding_box()
        assert run and off and delete
        assert min(run["height"], off["height"], delete["height"]) >= 44
        if viewport == "1280":
            assert abs(run["y"] - off["y"]) < 2 and abs(run["y"] - delete["y"]) < 2
        else:
            assert run["y"] + run["height"] <= off["y"] and off["y"] + off["height"] <= delete["y"]
            assert delete["width"] > 280
        style = card.get_by_role("link", name="Delete").evaluate(
            "el => [getComputedStyle(el).backgroundColor, getComputedStyle(el).borderTopWidth]"
        )
        assert style == ["rgb(255, 255, 255)", "2px"]  # outlined, not a filled red button
        assert (
            card.get_by_role("button", name="Run now").evaluate(
                "el => getComputedStyle(el).backgroundColor"
            )
            != "rgb(255, 255, 255)"
        )
        for profile in live.profiles.list():
            live.profiles.delete(profile.id)


def test_ac25_save_shares_the_row_with_the_email_field_wide_and_stacks_on_a_phone(
    browser: Any, live: Live
) -> None:
    wide = settings_page(browser, live, "1280")
    field, save = (
        wide.locator("#email").bounding_box(),
        wide.get_by_role("button", name="Save").bounding_box(),
    )
    assert (
        field
        and save
        and field["y"] < save["y"] + save["height"]
        and save["y"] < field["y"] + field["height"]
    )
    assert save["width"] < 200  # not stretched over the form
    phone = settings_page(browser, live, "360")
    field, save = (
        phone.locator("#email").bounding_box(),
        phone.get_by_role("button", name="Save").bounding_box(),
    )
    assert field and save and save["y"] >= field["y"] + field["height"]


def test_ac27_a_source_link_is_a_44_px_target_without_a_tall_gap(browser: Any, live: Live) -> None:
    from tests.ui import test_run_pages as run_pages

    page = open_page(browser, *VIEWPORTS["1280"])
    run_pages.states(live)["run-finished"](page)
    page.locator("details.dossier-disclosure summary").click()
    measured = page.evaluate(
        """() => [...document.querySelectorAll('.dossier dd')]
          .filter(dd => dd.querySelector('a'))
          .map(dd => ({link: dd.querySelector('a').getBoundingClientRect().height,
                       dd: dd.getBoundingClientRect().height,
                       lines: Math.round(dd.getClientRects()[0].height / 24)}))"""
    )
    assert measured
    assert all(m["link"] >= 44 for m in measured), measured
    # The facts are whole text lines high (24 px each): the target adds no gap before the next line.
    assert all(abs(m["dd"] / 24 - round(m["dd"] / 24)) < 0.05 for m in measured), measured
    assert any(m["dd"] <= 30 for m in measured), measured  # a one-line fact is one line high
