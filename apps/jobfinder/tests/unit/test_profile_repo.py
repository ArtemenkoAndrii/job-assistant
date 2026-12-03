"""Profile storage and the three-profile limit (spec #26: AC25, AC26, AC41, AC42, AC43)."""

import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from jobfinder.domain.profiles import MAX_PROFILES, Profile, RequirementsFields, ResumeFields
from jobfinder.storage.file_store import CloudStorageFileStore, InMemoryFileStore
from jobfinder.storage.profiles_repo import (
    FirestoreProfileRepository,
    InMemoryProfileRepository,
    ProfileLimitReached,
    _from_document,
    _to_document,
)

START = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def make_profile(n: int = 0) -> Profile:
    return Profile(
        id=f"id{n}",
        name=f"Profile {n}",
        created_at=START + timedelta(minutes=n),
        resume_path=f"profiles/id{n}/resume.pdf",
        requirements_path=f"profiles/id{n}/requirements.md",
        resume=ResumeFields.model_validate(
            {"name": "Alex Example", "languages": {"English": None}}
        ),
        requirements=RequirementsFields.model_validate(
            {"positions": ["Backend Engineer"], "salary": {"min": 1, "gross": True}}
        ),
    )


def test_create_list_get_in_creation_order() -> None:
    repo = InMemoryProfileRepository()
    repo.create(make_profile(2))
    repo.create(make_profile(1))
    assert [p.id for p in repo.list()] == ["id1", "id2"]
    assert repo.get("id2") == make_profile(2)
    assert repo.get("nope") is None
    assert repo.get("id1").active is False  # type: ignore[union-attr]


def test_the_fourth_profile_is_refused() -> None:
    repo = InMemoryProfileRepository()
    for n in range(MAX_PROFILES):
        repo.create(make_profile(n))
    with pytest.raises(ProfileLimitReached):
        repo.create(make_profile(9))
    assert len(repo.list()) == MAX_PROFILES


def test_two_creates_at_the_same_moment_exactly_one_wins() -> None:
    repo = InMemoryProfileRepository()
    repo.create(make_profile(0))
    repo.create(make_profile(1))
    results: list[str] = []
    barrier = threading.Barrier(2)

    def attempt(n: int) -> None:
        barrier.wait()
        try:
            repo.create(make_profile(n))
            results.append("ok")
        except ProfileLimitReached:
            results.append("limit")

    threads = [threading.Thread(target=attempt, args=(n,)) for n in (5, 6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["limit", "ok"]
    assert len(repo.list()) == MAX_PROFILES


def test_activate_deactivate_and_delete() -> None:
    repo = InMemoryProfileRepository()
    repo.create(make_profile(0))
    repo.create(make_profile(1))
    assert repo.set_active("id0", True) is True
    assert repo.get("id0").active is True  # type: ignore[union-attr]
    assert repo.get("id1").active is False  # type: ignore[union-attr]
    assert repo.set_active("id0", False) is True
    assert repo.get("id0").active is False  # type: ignore[union-attr]
    assert repo.set_active("nope", True) is False
    repo.delete("id0")
    repo.delete("id0")  # a second delete is not an error
    assert [p.id for p in repo.list()] == ["id1"]


def test_the_document_round_trips_and_keeps_a_timestamp() -> None:
    profile = make_profile(3)
    data = _to_document(profile)
    assert "id" not in data
    assert data["created_at"] == profile.created_at
    assert "expire_at" not in data  # kept until deleted (NFR-P3)
    assert data["requirements"]["work_mode"] == []
    assert _from_document("id3", data) == profile


class FakeDoc:
    def __init__(self, doc_id: str, data: dict[str, Any] | None) -> None:
        self.id = doc_id
        self.data = data
        self.updated: dict[str, Any] | None = None
        self.deleted = False

    def get(self) -> FakeDoc:
        return self

    def to_dict(self) -> dict[str, Any] | None:
        return self.data

    def update(self, values: dict[str, Any]) -> None:
        self.updated = values

    def delete(self) -> None:
        self.deleted = True


class FakeCollection:
    def __init__(self, docs: list[FakeDoc]) -> None:
        self.docs = {d.id: d for d in docs}
        self.name: str | None = None

    def stream(self) -> list[FakeDoc]:
        return list(self.docs.values())

    def document(self, doc_id: str) -> FakeDoc:
        return self.docs.setdefault(doc_id, FakeDoc(doc_id, None))


class FakeFirestore:
    def __init__(self, docs: list[FakeDoc]) -> None:
        self.col = FakeCollection(docs)
        self.name: str | None = None

    def collection(self, name: str) -> FakeCollection:
        self.name = name
        return self.col


def test_firestore_reads_updates_and_deletes_in_the_profiles_collection() -> None:
    docs = [
        FakeDoc("id2", _to_document(make_profile(2))),
        FakeDoc("id1", _to_document(make_profile(1))),
    ]
    client = FakeFirestore(docs)
    repo = FirestoreProfileRepository(client)
    assert [p.id for p in repo.list()] == ["id1", "id2"]
    assert client.name == "profiles"
    assert repo.get("id1") == make_profile(1)
    assert repo.get("missing") is None
    assert repo.set_active("id1", True) is True
    assert docs[1].updated == {"active": True}
    repo.delete("id2")
    assert docs[0].deleted is True


def test_in_memory_file_store_put_and_idempotent_delete() -> None:
    store = InMemoryFileStore()
    store.put("profiles/a/resume.pdf", b"x")
    assert store.files == {"profiles/a/resume.pdf": b"x"}
    store.delete("profiles/a/resume.pdf")
    store.delete("profiles/a/resume.pdf")
    assert store.files == {}


class FakeBlob:
    def __init__(self, bucket: FakeBucket, path: str) -> None:
        self.bucket, self.path = bucket, path

    def upload_from_string(self, data: bytes, content_type: str) -> None:
        self.bucket.objects[self.path] = data

    def delete(self) -> None:
        from google.api_core.exceptions import NotFound

        if self.path not in self.bucket.objects:
            raise NotFound("gone")
        del self.bucket.objects[self.path]


class FakeBucket:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def blob(self, path: str) -> FakeBlob:
        return FakeBlob(self, path)


class FakeStorage:
    def __init__(self) -> None:
        self.bucket_obj = FakeBucket()
        self.requested: str | None = None

    def bucket(self, name: str) -> FakeBucket:
        self.requested = name
        return self.bucket_obj


def test_cloud_storage_store_uses_the_bucket_and_ignores_a_missing_object() -> None:
    client = FakeStorage()
    store = CloudStorageFileStore("files-bucket", client)
    store.put("profiles/a/requirements.md", b"data")
    assert client.requested == "files-bucket"
    assert client.bucket_obj.objects == {"profiles/a/requirements.md": b"data"}
    store.delete("profiles/a/requirements.md")
    store.delete("profiles/a/requirements.md")  # already gone: no error
    assert client.bucket_obj.objects == {}
