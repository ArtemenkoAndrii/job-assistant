"""The `dossiers` collection (spec #28: R11, AC18) and a vacancy's dossier fields."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from jobfinder.domain.dossiers import (
    DOSSIER_RETENTION,
    Dossier,
    DossierFact,
    SalaryBasis,
    SalaryEstimate,
    StoredDossier,
)
from jobfinder.domain.keys import title_key
from jobfinder.domain.runs import RETENTION_SEARCH
from jobfinder.domain.vacancies import (
    DossierStatus,
    Vacancy,
    VacancySalary,
    VacancyStatus,
)
from jobfinder.storage.dossiers_repo import (
    COLLECTION,
    FirestoreDossierRepository,
    InMemoryDossierRepository,
    _from_doc,
    _to_doc,
)
from jobfinder.storage.vacancies_repo import _from_doc as vacancy_from_doc
from jobfinder.storage.vacancies_repo import _to_doc as vacancy_to_doc

T0 = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def stored(n: int, *, run: str = "r1", profile: str = "p1", company: str = "acme") -> StoredDossier:
    created = T0 + timedelta(minutes=n)
    return StoredDossier(
        id=f"d{n}",
        run_id=run,
        profile_id=profile,
        company_key=company,
        dossier=Dossier(
            business=[DossierFact(text="Makes things.", url="https://example.com/a")],
            salary_estimate=SalaryEstimate(
                salary=VacancySalary(min=50000, max=70000, currency="EUR"),
                basis=SalaryBasis.COMPANY_LEVEL,
                url="https://example.com/a",
            ),
        ),
        created_at=created,
        expire_at=created + DOSSIER_RETENTION,
    )


def test_ac18_a_dossier_expires_90_days_after_it_was_made_not_with_its_run() -> None:
    d = stored(1)
    assert d.expire_at - d.created_at == timedelta(days=90)
    assert d.expire_at - d.created_at != RETENTION_SEARCH


def test_in_memory_reads_by_run_company_and_profile() -> None:
    repo = InMemoryDossierRepository()
    for d in (
        stored(2, company="other"),
        stored(1),
        stored(3, run="r2"),
        stored(4, profile="p2", run="r3"),
    ):
        repo.add(d)
    assert [d.id for d in repo.by_run("r1")] == ["d1", "d2"]
    found = repo.by_run_and_company("r1", "other")
    assert found is not None and found.id == "d2"
    assert repo.by_run_and_company("r1", "nobody") is None
    assert [d.id for d in repo.by_profile("p1")] == ["d1", "d2", "d3"]


def test_ac18_delete_for_profile_removes_only_that_profiles_dossiers_and_is_repeatable() -> None:
    repo = InMemoryDossierRepository()
    for d in (stored(1), stored(2), stored(3, profile="p2")):
        repo.add(d)
    assert repo.delete_for_profile("p1") == 2
    assert [d.id for d in repo.by_profile("p2")] == ["d3"]
    assert repo.delete_for_profile("p1") == 0  # a second attempt completes


def test_a_document_round_trips_with_no_page_text() -> None:
    d = stored(1)
    doc = _to_doc(d)
    assert set(doc) == {
        "run_id",
        "profile_id",
        "company_key",
        "business",
        "rating",
        "pros",
        "cons",
        "salary_notes",
        "interview",
        "salary_estimate",
        "created_at",
        "expire_at",
    }
    assert _from_doc("d1", doc) == d


def test_a_dossier_without_a_salary_estimate_round_trips() -> None:
    d = stored(1)
    d.dossier = Dossier(business=d.dossier.business)
    assert _from_doc("d1", _to_doc(d)) == d


class FakeDoc:
    def __init__(self, doc_id: str, data: dict[str, Any], col: FakeCol) -> None:
        self.id, self.data, self.col = doc_id, data, col
        self.reference = self

    def to_dict(self) -> dict[str, Any]:
        return self.data

    def set(self, data: dict[str, Any]) -> None:
        self.col.docs[self.id] = data


class FakeQuery:
    def __init__(self, docs: list[FakeDoc]) -> None:
        self._docs = docs

    def get(self) -> list[FakeDoc]:
        return self._docs


class FakeCol:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def document(self, doc_id: str) -> FakeDoc:
        return FakeDoc(doc_id, {}, self)

    def where(self, field: str, op: str, value: Any) -> FakeQuery:
        assert op == "=="
        return FakeQuery(
            [FakeDoc(i, d, self) for i, d in self.docs.items() if d.get(field) == value]
        )


class FakeBatch:
    def __init__(self, db: FakeDb) -> None:
        self.db, self.ops = db, []

    ops: list[FakeDoc]

    def delete(self, doc: FakeDoc) -> None:
        self.ops.append(doc)

    def commit(self) -> None:
        assert len(self.ops) <= 500
        self.db.commits += 1
        for doc in self.ops:
            doc.col.docs.pop(doc.id, None)


class FakeDb:
    def __init__(self) -> None:
        self.col = FakeCol()
        self.names: list[str] = []
        self.commits = 0

    def collection(self, name: str) -> FakeCol:
        self.names.append(name)
        return self.col

    def batch(self) -> FakeBatch:
        return FakeBatch(self)


def test_firestore_adds_reads_and_batch_deletes_in_the_dossiers_collection() -> None:
    db = FakeDb()
    repo = FirestoreDossierRepository(db)
    for n in range(1, 4):
        repo.add(stored(n, company=f"c{n}"))
    repo.add(stored(9, profile="p2", run="r9"))
    assert set(db.names) == {COLLECTION}
    assert [d.id for d in repo.by_run("r1")] == ["d1", "d2", "d3"]
    found = repo.by_run_and_company("r1", "c2")
    assert found is not None and found.id == "d2"
    assert [d.id for d in repo.by_profile("p2")] == ["d9"]
    assert repo.delete_for_profile("p1") == 3
    assert list(db.col.docs) == ["d9"]
    assert repo.delete_for_profile("p1") == 0


def test_firestore_deletes_in_batches_of_at_most_400() -> None:
    db = FakeDb()
    repo = FirestoreDossierRepository(db)
    for n in range(850):
        repo.add(stored(n))
    assert repo.delete_for_profile("p1") == 850
    assert db.commits == 3 and db.col.docs == {}


def test_a_vacancy_keeps_its_dossier_fields_through_its_document() -> None:
    vacancy = Vacancy(
        id="v1",
        profile_id="p1",
        run_id="r1",
        title="Engineer",
        company="Acme",
        title_key=title_key("Acme", "Engineer"),
        status=VacancyStatus.MATCHED,
        created_at=T0,
        expire_at=T0 + RETENTION_SEARCH,
        dossier_id="d1",
        dossier_status=DossierStatus.BUILT,
    )
    assert vacancy_from_doc("v1", vacancy_to_doc(vacancy)) == vacancy
    vacancy.dossier_id, vacancy.dossier_status = None, None
    assert vacancy_from_doc("v1", vacancy_to_doc(vacancy)).dossier_status is None
