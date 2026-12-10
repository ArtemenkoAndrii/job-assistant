"""Profiles pages: list, create with a preview, activate, delete (spec #26, R1-R8; AC23-AC44).

The files are posted twice, once to preview and once to save (decision F4), so nothing is staged.
The preview carries the extracted fields and a digest of each file's text in a hidden field; a
save is accepted only if the files it comes with still have those digests. Logs carry ids, counts
and reason codes only, never file text or extracted values (NFR-P6).
"""

import asyncio
import hashlib
import logging
import uuid
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, ValidationError

from jobfinder.domain.files import (
    MAX_BYTES,
    MAX_CHARS,
    MAX_PDF_PAGES,
    Reason,
    UploadRejected,
    read_upload,
)
from jobfinder.domain.profiles import (
    MAX_NAME_LENGTH,
    MAX_PROFILES,
    Profile,
    RequirementsFields,
    ResumeFields,
    validate_name,
)
from jobfinder.llm.extraction import ExtractionError, extract_both
from jobfinder.storage.profiles_repo import ProfileLimitReached
from jobfinder.web import localtime
from jobfinder.web.pages import page
from jobfinder.web.preview_view import NOT_FOUND, NOT_MENTIONED, requirement_rows, resume_rows
from jobfinder.web.run_view import STATUS_KIND, STATUS_TEXT
from jobfinder.web.runs import RECENT_LIMIT, active_by_profile, last_by_profile

log = logging.getLogger(__name__)

router = APIRouter()

MAX_PAYLOAD_CHARS = 200_000
NO_POSITION = (
    "No position was found in your requirements file. "
    "Upload a file that names at least one position."
)
LIMIT_TEXT = f"You have reached the maximum of {MAX_PROFILES} profiles. Delete one to add another."
REASON_TEXT = {
    Reason.UNSUPPORTED_FORMAT: "Use a PDF, TXT or Markdown (.md) file.",
    Reason.CONTENT_MISMATCH: "The content does not match the file type.",
    Reason.UNREADABLE: "The file could not be read.",
    Reason.EMPTY: "The file is empty.",
    Reason.NO_TEXT: "No text could be read from the file. Scanned pages are not supported.",
    Reason.TOO_LARGE: f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.",
    Reason.TOO_LONG: (
        f"The file is too long (more than {MAX_CHARS:,} characters or {MAX_PDF_PAGES} PDF pages)."
    ),
}
EXTRACTION_TEXT = {
    "budget": "Previews are unavailable until next month.",
    "too_long": REASON_TEXT[Reason.TOO_LONG],
}
RETRY_TEXT = "The preview could not be made. Try again."
SAVE_FAILED = "The profile could not be saved. Try again."
PREVIEW_FIRST = "Preview your files before saving."
STALE_PREVIEW = "The files changed after the preview. Preview again before saving."
FILE_LABELS = {"resume": "Resume", "requirements": "Requirements"}


class Payload(BaseModel):
    """What the preview hands to the save form (the owner's own data, validated again)."""

    model_config = ConfigDict(extra="forbid")

    resume: ResumeFields
    requirements: RequirementsFields
    resume_sha256: str
    requirements_sha256: str


class Checked(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    filename: str
    data: bytes
    text: str
    extension: str

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


async def _check(upload: UploadFile | None) -> Checked | Reason | str:
    """The checked file, or the `Reason` it was refused for, or `"missing"`."""
    if upload is None or not upload.filename:
        return "missing"
    data = await upload.read()
    name = upload.filename
    try:
        text = await asyncio.to_thread(read_upload, name, data)
    except UploadRejected as exc:
        return exc.reason
    return Checked(
        filename=PurePath(name).name, data=data, text=text, extension=PurePath(name).suffix.lower()
    )


def _error_text(outcome: Reason | str) -> str:
    return "Choose a file." if outcome == "missing" else REASON_TEXT[Reason(outcome)]


async def _read_files(
    resume: UploadFile | None, requirements: UploadFile | None
) -> tuple[dict[str, Checked], dict[str, str]]:
    ok: dict[str, Checked] = {}
    errors: dict[str, str] = {}
    for key, upload in (("resume", resume), ("requirements", requirements)):
        outcome = await _check(upload)
        if isinstance(outcome, Checked):
            ok[key] = outcome
        else:
            name = upload.filename if upload is not None and upload.filename else ""
            prefix = f"{PurePath(name).name}: " if name else ""
            errors[key] = prefix + _error_text(outcome)
    return ok, errors


def _is_full(request: Request) -> bool:
    return len(request.app.state.profiles.list()) >= MAX_PROFILES


def _form_page(
    request: Request,
    name: str = "",
    errors: dict[str, str] | None = None,
    status_code: int = 200,
    remember_seen: bool = True,
) -> HTMLResponse:
    context = {
        "name": name,
        "remember_seen": remember_seen,
        "errors": errors or {},
        "max_name": MAX_NAME_LENGTH,
        "max_mb": MAX_BYTES // (1024 * 1024),
    }
    return page(request, "profile_new.html", "profiles", context, status_code=status_code)


def _fragment(request: Request, context: dict[str, object]) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, "_preview.html", context)


