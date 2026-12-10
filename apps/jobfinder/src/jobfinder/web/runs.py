"""Search runs: start, resume, list and show (spec #27, R1, R14, R16; AC53-AC60).

The web service only queues a run and starts the worker; it never browses. Logs carry run ids and
reason codes only (NFR-P6).
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from jobfinder.domain.runs import Run, RunStatus
from jobfinder.web.jobs import JobStarter, JobStartError
from jobfinder.web.pages import page
from jobfinder.web.run_view import RunView, run_row, run_view, status_view

log = logging.getLogger(__name__)

router = APIRouter()

LIST_LIMIT = 20


RECENT_LIMIT = 50


def active_runs(request: Request) -> dict[str, Run]:
    """The queued or running search run of each profile (at most one each)."""
    return active_by_profile(request.app.state.runs.list_recent(RECENT_LIMIT))


def active_by_profile(recent: list[Run]) -> dict[str, Run]:
    return {r.profile_id: r for r in recent if r.profile_id and r.active}


def last_by_profile(recent: list[Run]) -> dict[str, Run]:
    """The newest of the recent runs of each profile (`list_recent` is newest first). A profile
    whose last run is older than the recent ones has none here (spec #95, accepted)."""
    last: dict[str, Run] = {}
    for run in recent:
        if run.profile_id and run.profile_id not in last:
            last[run.profile_id] = run
    return last


def _start_worker(request: Request, run: Run) -> None:
    starter: JobStarter = request.app.state.job_starter
    runs = request.app.state.runs
    try:
        starter.start()
    except JobStartError as exc:
        log.warning("could not start the worker: %s", exc)
        runs.set_start_error(run.id)
    else:
        if run.start_error:
            runs.set_start_error(run.id, False)


def _view(request: Request, run: Run, tab: str | None = None) -> RunView:
    profile = request.app.state.profiles.get(run.profile_id) if run.profile_id else None
    vacancies = request.app.state.vacancies.by_run(run.id)
    dossiers = request.app.state.dossiers.by_run(run.id)
    resumes = request.app.state.resumes.by_run(run.id)
    return run_view(run, profile.name if profile else None, vacancies, dossiers, resumes, tab)


@router.post("/profiles/{profile_id}/runs")
def run_now(request: Request, profile_id: str) -> Response:
    profile = request.app.state.profiles.get(profile_id)
    if profile is None:
        return Response("Profile not found.", status_code=404)
    if not profile.requirements.positions:
        return Response("The profile has no position to search for.", status_code=400)
    run, created = request.app.state.runs.create_search_run(
        profile_id, datetime.now(UTC), remember_seen=profile.remember_seen
    )
    if created or run.status == RunStatus.QUEUED:
        _start_worker(request, run)  # a queued run left waiting is started again (R1)
    return RedirectResponse(f"/runs/{run.id}", status_code=303)


@router.post("/runs/{run_id}/resume")
def resume(request: Request, run_id: str) -> Response:
    runs = request.app.state.runs
    if runs.get(run_id) is None:
        return Response("Run not found.", status_code=404)
    if runs.resume(run_id, datetime.now(UTC)):
        run = runs.get(run_id)
        if run is not None:
            _start_worker(request, run)
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.get("/runs", response_class=HTMLResponse)
def run_list(request: Request) -> HTMLResponse:
    runs = request.app.state.runs.list_recent(LIST_LIMIT)
    names = {p.id: p.name for p in request.app.state.profiles.list()}
    rows = [run_row(r, names.get(r.profile_id or "")) for r in runs]
    context = {
        "running": [r for r in rows if r.active],  # waiting or running: on top, not repeated
        "runs": [r for r in rows if not r.active],
        "any": bool(rows),
    }
    return page(request, "runs.html", "runs", context)


def _found(request: Request, run_id: str, tab: str | None) -> tuple[Run, RunView] | None:
    run = request.app.state.runs.get(run_id)
    if run is None or run.profile_id is None:
        return None
    return run, _view(request, run, tab)


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def show_run(request: Request, run_id: str, tab: str | None = None) -> Response:
    found = _found(request, run_id, tab)
    if found is None:
        return Response("Run not found.", status_code=404)
    run, view = found
    return page(request, "run.html", "runs", {"run": view, "profile_id": run.profile_id})


@router.get("/runs/{run_id}/status", response_class=HTMLResponse)
def run_status(request: Request, run_id: str) -> Response:
    """The part of the run page that is polled: status, headline, counts. Once the run is no
    longer active the response tells the page to fetch the vacancy list one last time."""
    run = request.app.state.runs.get(run_id)  # the run alone: no vacancy, dossier or resume read
    if run is None or run.profile_id is None:
        return Response("Run not found.", status_code=404)
    view = status_view(run)
    response = request.app.state.templates.TemplateResponse(
        request, "_run_status.html", {"run": view, "profile_id": run.profile_id, "oob": True}
    )
    if "hx-request" in request.headers and not view.active:
        response.headers["HX-Trigger"] = "run-finished"
    return response


@router.get("/runs/{run_id}/vacancies", response_class=HTMLResponse)
def run_vacancies(request: Request, run_id: str, tab: str | None = None) -> Response:
    found = _found(request, run_id, tab)
    if found is None:
        return Response("Run not found.", status_code=404)
    _, view = found
    return request.app.state.templates.TemplateResponse(
        request, "_run_vacancies.html", {"run": view}
    )
