"""Resume a blocked run (spec #27: AC39, AC40) and the run repository around it."""

from datetime import timedelta

from jobfinder.browser.gateway import BrowserGateway
from jobfinder.domain.runs import RunStatus
from jobfinder.domain.vacancies import VacancyStatus
from jobfinder.storage.page_loads import InMemoryPageLoadCounter
from tests.unit.linkedin_fakes import FakeLinkedIn
from tests.unit.test_search_run import (
    NOW,
    BlockingLinkedIn,
    cards,
    setup,
)
from tests.unit.test_search_run import tailoring as tailoring  # autouse: fakes the resume steps


def reopened(s: object, fake: FakeLinkedIn) -> None:
    """A new browser for the same run, as a new worker execution has."""
    s.deps.browser = BrowserGateway(  # type: ignore[attr-defined]
        fake,
        InMemoryPageLoadCounter(),
        sleep=lambda _s: None,
        uniform=lambda a, _b: a,
        clock=lambda: NOW,
        redact_values=(),
    )


def test_ac39_a_resumed_run_continues_with_the_same_id_and_never_exceeds_the_limits() -> None:
    pages = [cards(*[f"A{i}" for i in range(14)]), cards(*[f"B{i}" for i in range(14)])]
    s = setup(pages, fake=BlockingLinkedIn(pages, block_on_click=11))
    first = s.go()
    assert first.status == RunStatus.BLOCKED
    s.deps.runs.finish(s.run.id, first.status, NOW, reason=first.reason)
    before = s.deps.runs.get(s.run.id)
    assert before is not None and before.counters["attempts"] == 10
    opened_before = {t for t, v in s.vacancies.items() if v.status == VacancyStatus.MATCHED}
    assert len(opened_before) == 10

    assert s.deps.runs.resume(s.run.id, NOW)
    resumed = s.deps.runs.get(s.run.id)
    assert resumed is not None and resumed.id == s.run.id and resumed.status == RunStatus.QUEUED
    s.deps.runs.mark_running(s.run.id, NOW)
    fake = FakeLinkedIn(pages)
    reopened(s, fake)
    second = s.go_resumed()
    assert second.status == RunStatus.COMPLETED

    final = s.deps.runs.get(s.run.id)
    assert final is not None
    assert final.counters["pages_read"] == 2  # page 1 was not read again, page 2 once
    assert final.counters["attempts"] == 25  # 10 before, 15 after: the total is the limit
    assert len(fake.clicks) == 15  # the 10 opened before were not opened again
    assert (
        len(
            opened_before & {t for t in s.vacancies if s.vacancies[t].status == VacancyStatus.FOUND}
        )
        == 0
    )
    starts = [u.split("start=")[1].split("&")[0] for u in fake.navigations]
    assert starts[0] == "0"  # the found vacancies are opened first, from their own page
    assert starts.count("25") == 1 and len(starts) == 2
    states = [v.status for v in s.vacancies.values()]
    assert states.count(VacancyStatus.MATCHED) == 25
    assert states.count(VacancyStatus.FOUND) == 3  # the 28 cards stop at the limit of 25


def test_ac40_only_a_blocked_run_can_be_resumed() -> None:
    s = setup([cards("A")])
    runs = s.deps.runs
    assert not runs.resume(s.run.id, NOW)  # queued
    runs.mark_running(s.run.id, NOW)
    assert not runs.resume(s.run.id, NOW)  # running
    runs.finish(s.run.id, RunStatus.COMPLETED, NOW)
    assert not runs.resume(s.run.id, NOW)  # completed
    runs.finish(s.run.id, RunStatus.FAILED, NOW)
    assert not runs.resume(s.run.id, NOW)  # failed
    runs.finish(s.run.id, RunStatus.STOPPED, NOW)
    assert not runs.resume(s.run.id, NOW)  # stopped
    assert runs.get(s.run.id).status == RunStatus.STOPPED  # type: ignore[union-attr]
    assert not runs.resume("missing", NOW)


def test_ac40_a_deleted_profiles_run_cannot_be_resumed_and_nothing_changes() -> None:
    s = setup([cards("A")])
    s.deps.runs.finish(s.run.id, RunStatus.BLOCKED, NOW)
    s.deps.runs.delete_for_profile("p1")
    assert not s.deps.runs.resume(s.run.id, NOW)
    assert s.deps.runs.get(s.run.id) is None


def test_a_blocked_run_is_not_resumed_while_its_profile_has_another_active_run() -> None:
    s = setup([cards("A")])
    s.deps.runs.finish(s.run.id, RunStatus.BLOCKED, NOW)
    other, created = s.deps.runs.create_search_run(
        "p1", NOW + timedelta(minutes=1), remember_seen=True
    )
    assert created and other.id != s.run.id
    assert not s.deps.runs.resume(s.run.id, NOW)


def test_a_card_that_moved_away_since_the_block_stays_found_for_the_next_run() -> None:
    pages = [cards("A", "B", "C", "D")]
    s = setup(pages, fake=BlockingLinkedIn(pages, block_on_click=3))
    first = s.go()
    assert first.status == RunStatus.BLOCKED
    s.deps.runs.finish(s.run.id, first.status, NOW, reason=first.reason)
    assert s.deps.runs.resume(s.run.id, NOW)
    s.deps.runs.mark_running(s.run.id, NOW)
    reopened(s, FakeLinkedIn([cards("A", "B", "D")]))  # C is gone from the list
    assert s.go_resumed().status == RunStatus.COMPLETED
    assert (s.vacancies["C"].status, s.vacancies["C"].reason) == (
        VacancyStatus.FOUND,
        "not_found_on_resume",
    )
    assert s.vacancies["D"].status == VacancyStatus.MATCHED
    final = s.deps.runs.get(s.run.id)
    assert final is not None and final.counters["failed"] == 0 and final.counters["not_opened"] == 1
