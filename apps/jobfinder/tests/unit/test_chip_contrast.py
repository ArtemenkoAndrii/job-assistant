"""Every chip kind meets WCAG 2.2 AA text contrast, read from app.css, so a kind that no page state
renders is still checked (spec #95: AC3, NFR-U4). axe checks the rendered ones as well."""

import re
from pathlib import Path

import pytest

from jobfinder.web.pages import WEB_DIR

CSS = (WEB_DIR / "static" / "app.css").read_text()
KINDS = ["ok", "warn", "bad", "info", "muted"]


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    r, g, b = (int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def colours(kind: str) -> tuple[str, str]:
    rule = re.search(rf"\.chip-{kind}\s*\{{([^}}]*)\}}", CSS)
    assert rule, f"no .chip-{kind} rule in app.css"
    text = re.search(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{6})", rule.group(1))
    background = re.search(r"background:\s*(#[0-9a-fA-F]{6})", rule.group(1))
    assert text and background, f".chip-{kind} needs a literal text and background colour"
    return text.group(1), background.group(1)


def test_the_contrast_formula_matches_the_wcag_extremes() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#777777", "#777777") == pytest.approx(1.0)


@pytest.mark.parametrize("kind", KINDS)
def test_chip_text_has_4_5_to_1_contrast(kind: str) -> None:
    text, background = colours(kind)
    assert contrast(text, background) >= 4.5, (kind, text, background)


def test_every_kind_the_code_can_choose_has_a_rule() -> None:
    from jobfinder.web.run_view import STATUS_KIND, VACANCY_KIND

    used = set(STATUS_KIND.values()) | set(VACANCY_KIND.values()) | {"ok", "muted"}
    assert used <= set(KINDS)
    assert Path(WEB_DIR / "static" / "app.css").exists()
