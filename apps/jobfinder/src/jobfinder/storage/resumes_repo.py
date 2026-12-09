"""The `resumes` collection (ADR-0007, #29 R11): one tailored-resume outcome per vacancy.

A `prepared` document holds the typed `TailoredResume`, its remaining issues, the header contacts
(personal data: kept with the document, deleted with the profile, never logged) and the rounds
used. A `not_truthful` document holds no content: only each issue's code and field path. It
expires 90 days after it was made (NFR-P3), independently of its run's and vacancies' 12 months.
Read by `run_id` (the run page, one query for the whole run) and by `profile_id` (deletion); both
are default single-field indexes.
"""

import threading
from typing import Any, Protocol

from jobfinder.domain.resumes import (
    ContactItem,
    ContactKind,
    ReviewIssue,
    StoredResume,
    TailoredResume,
)

COLLECTION = "resumes"


class ResumeRepository(Protocol):
    def add(self, stored: StoredResume) -> None: ...

    def by_run(self, run_id: str) -> list[StoredResume]: ...

    def by_vacancy(self, run_id: str, vacancy_id: str) -> StoredResume | None: ...

    def by_profile(self, profile_id: str) -> list[StoredResume]: ...

    def delete_for_profile(self, profile_id: str) -> int:
        """Remove every resume of the profile (NFR-P4); a repeat call is not an error."""
        ...


class InMemoryResumeRepository:
    """For tests and `dev` runs."""

    def __init__(self) -> None:
        self.resumes: dict[str, StoredResume] = {}
        self._lock = threading.Lock()

    def add(self, stored: StoredResume) -> None:
        with self._lock:
            self.resumes[stored.id] = stored

    def by_run(self, run_id: str) -> list[StoredResume]:
        with self._lock:
            found = [r for r in self.resumes.values() if r.run_id == run_id]
        return sorted(found, key=lambda r: r.created_at)

    def by_vacancy(self, run_id: str, vacancy_id: str) -> StoredResume | None:
        return next((r for r in self.by_run(run_id) if r.vacancy_id == vacancy_id), None)

    def by_profile(self, profile_id: str) -> list[StoredResume]:
        with self._lock:
            found = [r for r in self.resumes.values() if r.profile_id == profile_id]
        return sorted(found, key=lambda r: r.created_at)

    def delete_for_profile(self, profile_id: str) -> int:
        with self._lock:
            ids = [r.id for r in self.resumes.values() if r.profile_id == profile_id]
            for resume_id in ids:
                del self.resumes[resume_id]
            return len(ids)


def _to_doc(stored: StoredResume) -> dict[str, Any]:
    truthful = stored.truthful and stored.resume is not None
    return {
        "run_id": stored.run_id,
        "profile_id": stored.profile_id,
        "vacancy_id": stored.vacancy_id,
        "truthful": truthful,
        # A not-truthful outcome keeps codes and paths only: no content, no note, no contact.
        "resume": stored.resume.model_dump(mode="json") if truthful and stored.resume else None,
        "contacts": [{"kind": c.kind.value, "text": c.text} for c in stored.contacts]
        if truthful
        else [],
        "issues": [
            {"kind": i.kind.value, "where": i.where, "note": i.note if truthful else ""}
            for i in stored.issues
        ],
        "rounds": stored.rounds,
        "created_at": stored.created_at,
        "expire_at": stored.expire_at,
    }


def _from_doc(doc_id: str, data: dict[str, Any]) -> StoredResume:
    resume = data.get("resume")
    return StoredResume(
        id=doc_id,
        run_id=data["run_id"],
        profile_id=data["profile_id"],
        vacancy_id=data["vacancy_id"],
        truthful=bool(data["truthful"]),
        resume=TailoredResume.model_validate(resume) if resume else None,
        contacts=[ContactItem(ContactKind(c["kind"]), c["text"]) for c in data.get("contacts", [])],
        issues=[ReviewIssue.model_validate(i) for i in data.get("issues", [])],
        rounds=data.get("rounds", 0),
        created_at=data["created_at"],
        expire_at=data["expire_at"],
    )


class FirestoreResumeRepository:
    """Firestore implementation; the client is created lazily, as in the other repositories."""

    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _db(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client()
        return self._client

    def add(self, stored: StoredResume) -> None:
        self._db().collection(COLLECTION).document(stored.id).set(_to_doc(stored))

    def _where(self, field_name: str, value: str) -> list[StoredResume]:
        query = self._db().collection(COLLECTION).where(field_name, "==", value)
        found = [_from_doc(doc.id, doc.to_dict()) for doc in query.get()]
        return sorted(found, key=lambda r: r.created_at)

    def by_run(self, run_id: str) -> list[StoredResume]:
        return self._where("run_id", run_id)

    def by_vacancy(self, run_id: str, vacancy_id: str) -> StoredResume | None:
        return next((r for r in self.by_run(run_id) if r.vacancy_id == vacancy_id), None)

    def by_profile(self, profile_id: str) -> list[StoredResume]:
        return self._where("profile_id", profile_id)

    def delete_for_profile(self, profile_id: str) -> int:
        db = self._db()
        docs = list(db.collection(COLLECTION).where("profile_id", "==", profile_id).get())
        for start in range(0, len(docs), 400):  # a batch holds at most 500 writes
            batch = db.batch()
            for doc in docs[start : start + 400]:
                batch.delete(doc.reference)
            batch.commit()
        return len(docs)
