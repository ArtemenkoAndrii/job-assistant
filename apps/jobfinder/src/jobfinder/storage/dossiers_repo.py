"""The `dossiers` collection (ADR-0007, #28 R11): one employer dossier per run and company.

A document holds the typed `Dossier` fields (facts with their source URLs, an optional salary
estimate) and no page text (NFR-P1). It expires 90 days after it was made (NFR-P3), independently
of its run's and vacancies' 12 months. It is read by `run_id` (the run page, one query for the
whole run) and by `profile_id` (deletion); both are default single-field indexes.
"""

import threading
from typing import Any, Protocol

from jobfinder.domain.dossiers import Dossier, StoredDossier

COLLECTION = "dossiers"


class DossierRepository(Protocol):
    def add(self, stored: StoredDossier) -> None: ...

    def by_run(self, run_id: str) -> list[StoredDossier]: ...

    def by_run_and_company(self, run_id: str, company_key: str) -> StoredDossier | None: ...

    def by_profile(self, profile_id: str) -> list[StoredDossier]: ...

    def delete_for_profile(self, profile_id: str) -> int:
        """Remove every dossier of the profile (NFR-P4); a repeat call is not an error."""
        ...


class InMemoryDossierRepository:
    """For tests and `dev` runs."""

    def __init__(self) -> None:
        self.dossiers: dict[str, StoredDossier] = {}
        self._lock = threading.Lock()

    def add(self, stored: StoredDossier) -> None:
        with self._lock:
            self.dossiers[stored.id] = stored

    def by_run(self, run_id: str) -> list[StoredDossier]:
        with self._lock:
            found = [d for d in self.dossiers.values() if d.run_id == run_id]
        return sorted(found, key=lambda d: d.created_at)

    def by_run_and_company(self, run_id: str, company_key: str) -> StoredDossier | None:
        return next((d for d in self.by_run(run_id) if d.company_key == company_key), None)

    def by_profile(self, profile_id: str) -> list[StoredDossier]:
        with self._lock:
            found = [d for d in self.dossiers.values() if d.profile_id == profile_id]
        return sorted(found, key=lambda d: d.created_at)

    def delete_for_profile(self, profile_id: str) -> int:
        with self._lock:
            ids = [d.id for d in self.dossiers.values() if d.profile_id == profile_id]
            for dossier_id in ids:
                del self.dossiers[dossier_id]
            return len(ids)


def _to_doc(stored: StoredDossier) -> dict[str, Any]:
    return {
        "run_id": stored.run_id,
        "profile_id": stored.profile_id,
        "company_key": stored.company_key,
        **stored.dossier.model_dump(mode="json"),
        "created_at": stored.created_at,
        "expire_at": stored.expire_at,
    }


def _from_doc(doc_id: str, data: dict[str, Any]) -> StoredDossier:
    facets = {
        name: data[name]
        for name in ("business", "rating", "pros", "cons", "salary_notes", "interview")
        if name in data
    }
    return StoredDossier(
        id=doc_id,
        run_id=data["run_id"],
        profile_id=data["profile_id"],
        company_key=data["company_key"],
        dossier=Dossier.model_validate({**facets, "salary_estimate": data.get("salary_estimate")}),
        created_at=data["created_at"],
        expire_at=data["expire_at"],
    )


class FirestoreDossierRepository:
    """Firestore implementation; the client is created lazily, as in the other repositories."""

    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _db(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client()
        return self._client

    def add(self, stored: StoredDossier) -> None:
        self._db().collection(COLLECTION).document(stored.id).set(_to_doc(stored))

    def _where(self, field_name: str, value: str) -> list[StoredDossier]:
        query = self._db().collection(COLLECTION).where(field_name, "==", value)
        found = [_from_doc(doc.id, doc.to_dict()) for doc in query.get()]
        return sorted(found, key=lambda d: d.created_at)

    def by_run(self, run_id: str) -> list[StoredDossier]:
        return self._where("run_id", run_id)

    def by_run_and_company(self, run_id: str, company_key: str) -> StoredDossier | None:
        return next((d for d in self.by_run(run_id) if d.company_key == company_key), None)

    def by_profile(self, profile_id: str) -> list[StoredDossier]:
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
