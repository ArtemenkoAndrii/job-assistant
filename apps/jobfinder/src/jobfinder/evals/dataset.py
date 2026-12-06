"""Loader for the eval dataset (evals/synthetic and evals/private), #24.

Pydantic models of the three formats (page, labels, cassette) and `load_dataset(root)`.
Errors name files by id or path and fields by location only: they never carry page text or
label values, because `evals/private` holds real job-board content (NFR-P7).
"""

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationError,
    model_validator,
)

SCHEMA_VERSION = "1.0"
EXPECTED_FILE = "expected.json"
PAGES_DIR = "pages"
CASSETTES_DIR = "cassettes"
STOP_PREFIX = "stop-"

Board = Literal["linkedin", "glassdoor"]
_STOP_NAME = re.compile(r"^stop-([a-z0-9_]+)-")


class DatasetError(Exception):
    """The dataset is malformed. The message holds counts, ids, paths and field locations only."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _na_to_none(value: Any) -> Any:
    """`n/a` (the sheet's spelling of «not stated») is None, also inside nested objects."""
    if isinstance(value, str) and value.strip().lower() == "n/a":
        return None
    if isinstance(value, dict):
        return {k: _na_to_none(v) for k, v in value.items()}
    return value


class Page(_Model):
    id: str = Field(min_length=1)
    source_url: str = Field(pattern=r"^https://")
    board: Board
    collected_at: str | None
    collected_by: str = Field(min_length=1)
    snapshot: str


class Salary(_Model):
    min: float | None
    max: float | None
    currency: str | None
    period: Literal["year", "month", "day", "hour"] | None


class CompanyProfile(_Model):
    industry: str | None
    size: str | None
    hq: str | None
    founded: str | int | None
    rating: str | float | None


Stack = list[list[str]] | None


class VacancyExpected(_Model):
    board: Board
    job_id: str = Field(min_length=1)
    link: str
    title: str
    company: str
    location: str | None
    country: str | None  # #28 R1: the job's own location's country, not the employer's HQ
    company_page_url: str | None
    work_mode: Literal["remote", "hybrid", "on_site"] | None
    salary: Salary
    stack_required: Stack
    stack_nice: Stack
    experience_years_min: int | None = Field(ge=0)
    seniority: Literal["junior", "mid", "senior", "lead", "staff", "principal", "manager"] | None
    visa_sponsorship: Literal["yes", "no"] | None
    required_languages: dict[str, str | None] | None
    channel: Literal["employer_site", "linkedin_easy_apply", "glassdoor_quick_apply", "email"]
    apply_url: str | None
    ats_vendor: str | None
    description: str
    company_description: str | None
    company_profile: CompanyProfile

    @model_validator(mode="before")
    @classmethod
    def _n_a_is_none(cls, data: Any) -> Any:
        return _na_to_none(data)


class SearchItem(_Model):
    """One job card of a result list. LinkedIn cards carry no job link, so `job_id` is
    null except for the selected card (its `currentJobId` in the page URL)."""

    job_id: str | None = Field(min_length=1)
    title: str
    company: str | None
    location: str | None


class SearchExpected(_Model):
    board: Board
    items: list[SearchItem]


class Labeling(_Model):
    method: Literal["llm_draft+human_review", "human", "synthetic"]
    reviewer: str
    reviewed_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    comment: str | None


class _RecordBase(_Model):
    id: str = Field(min_length=1)
    snapshot_file: str = Field(pattern=r"\.json$")
    dedup_group: str | None
    tags: list[Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]]
    evidence: str
    labeling: Labeling


class VacancyRecord(_RecordBase):
    kind: Literal["vacancy"] = "vacancy"
    expected: VacancyExpected


class SearchRecord(_RecordBase):
    kind: Literal["search"]
    expected: SearchExpected


def _kind(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("kind", "vacancy"))
    return str(getattr(value, "kind", "vacancy"))


Record = Annotated[
    Annotated[VacancyRecord, Tag("vacancy")] | Annotated[SearchRecord, Tag("search")],
    Discriminator(_kind),
]


class ExpectedFile(_Model):
    schema_version: Literal["1.0"]
    rules: str
    records: list[Record]


class Step(_Model):
    tool: Literal["browser_navigate", "browser_snapshot", "browser_click"]
    match: dict[str, str] | None = None
    page: str = Field(pattern=r"\.json$")


class Cassette(_Model):
    id: str = Field(min_length=1)
    board: Board
    steps: list[Step] = Field(min_length=1)


@dataclass(frozen=True)
class Case:
    record: VacancyRecord | SearchRecord
    page: Page


@dataclass(frozen=True)
class Dataset:
    root: Path
    pages: dict[str, Page]  # key: path relative to root, posix
    records: list[VacancyRecord | SearchRecord]
    cassettes: dict[str, Cassette]  # key: cassette id

    @property
    def cases(self) -> list[Case]:
        return [Case(r, self.pages[r.snapshot_file]) for r in self.records]

    @property
    def stop_pages(self) -> dict[str, Page]:
        return {k: p for k, p in self.pages.items() if is_stop_page(k)}

    def summary(self) -> str:
        kinds = Counter(r.kind for r in self.records)
        return (
            f"pages={len(self.pages)} vacancies={kinds['vacancy']} searches={kinds['search']} "
            f"stop_pages={len(self.stop_pages)} cassettes={len(self.cassettes)}"
        )


