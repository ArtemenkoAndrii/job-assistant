# ruff: noqa: E501 (the JavaScript snippets run on one line)
"""Layout checks against the mockups (#132): the look is tested, not only the behaviour.

The checks run on the synthetic states of the run and profile pages. The same states are saved as
screenshots at 375 and 1280 px (`UI_SCREENSHOT_DIR`, default `ui-screenshots/`) so the owner can compare them
with the mockups; CI uploads that folder as an artifact."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.ui import test_profile_pages as profile_pages
from tests.ui import test_run_pages as run_pages
from tests.ui.conftest import VIEWPORTS, Live
from tests.ui.test_profile_pages import open_page

pytestmark = pytest.mark.ui

SHOT_VIEWPORTS = {"375": (375, 812), "1280": (1280, 800)}
SCREENSHOTS = Path(os.environ.get("UI_SCREENSHOT_DIR", "ui-screenshots"))


def edge(page: Any, selector: str, side: str = "left") -> float:
    return page.evaluate(f"document.querySelector({selector!r}).getBoundingClientRect().{side}")


def box(page: Any, selector: str) -> dict[str, float]:
    return page.evaluate(
        f"(() => {{ const r = document.querySelector({selector!r}).getBoundingClientRect();"
        " return {left: r.left, right: r.right, top: r.top, bottom: r.bottom,"
        " width: r.width, height: r.height}; })()"
    )


def lines(page: Any, selector: str) -> int:
    """How many lines the text of the element takes (rects of its text, not of its box)."""
    return page.evaluate(
        f"""(() => {{
          const range = document.createRange();
          range.selectNodeContents(document.querySelector({selector!r}));
          return new Set([...range.getClientRects()].map(r => Math.round(r.top))).size;
        }})()"""
    )


def rgb(page: Any, selector: str, prop: str) -> str:
    return page.evaluate(
        f"getComputedStyle(document.querySelector({selector!r})).getPropertyValue({prop!r})"
    )


def at_1280(live: Live, browser: Any, state: Callable[[Live], dict[str, Any]], name: str) -> Any:
    page = open_page(browser, *VIEWPORTS["1280"])
    state(live)[name](page)
    return page


RUN = run_pages.states
PROFILE = profile_pages.states


@pytest.mark.parametrize("name", ["profiles-two", "settings", "profiles-empty"])
def test_g1_the_brand_and_the_title_share_a_left_edge_and_sign_out_the_right_edge(
    browser: Any, live: Live, name: str
) -> None:
    page = at_1280(live, browser, PROFILE, name)
    assert abs(edge(page, ".brand") - edge(page, "main h1")) <= 1
    container = box(page, "main")
    assert container["width"] <= 1120 + 1  # 70rem
    assert abs(edge(page, ".signout", "right") - (container["right"] - 32)) <= 1


def test_g1_the_run_page_title_sits_under_the_breadcrumb_at_the_same_edge(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, RUN, "run-finished")
    assert abs(edge(page, ".brand") - edge(page, "main h1")) <= 1
    assert abs(edge(page, ".brand") - edge(page, ".crumbs")) <= 1
    assert edge(page, ".crumbs", "bottom") <= edge(page, "main h1", "top") + 1


@pytest.mark.parametrize("viewport", ["360", "1280"])
def test_g2_the_page_is_light_grey_the_header_white_and_blocks_are_cards(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    PROFILE(live)["settings-checks"](page)
    assert rgb(page, "body", "background-color") == "rgb(246, 247, 249)"
    assert rgb(page, ".site-header", "background-color") == "rgb(255, 255, 255)"
    assert rgb(page, ".site-header", "border-bottom-width") == "1px"
    card = ".panel"
    assert rgb(page, card, "background-color") == "rgb(255, 255, 255)"
    assert rgb(page, card, "border-top-color") == "rgb(223, 227, 232)"
    assert rgb(page, card, "border-top-left-radius") == "12px"


def test_g3_sign_out_is_a_nav_item_not_an_underlined_link(browser: Any, live: Live) -> None:
    page = at_1280(live, browser, PROFILE, "profiles-two")
    assert rgb(page, ".signout", "text-decoration-line") == "none"
    assert box(page, ".signout")["height"] >= 44
    assert rgb(page, ".signout", "border-top-left-radius") == rgb(
        page, ".site-header nav a", "border-top-left-radius"
    )


@pytest.mark.parametrize("viewport", ["360", "1280"])
def test_g4_the_nav_order_is_profiles_runs_settings(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    PROFILE(live)["profiles-two"](page)
    assert page.locator(".site-header nav a").all_inner_texts() == ["Profiles", "Runs", "Settings"]


def test_g5_the_title_is_28_px_and_new_profile_is_on_its_right(browser: Any, live: Live) -> None:
    page = at_1280(live, browser, PROFILE, "profiles-two")
    assert rgb(page, "main h1", "font-size") == "28px"
    title, action = box(page, "main h1"), box(page, ".page-head .button")
    assert action["left"] > title["right"]
    assert abs((action["top"] + action["bottom"]) / 2 - (title["top"] + title["bottom"]) / 2) <= 6
    assert abs(action["right"] - box(page, "main")["right"] + 32) <= 1


def test_r1_the_run_title_is_the_profile_name_with_status_and_time_on_one_line(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, RUN, "run-finished")
    assert page.locator("main h1").inner_text() == "Backend roles 0"
    assert " ".join(page.locator(".crumbs").inner_text().split()).startswith("Runs /")
    chip, when = box(page, ".status .chip"), box(page, ".status .when")
    assert abs(chip["top"] - when["top"]) < 20 and when["left"] > chip["right"]
    assert "Started" in page.locator(".status .when").inner_text()
    assert box(page, ".status")["top"] >= box(page, "main h1")["bottom"] - 1


def test_r2_the_summary_is_a_number_over_a_line_and_a_one_row_strip_at_1280(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, RUN, "run-finished")
    assert rgb(page, ".summary", "background-color") == "rgb(255, 255, 255)"
    assert page.locator(".lead-label").inner_text().lower() == "matched"
    number, rest = box(page, ".lead-number"), box(page, ".lead-rest")
    assert number["height"] >= 40 and rest["top"] >= number["bottom"] - 1
    tops = page.evaluate(
        "[...document.querySelectorAll('#run-counts > div')].map(d => Math.round(d.getBoundingClientRect().top))"
    )
    assert len(tops) >= 8 and len(set(tops)) <= 2, tops  # a strip of at most two rows, not a grid
    value, label = (
        box(page, "#run-counts div:first-child dd"),
        box(page, "#run-counts div:first-child dt"),
    )
    assert value["bottom"] <= label["top"] + 1  # the value over its label
    assert rgb(page, "#run-counts div:nth-child(2)", "border-left-width") == "1px"
    assert box(page, ".summary")["right"] <= box(page, "main")["right"] - 32 + 1


def test_r2_on_a_phone_the_number_and_one_line_then_a_44_px_all_counts_with_a_marker(
    browser: Any, live: Live
) -> None:
    page = open_page(browser, *SHOT_VIEWPORTS["375"])
    RUN(live)["run-finished"](page)
    assert (
        box(page, ".headline")["height"] <= 50 and box(page, ".lead-number")["height"] >= 30
    )  # one line
    summary = box(page, ".counts-disclosure summary")
    assert summary["height"] >= 44 and summary["width"] >= 44
    marker = page.evaluate(
        "getComputedStyle(document.querySelector('.counts-disclosure summary'), '::before').content"
    )
    assert "▸" in marker, marker
    assert not page.locator("#run-counts").is_visible()


def test_r3_the_vacancies_heading_and_the_tabs_share_a_row_in_a_white_box(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, RUN, "run-finished")
    heading, tabs = box(page, "#vacancies-heading"), box(page, ".tabs")
    assert tabs["left"] > heading["right"]
    assert abs((heading["top"] + heading["bottom"]) / 2 - (tabs["top"] + tabs["bottom"]) / 2) <= 4
    assert rgb(page, ".tabs", "background-color") == "rgb(255, 255, 255)"
    assert rgb(page, ".tab[aria-current='page']", "background-color") == "rgb(27, 27, 27)"
    assert tabs["right"] <= box(page, "main")["right"] - 32 + 1  # at the right edge


def test_r4_the_matched_card_has_its_actions_on_the_right_of_the_header_row(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, RUN, "run-finished")
    title, actions = box(page, ".vacancies .card h3"), box(page, ".vacancies .card .card-actions")
    main = box(page, ".vacancies .card .card-main")
    assert actions["left"] >= main["right"] - 1 and actions["top"] <= title["bottom"]
    assert actions["right"] <= box(page, ".vacancies .card")["right"]
    summaries = page.evaluate(
        """[...document.querySelectorAll('.vacancies .card > details')].map(d => ({
          h: d.querySelector('summary').getBoundingClientRect().height,
          rule: getComputedStyle(d).borderTopWidth, gap: getComputedStyle(d).marginBottom}))"""
    )
    assert len(summaries) == 2
    assert all(s["h"] >= 48 and s["rule"] == "1px" and s["gap"] == "0px" for s in summaries)


def test_r4_on_a_phone_the_actions_stack_under_the_chips(browser: Any, live: Live) -> None:
    page = open_page(browser, *SHOT_VIEWPORTS["375"])
    RUN(live)["run-finished"](page)
    main, actions = (
        box(page, ".vacancies .card .card-main"),
        box(page, ".vacancies .card .card-actions"),
    )
    assert actions["top"] >= main["bottom"] - 1
    assert actions["width"] >= box(page, ".vacancies .card")["width"] - 40


def test_r5_the_resume_block_reads_like_the_pdf(browser: Any, live: Live) -> None:
    page = at_1280(live, browser, RUN, "run-finished")
    page.locator(f"{run_pages.RESUME} summary").click()
    head = ".resume-header"
    assert rgb(page, head, "border-left-width") == "4px"
    assert rgb(page, head, "border-left-color") == "rgb(31, 95, 139)"
    assert rgb(page, ".resume-name", "color") == "rgb(18, 59, 87)"
    name, headline, contacts = (
        box(page, ".resume-name"),
        box(page, ".resume-headline"),
        box(page, ".resume-contacts"),
    )
    assert name["bottom"] <= headline["top"] + 1 <= contacts["top"] + 1  # name, headline, contacts
    assert rgb(page, ".resume h4", "text-transform") == "uppercase"
    assert rgb(page, ".resume h4", "border-bottom-width") == "1px"
    for skill in page.locator(".resume-skills p").all():
        assert skill.evaluate("e => e.querySelector('strong').textContent.endsWith(':')")
        assert lines(page, ".resume-skills p") == 1


def test_r5_contacts_are_stacked_on_a_phone_and_on_fewer_lines_at_1280(
    browser: Any, live: Live
) -> None:
    wide = at_1280(live, browser, RUN, "run-finished")
    wide.locator(f"{run_pages.RESUME} summary").click()
    phone = open_page(browser, *SHOT_VIEWPORTS["375"])
    RUN(live)["run-finished"](phone)
    phone.locator(f"{run_pages.RESUME} summary").click()
    items = phone.evaluate(
        "[...document.querySelectorAll('.resume-contacts li')].map(li => Math.round(li.getBoundingClientRect().top))"
    )
    assert len(set(items)) == len(items) == 3  # one per line
    wide_items = wide.evaluate(
        "[...document.querySelectorAll('.resume-contacts li')].map(li => Math.round(li.getBoundingClientRect().top))"
    )
    assert len(set(wide_items)) < len(wide_items) or len(wide_items) == 1


def test_l1_the_runs_table_is_in_a_white_card_and_a_date_cell_is_one_line(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, RUN, "runs-list-busy")
    assert rgb(page, ".table-card", "background-color") == "rgb(255, 255, 255)"
    assert rgb(page, ".table-card", "border-top-left-radius") == "12px"
    assert rgb(page, ".runs-table th", "font-size") == "13px"
    assert rgb(page, ".runs-table th", "color") == "rgb(74, 74, 74)"
    assert rgb(page, ".runs-table td a", "font-weight") in ("600", "700")
    first = ".runs-table tbody tr:first-child"
    assert lines(page, f"{first} td:nth-child(1) a") == 1
    assert lines(page, f"{first} td:nth-child(2)") == 1
    long_name = page.evaluate(
        "[...document.querySelectorAll('.runs-table tbody tr')].map(r => r.querySelector('td:nth-child(2)').getClientRects().length)"
    )
    assert all(n == 1 for n in long_name)


def test_l2_a_blocked_run_shows_its_reason_and_resume_under_the_chip_without_a_taller_row(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, RUN, "runs-list-busy")
    row = ".runs-table tbody tr:has(.text-button)"
    reason, resume = box(page, f"{row} .reason"), box(page, f"{row} .text-button")
    chip = box(page, f"{row} .chip")
    assert reason["top"] >= chip["bottom"] - 1
    assert (
        resume["top"] >= reason["top"] - 14 and resume["top"] >= chip["bottom"] - 14
    )  # inline, after the text
    assert resume["height"] >= 44 and resume["width"] >= 44
    assert page.locator(f"{row} form[method=post] button").count() == 1
    assert page.locator(f"{row} .button").count() == 0  # not a full outlined button
    # Resume sits on the last line of the reason, not on a row of its own (font-independent).
    last_line = page.evaluate(
        f"""(() => {{ const r = document.createRange();
          r.selectNodeContents(document.querySelector({row + " .reason"!r}));
          const rects = [...r.getClientRects()]; const l = rects[rects.length - 1];
          return {{top: l.top, bottom: l.bottom}}; }})()"""
    )
    middle = (resume["top"] + resume["bottom"]) / 2
    assert last_line["top"] - 4 <= middle <= last_line["bottom"] + 4, (last_line, resume)


def test_p1_the_profile_card_spans_the_container_with_its_actions_on_the_right(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, PROFILE, "profiles-two")
    card, title, actions = (
        box(page, ".profile-cards .card"),
        box(page, ".title-line h2"),
        box(page, ".profile-cards .card .card-actions"),
    )
    assert card["width"] >= 1056 - 2
    assert actions["left"] > box(page, ".title-line .chip")["right"]
    assert actions["top"] < box(page, ".profile-main")["bottom"]  # beside the text, not under it
    assert abs(title["left"] - card["left"] - 24 - 1) <= 2
    mid = (actions["top"] + actions["bottom"]) / 2
    main = box(page, ".profile-main")
    assert abs(mid - (main["top"] + main["bottom"]) / 2) <= 3  # vertically centred
    chip = box(page, ".title-line .chip")
    assert abs((chip["top"] + chip["bottom"]) / 2 - (title["top"] + title["bottom"]) / 2) <= 4
    buttons = page.evaluate(
        "[...document.querySelectorAll('.profile-cards .card:first-child .card-actions .button')]"
        ".map(b => Math.round(b.getBoundingClientRect().top))"
    )
    assert len(buttons) == 3 and len(set(buttons)) == 1, buttons  # one row


def test_p2_the_last_run_date_is_the_link_on_one_line(browser: Any, live: Live) -> None:
    page = at_1280(live, browser, PROFILE, "profiles-last-run")
    link = page.locator(".last-run a")
    assert link.count() == 1 and link.inner_text().startswith("9 Dec, 15:14")
    assert "View" not in page.locator(".last-run").inner_text()
    assert page.locator(".last-run").inner_text().startswith("Last run 9 Dec, 15:14")
    assert box(page, ".last-run")["height"] < 40  # one line
    assert box(page, ".last-run a")["height"] >= 44


@pytest.mark.parametrize("viewport", ["375", "1280"])
def test_p3_re_open_seen_is_a_quiet_text_button(browser: Any, live: Live, viewport: str) -> None:
    page = open_page(browser, *SHOT_VIEWPORTS[viewport])
    PROFILE(live)["profiles-off"](page)
    button = page.locator(".seen-toggle button").first
    assert "button" not in (button.get_attribute("class") or "").split()
    assert button.evaluate("e => getComputedStyle(e).borderTopWidth") == "0px"
    assert button.evaluate("e => getComputedStyle(e).backgroundColor") == "rgba(0, 0, 0, 0)"
    assert box(page, ".seen-toggle button")["width"] < box(page, ".card")["width"] / 2
    if viewport == "1280":
        hint, toggle = box(page, ".seen-row .hint"), box(page, ".seen-toggle button")
        assert abs((hint["top"] + hint["bottom"]) / 2 - (toggle["top"] + toggle["bottom"]) / 2) <= 6


def test_s1_notifications_is_a_card_and_the_field_and_save_stop_at_640_px(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, PROFILE, "settings")
    assert page.locator(".panel h2").inner_text() == "Notifications"
    assert rgb(page, ".panel", "background-color") == "rgb(255, 255, 255)"
    form = box(page, ".panel .form")
    assert form["width"] <= 640 + 1 and box(page, ".panel")["width"] > 900
    field, save = box(page, "#email"), box(page, ".panel .button")
    assert save["left"] >= field["right"] and abs(save["bottom"] - field["bottom"]) <= 2
    assert save["right"] <= form["right"] + 1


def test_s2_a_check_card_has_its_button_on_the_title_row_and_a_one_line_tinted_result(
    browser: Any, live: Live
) -> None:
    page = at_1280(live, browser, PROFILE, "settings-checks")
    title, button = box(page, ".check h3"), box(page, ".check .button")
    assert button["left"] > title["right"]
    assert abs((title["top"] + title["bottom"]) / 2 - (button["top"] + button["bottom"]) / 2) <= 6
    assert rgb(page, ".check > p.muted", "color") == "rgb(74, 74, 74)"
    ok, bad = ".check-ok", ".check-bad"
    assert rgb(page, ok, "background-color") == "rgb(230, 244, 234)"
    assert rgb(page, bad, "background-color") == "rgb(252, 232, 230)"
    for selector in (ok, bad):
        label, text = (
            box(page, f"{selector} .result-label"),
            page.evaluate(
                f"(() => {{ const r = document.createRange(); const p = document.querySelector({selector!r});"
                " r.selectNodeContents(p.lastChild); return r.getClientRects()[0].top; })()"
            ),
        )
        assert abs(label["top"] - text) < 12  # the label and the text start on the same line
        assert rgb(page, f"{selector} .result-label", "font-weight") in ("600", "700")
    assert "· 9 Dec, 15:14 Madrid" in page.locator(ok).inner_text()
    assert lines(page, f"{ok}") <= 2


ALL_STATES: list[tuple[str, str]] = [
    *[(f"run-{n}", n) for n in run_pages.STATE_NAMES],
    *[(f"profile-{n}", n) for n in profile_pages.STATE_NAMES],
]


@pytest.mark.parametrize(("shot", "name"), ALL_STATES)
@pytest.mark.parametrize("viewport", list(SHOT_VIEWPORTS))
def test_screenshots_of_the_synthetic_states(
    browser: Any, live: Live, shot: str, name: str, viewport: str
) -> None:
    page = open_page(browser, *SHOT_VIEWPORTS[viewport])
    source = RUN if shot.startswith("run-") else PROFILE
    source(live)[name](page)
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SCREENSHOTS / f"{name}-{viewport}.png"), full_page=True)


@pytest.mark.parametrize("viewport", list(SHOT_VIEWPORTS))
def test_screenshots_of_the_run_page_with_its_disclosures_open(
    browser: Any, live: Live, viewport: str
) -> None:
    page = open_page(browser, *SHOT_VIEWPORTS[viewport])
    RUN(live)["run-finished"](page)
    for summary in page.locator(".vacancies .card > details > summary").all():
        summary.click()
    page.locator(".counts-disclosure summary:visible").click() if viewport == "375" else None
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SCREENSHOTS / f"run-finished-open-{viewport}.png"), full_page=True)
