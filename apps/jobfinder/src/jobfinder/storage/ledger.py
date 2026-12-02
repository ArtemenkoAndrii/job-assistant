"""LLM cost ledger: one document per month in `cost_ledger/{yyyy-mm}` (ADR-0007, NFR-C3).

Holds token counts and dollars per step. No prompts, no file text, no personal data.
"""

import threading
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

COLLECTION = "cost_ledger"
RETENTION = timedelta(days=365)


class CostLedger(Protocol):
    def month_total(self, month: str) -> float:
        """Dollars spent in `month` (`yyyy-mm`); 0 if nothing was recorded."""
        ...

    def add(
        self, month: str, step: str, input_tokens: int, output_tokens: int, cost: float
    ) -> None:
        """Record one call of `step`."""
        ...


class InMemoryCostLedger:
    """For tests, `dev` runs and the local eval."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def month_total(self, month: str) -> float:
        with self._lock:
            return sum(e["cost"] for e in self.entries if e["month"] == month)

    def add(
        self, month: str, step: str, input_tokens: int, output_tokens: int, cost: float
    ) -> None:
        with self._lock:
            self.entries.append(
                {
                    "month": month,
                    "step": step,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cost": cost,
                }
            )


class FirestoreCostLedger:
    """Firestore implementation. The client is created lazily on first use."""

    def __init__(self, client: Any = None, now: Any = lambda: datetime.now(UTC)) -> None:
        self._client = client
        self._now = now

    def _ref(self, month: str) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client()
        return self._client.collection(COLLECTION).document(month)

    def month_total(self, month: str) -> float:
        data = self._ref(month).get().to_dict() or {}
        return float(data.get("total_usd", 0.0))

    def add(
        self, month: str, step: str, input_tokens: int, output_tokens: int, cost: float
    ) -> None:
        from google.cloud import firestore

        inc = firestore.Increment
        self._ref(month).set(
            {
                "total_usd": inc(cost),
                "steps": {
                    step: {
                        "calls": inc(1),
                        "input_tokens": inc(input_tokens),
                        "output_tokens": inc(output_tokens),
                        "cost_usd": inc(cost),
                    }
                },
                "expire_at": self._now() + RETENTION,
            },
            merge=True,
        )
