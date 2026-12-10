"""Status chips: a dot plus text, the kind decided in code (spec #95: AC3)."""

import pytest
from jinja2 import Environment, FileSystemLoader

from jobfinder.domain.runs import RunStatus
from jobfinder.domain.vacancies import VacancyStatus
from jobfinder.web.pages import WEB_DIR
from jobfinder.web.run_view import STATUS_KIND, STATUS_TEXT, VACANCY_KIND


def test_ac3_every_status_has_a_kind() -> None:
    assert set(STATUS_KIND) == set(RunStatus) == set(STATUS_TEXT)
    assert set(VACANCY_KIND) == set(VacancyStatus)


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (RunStatus.COMPLETED, "ok"),
        (RunStatus.BLOCKED, "warn"),
        (RunStatus.STOPPED, "warn"),
        (RunStatus.FAILED, "bad"),
        (RunStatus.RUNNING, "info"),
        (RunStatus.QUEUED, "info"),
    ],
)
def test_ac3_run_status_colours(status: RunStatus, kind: str) -> None:
    assert STATUS_KIND[status] == kind


def test_ac3_vacancy_status_colours() -> None:
    assert VACANCY_KIND[VacancyStatus.MATCHED] == "ok"
    assert VACANCY_KIND[VacancyStatus.SKIPPED_BY_FILTER] == "muted"
    assert VACANCY_KIND[VacancyStatus.FAILED] == "bad"
    assert VACANCY_KIND[VacancyStatus.FOUND] == "muted"


def test_ac3_the_macro_renders_a_dot_and_the_text() -> None:
    env = Environment(loader=FileSystemLoader(WEB_DIR / "templates"), autoescape=True)
    html = env.from_string(
        '{% from "_macros.html" import chip %}{{ chip("ok", "Completed") }}'
    ).render()
    assert 'class="chip chip-ok"' in html
    assert 'class="dot" aria-hidden="true"' in html
    assert "Completed" in html
