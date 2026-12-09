"""The `resumes` collection (spec #29: R11, AC28) and a vacancy's resume fields."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from jobfinder.domain.keys import title_key
from jobfinder.domain.resumes import (
    RESUME_RETENTION,
    ContactItem,
    ContactKind,
    IssueKind,
    ReviewIssue,
    StoredResume,
)
from jobfinder.domain.runs import RETENTION_SEARCH
from jobfinder.domain.vacancies import ResumeStatus, Vacancy, VacancyStatus
from jobfinder.storage.file_store import CloudStorageFileStore, InMemoryFileStore
from jobfinder.storage.resumes_repo import (
    COLLECTION,
    FirestoreResumeRepository,
    InMemoryResumeRepository,
    _from_doc,
    _to_doc,
)
from jobfinder.storage.vacancies_repo import _from_doc as vacancy_from_doc
from jobfinder.storage.vacancies_repo import _to_doc as vacancy_to_doc
from tests.unit.test_dossiers_repo import FakeDb
from tests.unit.test_resume_models import resume

T0 = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
CONTACTS = [
    ContactItem(ContactKind.EMAIL, "jane.private@example.com"),
    ContactItem(ContactKind.PHONE, "+34 600 000 000"),
    ContactItem(ContactKind.URL, "https://www.linkedin.com/in/jane-example"),
]


def stored(n: int, *, run: str = "r1", profile: str = "p1", truthful: bool = True) -> StoredResume:
    created = T0 + timedelta(minutes=n)
    issue = ReviewIssue(kind=IssueKind.INVENTED_EXPERIENCE, where="summary", note="A note.")
    return StoredResume(
        id=f"s{n}",
        run_id=run,
        profile_id=profile,
        vacancy_id=f"v{n}",
        truthful=truthful,
        resume=resume() if truthful else None,
        contacts=CONTACTS if truthful else [],
        issues=[ReviewIssue(kind=IssueKind.QUALITY, note="Wordy.")] if truthful else [issue],
        rounds=2,
        created_at=created,
        expire_at=created + RESUME_RETENTION,
    )


def test_ac28_a_resume_expires_90_days_after_it_was_made_not_with_its_run() -> None:
    s = stored(1)
    assert s.expire_at - s.created_at == timedelta(days=90) != RETENTION_SEARCH


def test_ac28_a_prepared_document_round_trips_with_contacts_and_issue_notes() -> None:
    s = stored(1)
    doc = _to_doc(s)
    assert set(doc) == {
        "run_id",
        "profile_id",
        "vacancy_id",
        "truthful",
        "resume",
        "contacts",
        "issues",
        "rounds",
        "created_at",
        "expire_at",
    }
    assert doc["contacts"][0] == {"kind": "email", "text": "jane.private@example.com"}
    assert _from_doc("s1", doc) == s


def test_ac28_a_not_truthful_document_holds_no_content_note_or_contact() -> None:
    s = stored(1, truthful=False)
    doc = _to_doc(s)
    assert doc["resume"] is None and doc["contacts"] == []
    assert doc["issues"] == [{"kind": "invented_experience", "where": "summary", "note": ""}]
    back = _from_doc("s1", doc)
    assert back.resume is None and [i.code for i in back.issues] == ["invented_experience: summary"]
    # Even a not-truthful outcome handed in with content and notes is stored without them.
    leaky = stored(2, truthful=False)
    leaky.resume, leaky.contacts = resume(), CONTACTS
    leaky_doc = _to_doc(leaky)
    assert leaky_doc["resume"] is None and leaky_doc["contacts"] == []
    assert all(i["note"] == "" for i in leaky_doc["issues"])


def test_in_memory_reads_by_run_vacancy_and_profile() -> None:
    repo = InMemoryResumeRepository()
    for s in (stored(2), stored(1), stored(3, run="r2"), stored(4, profile="p2", run="r3")):
        repo.add(s)
    assert [s.id for s in repo.by_run("r1")] == ["s1", "s2"]
    found = repo.by_vacancy("r1", "v2")
    assert found is not None and found.id == "s2"
    assert repo.by_vacancy("r1", "nope") is None
    assert [s.id for s in repo.by_profile("p1")] == ["s1", "s2", "s3"]


def test_ac29_delete_for_profile_removes_only_that_profiles_resumes_and_is_repeatable() -> None:
    repo = InMemoryResumeRepository()
    for s in (stored(1), stored(2), stored(3, profile="p2")):
        repo.add(s)
    assert repo.delete_for_profile("p1") == 2
    assert [s.id for s in repo.by_profile("p2")] == ["s3"]
    assert repo.delete_for_profile("p1") == 0


def test_firestore_adds_reads_and_batch_deletes_in_the_resumes_collection() -> None:
    db = FakeDb()
    repo = FirestoreResumeRepository(db)
    for n in range(1, 4):
        repo.add(stored(n, truthful=n != 2))
    repo.add(stored(9, profile="p2", run="r9"))
    assert set(db.names) == {COLLECTION}
    assert [s.id for s in repo.by_run("r1")] == ["s1", "s2", "s3"]
    found = repo.by_vacancy("r1", "v2")
    assert found is not None and found.resume is None
    assert [s.id for s in repo.by_profile("p2")] == ["s9"]
    assert repo.delete_for_profile("p1") == 3
    assert list(db.col.docs) == ["s9"] and repo.delete_for_profile("p1") == 0


def test_firestore_deletes_in_batches_of_at_most_400() -> None:
    db = FakeDb()
    repo = FirestoreResumeRepository(db)
    for n in range(850):
        repo.add(stored(n))
    assert repo.delete_for_profile("p1") == 850
    assert db.commits == 3 and db.col.docs == {}


def test_a_vacancys_resume_fields_round_trip() -> None:
    v = Vacancy(
        id="v1",
        profile_id="p1",
        run_id="r1",
        title="T",
        company="Acme",
        title_key=title_key("Acme", "T"),
        status=VacancyStatus.MATCHED,
        created_at=T0,
        expire_at=T0 + RETENTION_SEARCH,
        resume_id="s1",
        resume_status=ResumeStatus.PREPARED,
    )
    back = vacancy_from_doc("v1", vacancy_to_doc(v))
    assert (back.resume_id, back.resume_status) == ("s1", ResumeStatus.PREPARED)
    v.resume_id, v.resume_status = None, None
    back = vacancy_from_doc("v1", vacancy_to_doc(v))
    assert (back.resume_id, back.resume_status) == (None, None)


# --- FileStore.get ------------------------------------------------------------------------------


def test_the_in_memory_file_store_returns_bytes_and_raises_for_a_missing_file() -> None:
    files = InMemoryFileStore()
    files.put("profiles/p1/resume.txt", b"text")
    assert files.get("profiles/p1/resume.txt") == b"text"
    with pytest.raises(FileNotFoundError):
        files.get("profiles/p1/none.txt")


class FakeBlob:
    def __init__(self, store: dict[str, bytes], name: str) -> None:
        self.store, self.name = store, name

    def download_as_bytes(self) -> bytes:
        from google.api_core.exceptions import NotFound

        if self.name not in self.store:
            raise NotFound("missing")
        return self.store[self.name]


class FakeBucketClient:
    def __init__(self, store: dict[str, bytes]) -> None:
        self.store = store

    def bucket(self, _name: str) -> Any:
        client = self

        class Bucket:
            def blob(self, name: str) -> FakeBlob:
                return FakeBlob(client.store, name)

        return Bucket()


def test_the_cloud_storage_file_store_gets_bytes_and_maps_not_found() -> None:
    files = CloudStorageFileStore("bucket", FakeBucketClient({"a/b.txt": b"x"}))
    assert files.get("a/b.txt") == b"x"
    with pytest.raises(FileNotFoundError):
        files.get("a/missing.txt")