WORK_MODE_TEXT = {"remote": "Remote", "hybrid": "Hybrid", "on_site": "On-site"}
SHOWN_ITEMS = 3


def _listed(items: list[str]) -> str:
    shown = ", ".join(items[:SHOWN_ITEMS])
    more = len(items) - SHOWN_ITEMS
    return f"{shown} +{more} more" if more > 0 else shown


def criteria(requirements: RequirementsFields) -> list[str]:
    """The key criteria of a profile for its card: positions, work mode, locations, minimum pay.
    What the profile does not state is left out."""
    parts = []
    if requirements.positions:
        parts.append(_listed(list(requirements.positions)))
    if requirements.work_mode:
        parts.append(
            ", ".join(WORK_MODE_TEXT.get(m.value, m.value) for m in requirements.work_mode)
        )
    if requirements.locations:
        parts.append(_listed(list(requirements.locations)))
    salary = requirements.salary
    if salary.min is not None:
        unit = f" {salary.currency}" if salary.currency else ""
        period = f" per {salary.period.value}" if salary.period else ""
        parts.append(f"from {salary.min:,}{unit}{period}")
    return parts


@router.get("/profiles", response_class=HTMLResponse)
async def profiles_page(request: Request) -> HTMLResponse:
    found = await asyncio.to_thread(request.app.state.profiles.list)
    recent = await asyncio.to_thread(request.app.state.runs.list_recent, RECENT_LIMIT)
    last = {
        pid: {
            "id": run.id,
            "when": localtime.short(run.created_at),
            "status": STATUS_TEXT[run.status],
            "kind": STATUS_KIND[run.status],
            "matched": run.counters.get("matched", 0),
        }
        for pid, run in last_by_profile(recent).items()
    }
    context = {
        "profiles": found,
        "full": len(found) >= MAX_PROFILES,
        "max_profiles": MAX_PROFILES,
        "active": {pid: r.id for pid, r in active_by_profile(recent).items()},
        "last": last,
        "criteria": {p.id: criteria(p.requirements) for p in found},
    }
    return page(request, "profiles.html", "profiles", context)


@router.get("/profiles/new", response_class=HTMLResponse)
async def new_profile(request: Request) -> Response:
    if await asyncio.to_thread(_is_full, request):
        return RedirectResponse("/profiles", status_code=303)
    return _form_page(request)


@router.get("/profiles/preview/clear", response_class=HTMLResponse)
def clear_preview() -> HTMLResponse:
    """A changed file input empties the preview, so what is saved belongs to the files shown."""
    return HTMLResponse("")


