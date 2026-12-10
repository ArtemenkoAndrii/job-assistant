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
from jobfinder.web.run_view import STATUS_KIND, STATUS_TEXT, RunView, run_view, when

log = logging.getLogger(__name__)

router = APIRouter()

LIST_LIMIT = 20


def active_runs(request: Request) -> dict[str, Run]:
    """The queued or running search run of each profile (at most one each)."""
    return {
        r.profile_id: r for r in request.app.state.runs.list_recent(50) if r.profile_id and r.active
    }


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


def _view(request: Request, run: Run) -> RunView:
    profile = request.app.state.profiles.get(run.profile_id) if run.profile_id else None
    vacancies = request.app.state.vacancies.by_run(run.id)
    dossiers = request.app.state.dossiers.by_run(run.id)
    resumes = request.app.state.resumes.by_run(run.id)
    return run_view(run, profile.name if profile else None, vacancies, dossiers, resumes)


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
    items = [
        {
            "id": r.id,
            "profile": names.get(r.profile_id or "", "Deleted profile"),
            "when": when(r.created_at),
            "status": STATUS_TEXT[r.status],
            "kind": STATUS_KIND[r.status],
        }
        for r in runs
    ]
    return page(request, "runs.html", "runs", {"runs": items})


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def show_run(request: Request, run_id: str) -> Response:
    run = request.app.state.runs.get(run_id)
    if run is None or run.profile_id is None:
        return Response("Run not found.", status_code=404)
    view = _view(request, run)
    if "hx-request" in request.headers:
        return request.app.state.templates.TemplateResponse(
            request, "_run_body.html", {"run": view, "profile_id": run.profile_id}
        )
    return page(request, "run.html", "runs", {"run": view, "profile_id": run.profile_id})
