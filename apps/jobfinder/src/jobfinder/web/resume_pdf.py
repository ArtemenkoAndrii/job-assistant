"""The resume PDF download (spec #30, R1, R8, R9; AC12-AC14, AC17).

A `GET` behind the same sign-in as every route. The file name holds personal data: it goes only
into `Content-Disposition`, never into the URL or a log. Logs carry ids and the exception type.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from jobfinder.pdf.availability import pdf_available
from jobfinder.pdf.filename import content_disposition, download_name
from jobfinder.pdf.resume_pdf import render_resume_pdf

log = logging.getLogger(__name__)

router = APIRouter()


def _not_found() -> Response:
    return PlainTextResponse("Not found.", status_code=404)


@router.get("/runs/{run_id}/vacancies/{vacancy_id}/resume.pdf")
def resume_pdf(request: Request, run_id: str, vacancy_id: str) -> Response:
    vacancy = next(
        (v for v in request.app.state.vacancies.by_run(run_id) if v.id == vacancy_id), None
    )
    if vacancy is None or vacancy.run_id != run_id:
        return _not_found()
    stored = request.app.state.resumes.by_vacancy(run_id, vacancy_id)
    if not pdf_available(vacancy, stored, datetime.now(UTC)) or stored is None:
        return _not_found()
    try:
        data = render_resume_pdf(stored)
    except Exception as error:
        log.error(
            "resume pdf failed run=%s vacancy=%s error=%s", run_id, vacancy_id, type(error).__name__
        )
        return PlainTextResponse("The PDF could not be made. Try again.", status_code=500)
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": content_disposition(download_name(stored, vacancy.company)),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
