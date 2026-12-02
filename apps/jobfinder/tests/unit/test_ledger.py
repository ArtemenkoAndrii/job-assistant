"""The LLM cost ledger (spec #26 AC16; ADR-0007)."""

from datetime import datetime
from typing import Any

from google.cloud import firestore

from jobfinder.storage.ledger import FirestoreCostLedger, InMemoryCostLedger


def test_in_memory_totals_per_month() -> None:
    ledger = InMemoryCostLedger()
    assert ledger.month_total("2026-12") == 0
    ledger.add("2026-12", "extract-preview", 100, 50, 0.002)
    ledger.add("2026-12", "extract-preview", 100, 50, 0.003)
    ledger.add("2026-11", "extract-preview", 1, 1, 9.0)
    assert ledger.month_total("2026-12") == 0.005
    assert ledger.month_total("2026-11") == 9.0


class FakeDoc:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = data
        self.sets: list[tuple[dict[str, Any], bool]] = []

    def set(self, value: dict[str, Any], merge: bool = False) -> None:
        self.sets.append((value, merge))

    def get(self) -> "FakeDoc":
        return self

    def to_dict(self) -> dict[str, Any] | None:
        return self.data


class FakeClient:
    def __init__(self, doc: FakeDoc) -> None:
        self.doc = doc
        self.path: tuple[str, str] | None = None

    def collection(self, name: str) -> "FakeClient":
        self._collection = name
        return self

    def document(self, name: str) -> FakeDoc:
        self.path = (self._collection, name)
        return self.doc


def test_firestore_adds_with_increments_and_expiry() -> None:
    doc = FakeDoc()
    ledger = FirestoreCostLedger(FakeClient(doc), now=lambda: datetime(2026, 12, 2))
    ledger.add("2026-12", "extract-preview", 100, 50, 0.002)
    (value, merge), = doc.sets
    assert merge is True
    assert isinstance(value["total_usd"], firestore.Increment)
    step = value["steps"]["extract-preview"]
    assert all(isinstance(step[k], firestore.Increment) for k in step)
    assert value["expire_at"] == datetime(2027, 12, 2)


def test_firestore_month_total_reads_the_document() -> None:
    client = FakeClient(FakeDoc({"total_usd": 1.25}))
    ledger = FirestoreCostLedger(client)
    assert ledger.month_total("2026-12") == 1.25
    assert client.path == ("cost_ledger", "2026-12")
    assert FirestoreCostLedger(FakeClient(FakeDoc(None))).month_total("2026-12") == 0.0
