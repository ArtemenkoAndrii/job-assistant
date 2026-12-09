"""FastAPI application. Entry point: `uvicorn jobfinder.web.app:app`.

Every route except `/health` sits on the protected router: Origin check, then IAP token and owner
check (ADR-0008, ADR-0013). A new route is protected by default.
"""

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from jobfinder import __version__
from jobfinder.config import Settings, check_startup, get_settings
from jobfinder.llm.gateway import LlmGateway
from jobfinder.storage.dossiers_repo import (
    DossierRepository,
    FirestoreDossierRepository,
    InMemoryDossierRepository,
)
from jobfinder.storage.file_store import CloudStorageFileStore, FileStore, InMemoryFileStore
from jobfinder.storage.ledger import FirestoreCostLedger, InMemoryCostLedger
from jobfinder.storage.profiles_repo import (
    FirestoreProfileRepository,
    InMemoryProfileRepository,
    ProfileRepository,
)
from jobfinder.storage.resumes_repo import (
    FirestoreResumeRepository,
    InMemoryResumeRepository,
    ResumeRepository,
)
from jobfinder.storage.runs_repo import FirestoreRunRepository, InMemoryRunRepository, RunRepository
from jobfinder.storage.secret_reader import InMemorySecretReader, SecretManagerReader
from jobfinder.storage.settings_repo import (
    FirestoreSettingsRepository,
    InMemorySettingsRepository,
    SettingsRepository,
)
from jobfinder.storage.vacancies_repo import (
    FirestoreVacancyRepository,
    InMemoryVacancyRepository,
    VacancyRepository,
)
from jobfinder.web.auth import Identity, KeyProvider, ensure_owner_record, require_owner
from jobfinder.web.checks import router as checks_router
from jobfinder.web.csrf import check_origin
from jobfinder.web.jobs import CloudRunJobStarter, JobStarter, NoopJobStarter
from jobfinder.web.pages import TEMPLATES, WEB_DIR
from jobfinder.web.profiles import router as profiles_router
from jobfinder.web.resume_pdf import router as resume_pdf_router
from jobfinder.web.runs import router as runs_router
from jobfinder.web.settings_routes import router as settings_router
from jobfinder.web.uploads import BodyLimitMiddleware, NoStoreMiddleware

STYLESHEET = WEB_DIR / "static" / "app.css"
HTMX = WEB_DIR / "static" / "htmx.min.js"


def authenticate(request: Request) -> Identity:
    identity = require_owner(request)
    ensure_owner_record(request, identity)
    return identity


def _build_gateway(settings: Settings) -> LlmGateway:
    """Production reads the key from Secret Manager and keeps the ledger in Firestore; `dev` has
    no key, so a preview there ends in the "try again" error instead of calling the provider."""
    if settings.is_dev:
        return LlmGateway(
            InMemoryCostLedger(), InMemorySecretReader(), settings.llm_monthly_cap_usd
        )
    return LlmGateway(
        FirestoreCostLedger(),
        SecretManagerReader(settings.project_number),
        settings.llm_monthly_cap_usd,
    )


def create_app(
    settings: Settings | None = None,
    key_provider: KeyProvider | None = None,
    settings_repo: SettingsRepository | None = None,
    runs_repo: RunRepository | None = None,
    job_starter: JobStarter | None = None,
    profiles: ProfileRepository | None = None,
    files: FileStore | None = None,
    gateway: LlmGateway | None = None,
    vacancies_repo: VacancyRepository | None = None,
    dossiers_repo: DossierRepository | None = None,
    resumes_repo: ResumeRepository | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    check_startup(settings)

    app = FastAPI(
        title="Job Finder", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.settings = settings
    app.state.keys = key_provider or KeyProvider()
    app.state.settings_repo = settings_repo or (
        InMemorySettingsRepository() if settings.is_dev else FirestoreSettingsRepository()
    )
    app.state.runs = runs_repo or (
        InMemoryRunRepository() if settings.is_dev else FirestoreRunRepository()
    )
    app.state.vacancies = vacancies_repo or (
        InMemoryVacancyRepository() if settings.is_dev else FirestoreVacancyRepository()
    )
    app.state.dossiers = dossiers_repo or (
        InMemoryDossierRepository() if settings.is_dev else FirestoreDossierRepository()
    )
    app.state.resumes = resumes_repo or (
        InMemoryResumeRepository() if settings.is_dev else FirestoreResumeRepository()
    )
    app.state.job_starter = job_starter or (
        NoopJobStarter()
        if settings.is_dev
        else CloudRunJobStarter(settings.project_number, settings.region)
    )
    app.state.profiles = profiles or (
        InMemoryProfileRepository() if settings.is_dev else FirestoreProfileRepository()
    )
    app.state.files = files or (
        InMemoryFileStore() if settings.is_dev else CloudStorageFileStore(settings.files_bucket)
    )
    app.state.gateway = gateway or _build_gateway(settings)
    app.state.templates = TEMPLATES
    app.state.owner_ready = False
    app.add_middleware(NoStoreMiddleware)
    app.add_middleware(BodyLimitMiddleware)

    @app.exception_handler(StarletteHTTPException)
    async def refusal_page(request: Request, exc: StarletteHTTPException) -> Response:
        if exc.status_code in (401, 403):
            return TEMPLATES.TemplateResponse(
                request, "error.html", {"status": exc.status_code}, status_code=exc.status_code
            )
        return await http_exception_handler(request, exc)

    # Not /healthz: Cloud Run reserves paths ending in "z" (Cloud Run known issues).
    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness check for the hosting platform. Carries no data."""
        return {"status": "ok", "version": __version__}

    protected = APIRouter(dependencies=[Depends(check_origin), Depends(authenticate)])

    @protected.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/profiles", status_code=302)

    # The stylesheet is served by the app, so it is behind the same checks as the pages.
    @protected.get("/static/app.css", include_in_schema=False)
    def stylesheet() -> FileResponse:
        return FileResponse(STYLESHEET, media_type="text/css")

    @protected.get("/static/htmx.min.js", include_in_schema=False)
    def htmx_script() -> FileResponse:
        return FileResponse(HTMX, media_type="text/javascript")

    protected.include_router(profiles_router)
    protected.include_router(runs_router)
    protected.include_router(resume_pdf_router)
    protected.include_router(settings_router)
    protected.include_router(checks_router)
    app.include_router(protected)
    return app


app = create_app()
