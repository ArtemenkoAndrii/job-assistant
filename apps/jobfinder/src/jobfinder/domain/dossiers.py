"""Employer dossier models and the pure functions around them (spec #28, R2, R4, R5, R6, R11).

`employer-search` and `dossier-synthesis` are the only agents that produce these types
(`llm/dossier.py`); everything here is plain data and pure functions, tested without a model call.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
)

from jobfinder.domain.keys import company_key, fold
from jobfinder.domain.profiles import Text
from jobfinder.domain.vacancies import Vacancy, VacancySalary

MAX_FACTS = 8
MAX_RESULTS = 10

_QUERY_CAP = 200  # `Text`'s cap
_TEXT_CAPS = {"title": 200, "snippet": 1000}

Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Snippet = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
FactText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Facts = Annotated[list["DossierFact"], Field(max_length=MAX_FACTS)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SalaryBasis(StrEnum):
    ROLE_SPECIFIC = "role_specific"
    COMPANY_LEVEL = "company_level"


class DossierFact(_Model):
    """One sourced fact: display text plus the URL of the result it came from (R6)."""

    text: FactText
    url: Url


class SalaryEstimate(_Model):
    """The dossier's own salary read, kept separate from a vacancy's own stated salary (R8)."""

    salary: VacancySalary
    basis: SalaryBasis
    country: Text | None = None
    url: Url


class Dossier(_Model):
    """What `dossier-synthesis` returns (R6). A facet no result covers is an empty list."""

    business: Facts = Field(default_factory=list)
    rating: Facts = Field(default_factory=list)
    pros: Facts = Field(default_factory=list)
    cons: Facts = Field(default_factory=list)
    salary_notes: Facts = Field(default_factory=list)
    interview: Facts = Field(default_factory=list)
    salary_estimate: SalaryEstimate | None = None


class SearchResult(_Model):
    """One result `employer-search` reports, before (R4) and after (R5) the code-level guards."""

    title: Text
    url: Url
    snippet: Snippet

    @field_validator("title", "snippet", mode="before")
    @classmethod
    def _trim_to_cap(cls, value: object, info: ValidationInfo) -> object:
        """The model may overshoot a length cap; trim instead of rejecting its whole answer (with
        one provider request per run, a rejected answer cannot be retried). Caps are unchanged."""
        cap = _TEXT_CAPS[str(info.field_name)]
        return value.strip()[:cap].strip() if isinstance(value, str) else value


class EmployerSearch(_Model):
    """What `employer-search` returns: the query it used, and the results that passed R4/R5."""

    query: Text
    results: Annotated[list[SearchResult], Field(max_length=MAX_RESULTS)] = Field(
        default_factory=list
    )

    @field_validator("query", mode="before")
    @classmethod
    def _trim_query(cls, value: object) -> object:
        return value.strip()[:_QUERY_CAP].strip() if isinstance(value, str) else value

    @field_validator("results", mode="before")
    @classmethod
    def _keep_first_results(cls, value: object) -> object:
        return value[:MAX_RESULTS] if isinstance(value, list) else value


class DossierStatus(StrEnum):
    """A matched vacancy's dossier state (R2, R10); `None` on `Vacancy` means not yet reached."""

    BUILT = "built"
    SKIPPED_LIMIT = "skipped_limit"
    FAILED = "failed"


@dataclass
class StoredDossier:
    """One stored dossier: one per run and company (R9, R11). No description or page text."""

    id: str
    run_id: str
    profile_id: str
    company_key: str
    dossier: Dossier
    created_at: datetime
    expire_at: datetime


def group_by_company(vacancies: Iterable[Vacancy]) -> list[list[Vacancy]]:
    """Matched vacancies grouped by `company_key`, in the order each company first matched (R2)."""
    groups: dict[str, list[Vacancy]] = {}
    order: list[str] = []
    for vacancy in vacancies:
        key = company_key(vacancy.company)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(vacancy)
    return [groups[key] for key in order]


_UTM_PREFIX = "utm_"


def normalize_url(url: str) -> str:
    """Lower-cases scheme/host, drops the fragment, `utm_*` params and a trailing slash.

    A web-search citation and its own source rarely come back byte-identical (OpenAI appends
    tracking parameters such as `?utm_source=openai`); both sides of every R4 comparison go
    through this first, so a correct citation is not rejected by a naive string compare.
    """
    parts = urlsplit(url.strip())
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith(_UTM_PREFIX)
        ]
    )
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))


def verify_sources(
    results: Iterable[SearchResult], source_urls: Iterable[str]
) -> list[SearchResult]:
    """R4, pre-synthesis: keep only results whose `url` is one the search actually returned."""
    normalized_sources = {normalize_url(u) for u in source_urls}
    return [result for result in results if normalize_url(result.url) in normalized_sources]


# Trailing words that name a corporate layer or a region, not the company ("LeoVegas Group",
# "Acme Spain"); the guard ignores them. Words that say what the company does ("software",
# "technologies") are not here: they stay part of the identity.
_GENERIC_TRAILING = frozenset(
    {"group", "holding", "holdings", "spain", "espana", "iberia", "europe", "emea", "international"}
)


def _guard_key(company: str) -> str:
    """`company_key` minus trailing generic words (at least one word stays), spaces removed, so
    "Leo Vegas" and "LeoVegas" compare equal. Only the guard uses this (dedupe: `company_key`)."""
    words = company_key(company).split()
    while len(words) > 1 and words[-1] in _GENERIC_TRAILING:
        words.pop()
    return "".join(words)


def company_name_guard(results: Iterable[SearchResult], company: str) -> list[SearchResult]:
    """R5: drops a result whose title and snippet do not contain the company's key, folded the
    same way `company_key` itself is (accents, apostrophes, punctuation; R5a).

    Matches the whole normalised `company_key` (legal suffixes stripped), never just its first
    word: a result that names only "Acme" is dropped for "Acme Software S.L.", one that also says
    "software" is kept. Trailing generic words ("Group", "Spain", ...) are dropped first and spaces
    are ignored on both sides, so "Leo Vegas" matches "LeoVegas" and "Acme Spain" matches "Acme".
    """
    key = _guard_key(company)
    if not key:
        return list(results)
    return [
        result
        for result in results
        if key in fold(result.title).replace(" ", "")
        or key in fold(result.snippet).replace(" ", "")
    ]


def verify_dossier(dossier: Dossier, source_urls: Iterable[str]) -> Dossier:
    """R4, post-synthesis: drop any fact, and clear `salary_estimate`, not among verified URLs."""
    normalized_sources = {normalize_url(u) for u in source_urls}

    def kept(facts: list[DossierFact]) -> list[DossierFact]:
        return [fact for fact in facts if normalize_url(fact.url) in normalized_sources]

    estimate = dossier.salary_estimate
    if estimate is not None and normalize_url(estimate.url) not in normalized_sources:
        estimate = None

    return dossier.model_copy(
        update={
            "business": kept(dossier.business),
            "rating": kept(dossier.rating),
            "pros": kept(dossier.pros),
            "cons": kept(dossier.cons),
            "salary_notes": kept(dossier.salary_notes),
            "interview": kept(dossier.interview),
            "salary_estimate": estimate,
        }
    )
