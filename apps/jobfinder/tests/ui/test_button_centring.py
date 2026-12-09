"""Link-buttons keep their label vertically centred at every width (#95, bug: at >= 48rem
`.button { display: inline-block }` overrode `.button-link { display: flex }`)."""

from collections.abc import Callable
from typing import Any

import pytest
from axe_playwright_python.sync_playwright import Axe

from tests.ui import test_profile_pages as profile_pages
from tests.ui import test_run_pages as run_pages
from tests.ui.conftest import VIEWPORTS, Live
from tests.ui.test_profile_pages import AXE_OPTIONS, open_page

pytestmark = pytest.mark.ui

# Pages with link-buttons: New profile, View run, Delete, Cancel, Download PDF, Open on LinkedIn.
PAGES: dict[str, tuple[Callable[[Live], dict[str, Callable[[Any], None]]], str]] = {
    "profiles": (run_pages.states, "profiles-with-runs"),
    "profiles-full": (profile_pages.states, "profiles-full"),
    "delete": (profile_pages.states, "delete"),
    "run": (run_pages.states, "run-finished"),
}

CENTRE_OFFSETS = """() => [...document.querySelectorAll('a.button, button.button')]
  .filter(el => el.offsetParent !== null)
  .map(el => {
    const range = document.createRange();
    const text = [...el.childNodes].find(
      n => n.nodeType === Node.TEXT_NODE && n.textContent.trim());
    range.selectNodeContents(text);
    const t = range.getBoundingClientRect(), b = el.getBoundingClientRect();
    const offset = Math.abs((t.top + t.bottom) / 2 - (b.top + b.bottom) / 2);
    return {label: el.textContent.trim().slice(0, 30), offset, height: b.height};
  })"""


@pytest.mark.parametrize("page_name", PAGES)
@pytest.mark.parametrize("viewport", ["360", "1280"])
def test_button_labels_are_vertically_centred(
    browser: Any, live: Live, page_name: str, viewport: str
) -> None:
    page = open_page(browser, *VIEWPORTS[viewport])
    states, state = PAGES[page_name]
    states(live)[state](page)
    buttons = page.evaluate(CENTRE_OFFSETS)
    assert buttons, "the page has no buttons"
    off = [b for b in buttons if b["offset"] > 2]
    assert not off, (page_name, viewport, off)
    if page_name == "run":
        labels = {b["label"] for b in buttons}
        assert any(label.startswith("Download PDF") for label in labels), labels
        assert any(label.startswith("Open on LinkedIn") for label in labels), labels
    results = Axe().run(page, options=AXE_OPTIONS)
    assert results.violations_count == 0, results.generate_report()
