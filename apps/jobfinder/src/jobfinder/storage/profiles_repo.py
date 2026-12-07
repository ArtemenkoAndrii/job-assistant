"""Search profiles: the `profiles` collection (ADR-0007). At most `MAX_PROFILES` exist (UC-03 A1).

The count and the create happen together, so two requests at the same moment cannot make a
fourth profile. Profiles have no `expire_at`: they stay until the user deletes them (NFR-P3).
"""

import threading
from typing import Any, Protocol

from jobfinder.domain.profiles import MAX_PROFILES, Profile

COLLECTION = "profiles"


class ProfileLimitReached(Exception):
    pass


class ProfileRepository(Protocol):
    def list(self) -> list[Profile]:
        """All profiles, oldest first."""
        ...

    def get(self, profile_id: str) -> Profile | None: ...

    def create(self, profile: Profile) -> None:
        """Raises `ProfileLimitReached` when `MAX_PROFILES` already exist."""
        ...

    def set_active(self, profile_id: str, active: bool) -> bool:
        """False if there is no such profile."""
        ...

    def set_remember_seen(self, profile_id: str, value: bool) -> bool:
        """False if there is no such profile."""
        ...

    def delete(self, profile_id: str) -> None:
        """Remove the document; a missing one is not an error."""
        ...


class InMemoryProfileRepository:
    """For tests and `dev` runs."""

    def __init__(self) -> None:
        self.profiles: dict[str, Profile] = {}
        self._lock = threading.Lock()

    def list(self) -> list[Profile]:
        with self._lock:
            return sorted(self.profiles.values(), key=lambda p: p.created_at)

    def get(self, profile_id: str) -> Profile | None:
        with self._lock:
            return self.profiles.get(profile_id)

    def create(self, profile: Profile) -> None:
        with self._lock:
            if len(self.profiles) >= MAX_PROFILES:
                raise ProfileLimitReached
            self.profiles[profile.id] = profile

    def set_active(self, profile_id: str, active: bool) -> bool:
        with self._lock:
            current = self.profiles.get(profile_id)
            if current is None:
                return False
            self.profiles[profile_id] = current.model_copy(update={"active": active})
            return True

    def set_remember_seen(self, profile_id: str, value: bool) -> bool:
        with self._lock:
            current = self.profiles.get(profile_id)
            if current is None:
                return False
            self.profiles[profile_id] = current.model_copy(update={"remember_seen": value})
            return True

    def delete(self, profile_id: str) -> None:
        with self._lock:
            self.profiles.pop(profile_id, None)


def _to_document(profile: Profile) -> dict[str, Any]:
    data = profile.model_dump(mode="json", exclude={"id"})
    data["created_at"] = profile.created_at  # Firestore stores a timestamp, not a string
    return data


def _from_document(doc_id: str, data: dict[str, Any]) -> Profile:
    return Profile.model_validate({**data, "id": doc_id})


class FirestoreProfileRepository:
    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _db(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client()
        return self._client

    def _collection(self) -> Any:
        return self._db().collection(COLLECTION)

    def list(self) -> list[Profile]:
        docs = self._collection().stream()
        found = [_from_document(doc.id, doc.to_dict()) for doc in docs]
        return sorted(found, key=lambda p: p.created_at)

    def get(self, profile_id: str) -> Profile | None:
        doc = self._collection().document(profile_id).get()
        data = doc.to_dict()
        return None if data is None else _from_document(profile_id, data)

    def create(self, profile: Profile) -> None:
        from google.cloud import firestore

        db = self._db()
        collection = db.collection(COLLECTION)
        ref = collection.document(profile.id)

        @firestore.transactional
        def txn(transaction: Any) -> None:
            existing = sum(1 for _ in collection.stream(transaction=transaction))
            if existing >= MAX_PROFILES:
                raise ProfileLimitReached
            transaction.set(ref, _to_document(profile))

        txn(db.transaction())

    def set_active(self, profile_id: str, active: bool) -> bool:
        from google.api_core.exceptions import NotFound

        try:
            self._collection().document(profile_id).update({"active": active})
        except NotFound:
            return False
        return True

    def set_remember_seen(self, profile_id: str, value: bool) -> bool:
        from google.api_core.exceptions import NotFound

        try:
            self._collection().document(profile_id).update({"remember_seen": value})
        except NotFound:
            return False
        return True

    def delete(self, profile_id: str) -> None:
        self._collection().document(profile_id).delete()