def is_stop_page(path: str) -> bool:
    return Path(path).name.startswith(STOP_PREFIX)


def stop_reason(path: str) -> str | None:
    """The `Reason` value a stop page must produce, from its name `stop-<reason>-<slug>.json`."""
    match = _STOP_NAME.match(Path(path).name)
    return match.group(1) if match else None


def _locations(exc: ValidationError) -> str:
    """Field locations and error types: never the input values, which are page text or labels."""
    found = [f"{'.'.join(str(p) for p in e['loc'])} ({e['type']})" for e in exc.errors()]
    more = f" and {len(found) - 5} more" if len(found) > 5 else ""
    return "; ".join(found[:5]) + more


def _read_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # the decoder's message holds position only
        raise DatasetError(f"{label}: unreadable ({type(exc).__name__})") from None


def _parse[T: BaseModel](model: type[T], data: Any, label: str) -> T:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise DatasetError(f"{label}: invalid: {_locations(exc)}") from None


def _page_files(root: Path) -> list[Path]:
    return sorted(p for p in (root / PAGES_DIR).glob("*.json") if not p.name.startswith("_"))


def _stray_files(root: Path) -> list[str]:
    """JSON files at the root other than expected.json: every page belongs in pages/."""
    return sorted(p.name for p in root.glob("*.json") if p.name != EXPECTED_FILE)


def load_dataset(root: Path) -> Dataset:
    """Load and cross-check a dataset folder. Raises `DatasetError` on the first problem class."""
    expected_path = root / EXPECTED_FILE
    if not expected_path.is_file():
        raise DatasetError(f"{EXPECTED_FILE} not found in dataset root")
    expected = _parse(ExpectedFile, _read_json(expected_path, EXPECTED_FILE), EXPECTED_FILE)

    stray = _stray_files(root)
    if stray:
        raise DatasetError(f"{len(stray)} JSON file(s) outside {PAGES_DIR}/: {stray[:5]}")

    pages: dict[str, Page] = {}
    page_ids: Counter[str] = Counter()
    for path in _page_files(root):
        rel = path.relative_to(root).as_posix()
        page = _parse(Page, _read_json(path, rel), rel)
        pages[rel] = page
        page_ids[page.id] += 1
    duplicated = sorted(i for i, n in page_ids.items() if n > 1)
    if duplicated:
        raise DatasetError(f"duplicate page ids: {duplicated}")

    problems: list[str] = []
    record_ids = Counter(r.id for r in expected.records)
    problems += [f"duplicate record id {i}" for i, n in record_ids.items() if n > 1]
    used = Counter(r.snapshot_file for r in expected.records)
    for record in expected.records:
        page = pages.get(record.snapshot_file)
        if page is None:
            problems.append(f"record {record.id}: its snapshot file does not exist")
            continue
        if used[record.snapshot_file] > 1:
            problems.append(f"record {record.id}: snapshot file shared with another record")
        if record.expected.board != page.board:
            problems.append(f"record {record.id}: board differs from its page")
        if record.kind == "vacancy" and is_stop_page(record.snapshot_file):
            problems.append(f"record {record.id}: a stop page cannot hold a vacancy")
    for rel, page in pages.items():
        if rel not in used and not is_stop_page(rel):
            problems.append(f"page {page.id}: no record in {EXPECTED_FILE}")
    groups = Counter(r.dedup_group for r in expected.records if r.dedup_group)
    problems += [
        f"dedup_group {g} has {n} member(s), needs at least 2" for g, n in groups.items() if n < 2
    ]

    cassettes: dict[str, Cassette] = {}
    for path in sorted((root / CASSETTES_DIR).glob("*.json")):
        rel = path.relative_to(root).as_posix()
        cassette = _parse(Cassette, _read_json(path, rel), rel)
        if cassette.id in cassettes:
            problems.append(f"duplicate cassette id {cassette.id}")
        cassettes[cassette.id] = cassette
        problems += _cassette_problems(cassette, pages)

    if problems:
        raise DatasetError(f"{len(problems)} problem(s): " + "; ".join(problems[:10]))
    return Dataset(root, pages, list(expected.records), cassettes)


_MATCH_KEY = {"browser_navigate": "url", "browser_click": "element"}


def _cassette_problems(cassette: Cassette, pages: dict[str, Page]) -> list[str]:
    problems: list[str] = []
    for index, step in enumerate(cassette.steps):
        where = f"cassette {cassette.id} step {index}"
        if step.page not in pages:
            problems.append(f"{where}: its page does not exist")
        allowed = _MATCH_KEY.get(step.tool)
        if allowed is None and step.match:
            problems.append(f"{where}: {step.tool} takes no match")
        if allowed is not None and (not step.match or set(step.match) != {allowed}):
            problems.append(f"{where}: {step.tool} needs exactly match.{allowed}")
    return problems
