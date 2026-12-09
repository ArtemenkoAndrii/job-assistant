"""Blocked and stopped search runs (spec #27: AC35 to AC38)."""

import json
from pathlib import Path
from typing import Any

import pytest

from jobfinder.browser.mcp_session import McpAuthError, McpUnreachableError, ToolResult
from jobfinder.domain.runs import Reason, RunStatus
from jobfinder.domain.vacancies import VacancyStatus
from jobfinder.evals.dataset import stop_reason
from jobfinder.storage.page_loads import InMemoryPageLoadCounter
from tests.unit.linkedin_fakes import FakeCard, FakeLinkedIn, fake_answers
from tests.unit.test_search_run import NOW, cards, setup

PAGES = Path(__file__).resolve().parents[4] / "evals" / "synthetic" / "pages"
STOP_PAGES = sorted(p for p in PAGES.glob("stop-*.json") if stop_reason(p.name))


class StopAt(FakeLinkedIn):
    """Answers with a recorded stop page from the Nth call of `tool` on."""

    def __init__(self, pages: list[list[FakeCard]], tool: str, nth: int, page: str) -> None:
        super().__init__(pages)
        self._tool, self._nth, self._stop_page = tool, nth, page
        self._seen = 0

    def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        result = super().call_tool(name, arguments)
        if name == self._tool:
            self._seen += 1
        if self._seen >= self._nth:  # from the Nth call on, the browser shows the stop page
            return ToolResult(json.loads((PAGES / self._stop_page).read_text())["snapshot"])
        return result


def test_there_are_stop_pages_for_each_kind() -> None:
    reasons = {stop_reason(p.name) for p in STOP_PAGES}
    assert {"login_wall", "challenge", "empty_snapshot"} <= reasons


@pytest.mark.parametrize("page", STOP_PAGES, ids=lambda p: p.name)
def test_ac35_a_stop_page_during_the_search_blocks_the_run_with_no_further_call(page: Path) -> None:
    pages = [cards("A", "B")]
    s = setup(pages, fake=StopAt(pages, "browser_snapshot", 1, page.name))
    result = s.go()
    assert (result.status, result.reason.value) == (RunStatus.BLOCKED, stop_reason(page.name))
    assert s.fake.clicks == [] and len(s.fake.navigations) == 1


@pytest.mark.parametrize("page", STOP_PAGES, ids=lambda p: p.name)
def test_ac35_a_stop_page_during_a_vacancy_blocks_the_run_and_leaves_the_rest_found(
    page: Path,
) -> None:
    pages = [cards("A", "B", "C")]
    s = setup(pages, fake=StopAt(pages, "browser_click", 2, page.name))
    result = s.go()
    assert (result.status, result.reason.value) == (RunStatus.BLOCKED, stop_reason(page.name))
    assert len(s.fake.clicks) == 2  # no browser call after the stop
    assert s.vacancies["A"].status == VacancyStatus.MATCHED  # what was stored stays
    for title in ("B", "C"):
        assert (s.vacancies[title].status, s.vacancies[title].reason) == (
            VacancyStatus.FOUND,
            "blocked",
        )


@pytest.mark.parametrize(
    ("error", "reason"),
    [(McpUnreachableError("x"), Reason.A1_UNREACHABLE), (McpAuthError("x"), Reason.A1_AUTH)],
)
def test_ac36_a1_unreachable_or_refusing_the_token_blocks_the_run_with_one_call(
    error: Exception, reason: Reason
) -> None:
    class Down(FakeLinkedIn):
        def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
            self.calls.append((name, arguments))
            raise error

    pages = [cards("A")]
    fake = Down(pages)
    s = setup(pages, fake=fake)
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.BLOCKED, reason)
    assert len(fake.calls) == 1  # no retry loop


def test_a_tool_error_result_blocks_the_run_as_browser_tool_error() -> None:
    class Erroring(FakeLinkedIn):
        def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
            self.calls.append((name, arguments))
            return ToolResult("page text", is_error=True)

    pages = [cards("A")]
    fake = Erroring(pages)
    result = setup(pages, fake=fake).go()
    assert (result.status, result.reason) == (RunStatus.BLOCKED, Reason.BROWSER_TOOL_ERROR)
    assert len(fake.calls) == 1


def test_ac37_the_daily_limit_blocks_a_run_before_any_page_is_loaded() -> None:
    s = setup([cards("A")])
    counter = InMemoryPageLoadCounter()
    while counter.increment_if_below("linkedin", NOW):
        pass
    s.deps.browser._counter = counter  # pyright: ignore[reportPrivateUsage]
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.BLOCKED, Reason.DAILY_LIMIT)
    assert s.fake.calls == []


def test_ac38_a_budget_refusal_mid_run_stops_it_and_leaves_the_rest_found() -> None:
    pages = [cards("A", "B", "C")]
    base = fake_answers(pages)
    state: dict[str, Any] = {"vacancy_calls": 0}
    holder: dict[str, Any] = {}

    def answer(prompt: str) -> dict[str, Any]:
        if "About the job" in prompt:
            state["vacancy_calls"] += 1
        if prompt.startswith("<profile>") and not state.get("spent"):
            state["spent"] = True  # the budget is used up once the first vacancy was judged
            holder["ledger"].add("2026-12", "judge-fit", 0, 0, 10.0)
        return base(prompt)

    s = setup(pages, answer=answer)
    holder["ledger"] = s.ledger
    result = s.go()
    assert (result.status, result.reason) == (RunStatus.STOPPED, Reason.BUDGET)
    assert s.vacancies["A"].status == VacancyStatus.MATCHED
    for title in ("B", "C"):
        assert (s.vacancies[title].status, s.vacancies[title].reason) == (
            VacancyStatus.FOUND,
            "stopped",
        )
    assert len(s.fake.clicks) == 2  # B was opened, its extraction was refused, C never opened
    assert state["vacancy_calls"] == 1  # no further model call after the refusal
