"""The `vacancies` collection (ADR-0007): what a search run learned about each vacancy.

Deduplication reads a profile's vacancies by `profile_id` only (a default single-field index) and
compares in memory; a profile holds a few thousand rows in 12 months at most. A row holds the
typed filter fields and no description or page text (NFR-P1).
"""

import threading
from typing import Any, Protocol

from jobfinder.domain.vacancies import (
    DossierStatus,
    FailReason,
    ResumeStatus,
    Vacancy,
    VacancyFields,
    VacancyStatus,
)

COLLECTION = "vacancies"


class VacancyRepository(Protocol):
    def add(self, vacancy: Vacancy) -> None: ...

    def update(self, vacancy: Vacancy) -> None: ...

    def seen(self, profile_id: str) -> list[Vacancy]:
        """The profile's vacancies a later run does not open again (`Vacancy.seen`)."""
        ...

    def reopenable(self, profile_id: str) -> list[Vacancy]:
        """*found* vacancies and those *failed* in a retried way (`_RETRIED`, R5)."""
        ...

    def by_run(self, run_id: str) -> list[Vacancy]: ...

    def delete_for_profile(self, profile_id: str) -> int:
        """Remove every vacancy of the profile (NFR-P4); a repeat call is not an error."""
        ...


_RETRIED = frozenset(
    {
        FailReason.LLM_ERROR.value,
        FailReason.DETAILS_NOT_FOUND.value,
        FailReason.CARD_NOT_FOUND.value,
    }
)


def _is_reopenable(vacancy: Vacancy) -> bool:
    """*found*, or *failed* in a way that says nothing about the vacancy itself (R5)."""
    return vacancy.status == VacancyStatus.FOUND or (
        vacancy.status == VacancyStatus.FAILED and vacancy.reason in _RETRIED
    )


class InMemoryVacancyRepository:
    """For tests and `dev` runs."""

    def __init__(self) -> None:
        self.vacancies: dict[str, Vacancy] = {}
        self._lock = threading.Lock()

    def add(self, vacancy: Vacancy) -> None:
        with self._lock:
            self.vacancies[vacancy.id] = vacancy

    def update(self, vacancy: Vacancy) -> None:
        self.add(vacancy)

    def _of(self, profile_id: str) -> list[Vacancy]:
        return sorted(
            (v for v in self.vacancies.values() if v.profile_id == profile_id),
            key=lambda v: v.created_at,
        )

    def seen(self, profile_id: str) -> list[Vacancy]:
        with self._lock:
            return [v for v in self._of(profile_id) if v.seen]

    def reopenable(self, profile_id: str) -> list[Vacancy]:
        with self._lock:
            return [v for v in self._of(profile_id) if _is_reopenable(v)]

    def delete_for_profile(self, profile_id: str) -> int:
        with self._lock:
            ids = [v.id for v in self.vacancies.values() if v.profile_id == profile_id]
            for vacancy_id in ids:
                del self.vacancies[vacancy_id]
            return len(ids)

    def by_run(self, run_id: str) -> list[Vacancy]:
        with self._lock:
            return sorted(
                (v for v in self.vacancies.values() if v.run_id == run_id),
                key=lambda v: v.created_at,
            )


def _to_doc(vacancy: Vacancy) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "profile_id": vacancy.profile_id,
        "run_id": vacancy.run_id,
        "source": "linkedin",
        "job_id": vacancy.job_id,
        "match_key": vacancy.match_key,
        "link": vacancy.link,
        "title": vacancy.title,
        "company": vacancy.company,
        "location": vacancy.location,
        "title_key": vacancy.title_key,
        "status": vacancy.status.value,
        "reason": vacancy.reason,
        "created_at": vacancy.created_at,
        "expire_at": vacancy.expire_at,
        "page": vacancy.page,
        "dossier_id": vacancy.dossier_id,
        "dossier_status": vacancy.dossier_status.value if vacancy.dossier_status else None,
        "resume_id": vacancy.resume_id,
        "resume_status": vacancy.resume_status.value if vacancy.resume_status else None,
    }
    if vacancy.fields is not None:
        fields = vacancy.fields.model_dump(mode="json")
        for name in (
            "work_mode",
            "salary",
            "seniority",
            "stack_required",
            "stack_nice",
            "visa_sponsorship",
        ):
            doc[name] = fields[name]
    return doc


def _from_doc(doc_id: str, data: dict[str, Any]) -> Vacancy:
    fields = None
    if "stack_required" in data:
        fields = VacancyFields.model_validate(
            {
                "title": data["title"],
                "company": data["company"],
                "location": data.get("location"),
                **{
                    name: data.get(name)
                    for name in ("work_mode", "seniority", "visa_sponsorship")
                    if data.get(name) is not None
                },
                "salary": data.get("salary") or {},
                "stack_required": data.get("stack_required") or [],
                "stack_nice": data.get("stack_nice") or [],
            }
        )
    return Vacancy(
        id=doc_id,
        profile_id=data["profile_id"],
        run_id=data["run_id"],
        title=data["title"],
        company=data["company"],
        title_key=data["title_key"],
        status=VacancyStatus(data["status"]),
        created_at=data["created_at"],
        expire_at=data["expire_at"],
        location=data.get("location"),
        reason=data.get("reason"),
        job_id=data.get("job_id"),
        link=data.get("link"),
        fields=fields,
        page=data.get("page"),
        dossier_id=data.get("dossier_id"),
        dossier_status=DossierStatus(data["dossier_status"])
        if data.get("dossier_status")
        else None,
        resume_id=data.get("resume_id"),
        resume_status=ResumeStatus(data["resume_status"]) if data.get("resume_status") else None,
    )


class FirestoreVacancyRepository:
    """Firestore implementation; the client is created lazily, as in the other repositories."""

    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _db(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client()
        return self._client

    def add(self, vacancy: Vacancy) -> None:
        self._db().collection(COLLECTION).document(vacancy.id).set(_to_doc(vacancy))

    def update(self, vacancy: Vacancy) -> None:
        self.add(vacancy)

    def _of(self, profile_id: str) -> list[Vacancy]:
        query = self._db().collection(COLLECTION).where("profile_id", "==", profile_id)
        return [_from_doc(doc.id, doc.to_dict()) for doc in query.get()]

    def seen(self, profile_id: str) -> list[Vacancy]:
        return [v for v in self._of(profile_id) if v.seen]

    def reopenable(self, profile_id: str) -> list[Vacancy]:
        return [v for v in self._of(profile_id) if _is_reopenable(v)]

    def delete_for_profile(self, profile_id: str) -> int:
        docs = list(self._db().collection(COLLECTION).where("profile_id", "==", profile_id).get())
        db = self._db()
        for start in range(0, len(docs), 400):  # a batch holds at most 500 writes
            batch = db.batch()
            for doc in docs[start : start + 400]:
                batch.delete(doc.reference)
            batch.commit()
        return len(docs)

    def by_run(self, run_id: str) -> list[Vacancy]:
        query = self._db().collection(COLLECTION).where("run_id", "==", run_id)
        found = [_from_doc(doc.id, doc.to_dict()) for doc in query.get()]
        return sorted(found, key=lambda v: v.created_at)