@router.post("/profiles/preview", response_class=HTMLResponse)
async def preview(
    request: Request,
    resume: Annotated[UploadFile | None, File()] = None,
    requirements: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse:
    if await asyncio.to_thread(_is_full, request):
        return _fragment(request, {"message": LIMIT_TEXT})
    ok, errors = await _read_files(resume, requirements)
    if errors:
        log.info("profile preview refused files=%s", sorted(errors))
        return _fragment(request, {"file_errors": errors, "labels": FILE_LABELS})
    try:
        fields = await extract_both(
            request.app.state.gateway, ok["resume"].text, ok["requirements"].text
        )
    except ExtractionError as exc:
        log.info("profile preview failed reason=%s", exc.reason)
        return _fragment(
            request,
            {
                "message": EXTRACTION_TEXT.get(exc.reason, RETRY_TEXT),
                "retry": exc.reason != "budget",
            },
        )
    resume_fields, requirement_fields = fields
    payload = Payload(
        resume=resume_fields,
        requirements=requirement_fields,
        resume_sha256=ok["resume"].digest,
        requirements_sha256=ok["requirements"].digest,
    )
    has_position = bool(requirement_fields.positions)
    log.info("profile preview made positions=%d", len(requirement_fields.positions))
    return _fragment(
        request,
        {
            "resume_rows": resume_rows(resume_fields),
            "requirement_rows": requirement_rows(requirement_fields),
            "payload": payload.model_dump_json(),
            "can_save": has_position,
            "no_position": NO_POSITION,
            "not_found": NOT_FOUND,
            "not_mentioned": NOT_MENTIONED,
        },
    )


@router.post("/profiles", response_class=HTMLResponse)
async def create_profile(
    request: Request,
    name: str = Form(""),
    fields: str = Form(""),
    remember_seen: str = Form(""),
    resume: Annotated[UploadFile | None, File()] = None,
    requirements: Annotated[UploadFile | None, File()] = None,
) -> Response:
    keep = bool(remember_seen)  # an unchecked box is not sent
    if await asyncio.to_thread(_is_full, request):
        return _form_page(request, name, {"form": LIMIT_TEXT}, status_code=409, remember_seen=keep)

    errors: dict[str, str] = {}
    try:
        clean_name = validate_name(name)
    except ValueError as exc:
        clean_name = ""
        errors["name"] = (
            "Enter a name for the profile."
            if str(exc) == "empty"
            else f"The name can have at most {MAX_NAME_LENGTH} characters."
        )
    ok, file_errors = await _read_files(resume, requirements)
    errors.update(file_errors)
    if errors:
        return _form_page(request, name, errors, status_code=400, remember_seen=keep)

    try:
        if len(fields) > MAX_PAYLOAD_CHARS:
            raise ValueError
        payload = Payload.model_validate_json(fields)
    except ValueError, ValidationError:
        return _form_page(
            request, name, {"form": PREVIEW_FIRST}, status_code=400, remember_seen=keep
        )
    if (
        payload.resume_sha256 != ok["resume"].digest
        or payload.requirements_sha256 != ok["requirements"].digest
    ):
        return _form_page(
            request, name, {"form": STALE_PREVIEW}, status_code=400, remember_seen=keep
        )
    if not payload.requirements.positions:
        return _form_page(request, name, {"form": NO_POSITION}, status_code=400, remember_seen=keep)

    profile_id = uuid.uuid4().hex
    resume_path = f"profiles/{profile_id}/resume{ok['resume'].extension}"
    requirements_path = f"profiles/{profile_id}/requirements{ok['requirements'].extension}"
    stored: list[str] = []
    files = request.app.state.files
    try:
        for path, checked in ((resume_path, ok["resume"]), (requirements_path, ok["requirements"])):
            await asyncio.to_thread(files.put, path, checked.data)
            stored.append(path)
        await asyncio.to_thread(
            request.app.state.profiles.create,
            Profile(
                id=profile_id,
                name=clean_name,
                active=False,
                remember_seen=keep,
                created_at=datetime.now(UTC),
                resume_path=resume_path,
                requirements_path=requirements_path,
                resume=payload.resume,
                requirements=payload.requirements,
            ),
        )
    except Exception as exc:
        for path in stored:
            try:
                await asyncio.to_thread(files.delete, path)
            except Exception:
                log.warning("profile cleanup failed id=%s", profile_id)
        limit = isinstance(exc, ProfileLimitReached)
        log.warning("profile save failed id=%s reason=%s", profile_id, type(exc).__name__)
        return _form_page(
            request,
            name,
            {"form": LIMIT_TEXT if limit else SAVE_FAILED},
            status_code=409 if limit else 500,
            remember_seen=keep,
        )
    log.info("profile saved id=%s", profile_id)
    return RedirectResponse("/profiles", status_code=303)


def _set_active(request: Request, profile_id: str, active: bool) -> Response:
    if not request.app.state.profiles.set_active(profile_id, active):
        return Response("Profile not found.", status_code=404)
    return RedirectResponse("/profiles", status_code=303)


@router.post("/profiles/{profile_id}/activate")
def activate(request: Request, profile_id: str) -> Response:
    return _set_active(request, profile_id, True)


@router.post("/profiles/{profile_id}/deactivate")
def deactivate(request: Request, profile_id: str) -> Response:
    return _set_active(request, profile_id, False)


def _delete_page(request: Request, profile: Profile, error: str | None = None) -> HTMLResponse:
    return page(
        request,
        "profile_delete.html",
        "profiles",
        {"profile": profile, "error": error},
        status_code=500 if error else 200,
    )


@router.get("/profiles/{profile_id}/delete", response_class=HTMLResponse)
def delete_confirmation(request: Request, profile_id: str) -> Response:
    profile = request.app.state.profiles.get(profile_id)
    if profile is None:
        return Response("Profile not found.", status_code=404)
    return _delete_page(request, profile)


@router.post("/profiles/{profile_id}/delete")
def delete_profile(request: Request, profile_id: str) -> Response:
    profiles = request.app.state.profiles
    profile = profiles.get(profile_id)
    if profile is None:
        return Response("Profile not found.", status_code=404)
    try:
        # Runs first: a running run stops at its next step when its document is gone (R17).
        request.app.state.runs.delete_for_profile(profile_id)
        request.app.state.vacancies.delete_for_profile(profile_id)
        request.app.state.dossiers.delete_for_profile(profile_id)
        request.app.state.resumes.delete_for_profile(profile_id)
        for path in (profile.resume_path, profile.requirements_path):
            request.app.state.files.delete(path)
    except Exception as exc:
        log.warning("profile delete failed id=%s reason=%s", profile_id, type(exc).__name__)
        return _delete_page(request, profile, "The files could not be deleted. Try again.")
    profiles.delete(profile_id)
    log.info("profile deleted id=%s", profile_id)
    return RedirectResponse("/profiles", status_code=303)


@router.post("/profiles/{profile_id}/remember-seen")
def set_remember_seen(request: Request, profile_id: str, value: str = Form("")) -> Response:
    if value not in ("on", "off"):
        return Response("The value must be on or off.", status_code=400)
    if not request.app.state.profiles.set_remember_seen(profile_id, value == "on"):
        return Response("Profile not found.", status_code=404)
    return RedirectResponse("/profiles", status_code=303)
