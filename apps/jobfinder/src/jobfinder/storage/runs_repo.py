"""The `runs` collection and the queue over it (ADR-0007), for validation runs (#71)."""

import threading
import uuid
from datetime import datetime
from typing import Any, Protocol

from jobfinder.domain.runs import (
    TRIGGER_MANUAL,
    Reason,
    Run,
    RunKind,
    RunStatus,
    retention_for,
)

COLLECTION = "runs"


class RunRepository(Protocol):
    def create_if_none_active(self, kind: RunKind, now: datetime) -> tuple[Run, bool]:
        """Queue a run of `kind`, unless one is already queued or running.

        Returns the run and whether this call created it.
        """
        ...

    def create_search_run(
        self, profile_id: str, now: datetime, *, remember_seen: bool
    ) -> tuple[Run, bool]:
        """Queue a search run for the profile, unless it already has a queued or running one.

        Returns the run and whether this call created it (spec AC42).
        """
        ...

    def get(self, run_id: str) -> Run | None: ...

    def resume(self, run_id: str, now: datetime) -> bool:
        """Put a *blocked* run back to *queued* (R14). Refused (False) when the run is gone, is
        not blocked, or its profile has another queued or running run."""
        ...

    def record_delivery(self, run_id: str, delivery: dict[str, Any]) -> None:
        """Keep the result of the run-level email on the run (ADR-0010); a gone run is ignored."""
        ...

    def delete_for_profile(self, profile_id: str) -> int:
        """Remove every run of the profile, active ones included (R17); a repeat is not an error."""
        ...

    def list_recent(self, limit: int) -> list[Run]:
        """Search runs, newest first."""
        ...

    def save_progress(
        self, run_id: str, counters: dict[str, int], cost_by_step: dict[str, float]
    ) -> None: ...

    def latest(self, kind: RunKind) -> Run | None: ...

    def oldest_queued(self) -> Run | None: ...

    def mark_running(self, run_id: str, now: datetime) -> None: ...

    def finish(
        self,
        run_id: str,
        status: RunStatus,
        now: datetime,
        *,
        reason: Reason | None = None,
        snapshot_chars: int | None = None,
        sent: bool | None = None,
    ) -> None: ...

    def fail_stale_running(self, now: datetime) -> int:
        """Mark runs left `running` by a crashed execution as failed. Returns how many."""
        ...

    def set_start_error(self, run_id: str, value: bool = True) -> None: ...


def _new_run(
    kind: RunKind, now: datetime, profile_id: str | None = None, remember_seen: bool = True
) -> Run:
    return Run(
        id=uuid.uuid4().hex,
        kind=kind,
        status=RunStatus.QUEUED,
        created_at=now,
        expire_at=now + retention_for(kind),
        profile_id=profile_id,
        remember_seen=remember_seen,
        trigger=TRIGGER_MANUAL if kind == RunKind.SEARCH else "validation",
    )


class InMemoryRunRepository:
    """For tests and `dev` runs."""

    def __init__(self) -> None:
        self.runs: dict[str, Run] = {}
        self._lock = threading.Lock()

    def create_if_none_active(self, kind: RunKind, now: datetime) -> tuple[Run, bool]:
        with self._lock:
            current = self._latest(kind)
            if current is not None and current.active:
                return current, False
            run = _new_run(kind, now)
            self.runs[run.id] = run
            return run, True

    def create_search_run(
        self, profile_id: str, now: datetime, *, remember_seen: bool
    ) -> tuple[Run, bool]:
        with self._lock:
            for run in self.runs.values():
                if run.profile_id == profile_id and run.active:
                    return run, False
            run = _new_run(RunKind.SEARCH, now, profile_id, remember_seen)
            self.runs[run.id] = run
            return run, True

    def get(self, run_id: str) -> Run | None:
        with self._lock:
            return self.runs.get(run_id)

    def resume(self, run_id: str, now: datetime) -> bool:
        with self._lock:
            run = self.runs.get(run_id)
            if run is None or run.status != RunStatus.BLOCKED:
                return False
            if any(o.profile_id == run.profile_id and o.active for o in self.runs.values()):
                return False
            run.status = RunStatus.QUEUED
            run.reason = None
            run.finished_at = None
            run.delivery = None
            return True

    def record_delivery(self, run_id: str, delivery: dict[str, Any]) -> None:
        with self._lock:
            run = self.runs.get(run_id)
            if run is not None:
                run.delivery = dict(delivery)

    def delete_for_profile(self, profile_id: str) -> int:
        with self._lock:
            ids = [r.id for r in self.runs.values() if r.profile_id == profile_id]
            for run_id in ids:
                del self.runs[run_id]
            return len(ids)

    def list_recent(self, limit: int) -> list[Run]:
        with self._lock:
            found = [r for r in self.runs.values() if r.kind == RunKind.SEARCH]
            return sorted(found, key=lambda r: r.created_at, reverse=True)[:limit]

    def save_progress(
        self, run_id: str, counters: dict[str, int], cost_by_step: dict[str, float]
    ) -> None:
        with self._lock:
            run = self.runs[run_id]
            run.counters = dict(counters)
            run.cost_by_step = dict(cost_by_step)

    def _latest(self, kind: RunKind) -> Run | None:
        of_kind = [r for r in self.runs.values() if r.kind == kind]
        return max(of_kind, key=lambda r: r.created_at, default=None)

    def latest(self, kind: RunKind) -> Run | None:
        with self._lock:
            return self._latest(kind)

    def oldest_queued(self) -> Run | None:
        with self._lock:
            queued = [r for r in self.runs.values() if r.status == RunStatus.QUEUED]
            return min(queued, key=lambda r: r.created_at, default=None)

    def mark_running(self, run_id: str, now: datetime) -> None:
        with self._lock:
            run = self.runs[run_id]
            run.status = RunStatus.RUNNING
            run.started_at = now

    def finish(
        self,
        run_id: str,
        status: RunStatus,
        now: datetime,
        *,
        reason: Reason | None = None,
        snapshot_chars: int | None = None,
        sent: bool | None = None,
    ) -> None:
        with self._lock:
            run = self.runs[run_id]
            run.status = status
            run.finished_at = now
            run.reason = reason
            run.snapshot_chars = snapshot_chars
            run.sent = sent

    def fail_stale_running(self, now: datetime) -> int:
        with self._lock:
            stale = [r for r in self.runs.values() if r.status == RunStatus.RUNNING]
            for run in stale:
                run.status = RunStatus.FAILED
                run.finished_at = now
                run.reason = Reason.WORKER_CRASHED
            return len(stale)

    def set_start_error(self, run_id: str, value: bool = True) -> None:
        with self._lock:
            self.runs[run_id].start_error = value


def _to_run(doc_id: str, data: dict[str, Any]) -> Run:
    result = data.get("result") or {}
    reason = result.get("reason")
    return Run(
        id=doc_id,
        kind=RunKind(data["kind"]),
        status=RunStatus(data["status"]),
        created_at=data["created_at"],
        expire_at=data["expire_at"],
        started_at=data.get("started_at"),
        finished_at=data.get("finished_at"),
        reason=Reason(reason) if reason else None,
        snapshot_chars=result.get("snapshot_chars"),
        sent=result.get("sent"),
        start_error=bool(data.get("start_error", False)),
        trigger=data.get("trigger", "validation"),
        profile_id=data.get("profile_id"),
        remember_seen=bool(data.get("remember_seen", True)),
        counters=dict(data.get("counters") or {}),
        cost_by_step=dict(data.get("cost_by_step") or {}),
        delivery=data.get("delivery"),
    )


class FirestoreRunRepository:
    """Firestore implementation. The client is created lazily, as in `FirestoreSettingsRepository`.

    Queries need the composite indexes in `infra/app/indexes.tf`: (status, created_at) and
    (kind, created_at desc).
    """

    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _db(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client()
        return self._client

    def _latest_query(self, kind: RunKind) -> Any:
        from google.cloud import firestore

        return (
            self._db()
            .collection(COLLECTION)
            .where("kind", "==", kind.value)
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(1)
        )

    def create_if_none_active(self, kind: RunKind, now: datetime) -> tuple[Run, bool]:
        from google.cloud import firestore

        db = self._db()
        new = _new_run(kind, now)

        @firestore.transactional
        def txn(transaction: Any) -> tuple[Run, bool]:
            for doc in self._latest_query(kind).get(transaction=transaction):
                current = _to_run(doc.id, doc.to_dict())
                if current.active:
                    return current, False
            transaction.create(
                db.collection(COLLECTION).document(new.id),
                {
                    "trigger": new.trigger,
                    "kind": new.kind.value,
                    "status": new.status.value,
                    "created_at": new.created_at,
                    "expire_at": new.expire_at,
                },
            )
            return new, True

        return txn(db.transaction())

    def create_search_run(
        self, profile_id: str, now: datetime, *, remember_seen: bool
    ) -> tuple[Run, bool]:
        from google.cloud import firestore

        db = self._db()
        new = _new_run(RunKind.SEARCH, now, profile_id, remember_seen)
        active = [RunStatus.QUEUED.value, RunStatus.RUNNING.value]

        @firestore.transactional
        def txn(transaction: Any) -> tuple[Run, bool]:
            query = (
                db.collection(COLLECTION)
                .where("profile_id", "==", profile_id)
                .where("status", "in", active)
                .limit(1)
            )
            for doc in query.get(transaction=transaction):
                return _to_run(doc.id, doc.to_dict()), False
            transaction.create(
                db.collection(COLLECTION).document(new.id),
                {
                    "trigger": new.trigger,
                    "kind": new.kind.value,
                    "status": new.status.value,
                    "profile_id": profile_id,
                    "remember_seen": remember_seen,
                    "created_at": new.created_at,
                    "expire_at": new.expire_at,
                },
            )
            return new, True

        return txn(db.transaction())

    def get(self, run_id: str) -> Run | None:
        doc = self._db().collection(COLLECTION).document(run_id).get()
        return _to_run(doc.id, doc.to_dict()) if doc.exists else None

    def resume(self, run_id: str, now: datetime) -> bool:
        from google.cloud import firestore

        db = self._db()
        doc = db.collection(COLLECTION).document(run_id).get()
        if not doc.exists:
            return False
        run = _to_run(doc.id, doc.to_dict())
        if run.status != RunStatus.BLOCKED or run.profile_id is None:
            return False
        active = [RunStatus.QUEUED.value, RunStatus.RUNNING.value]
        other = (
            db.collection(COLLECTION)
            .where("profile_id", "==", run.profile_id)
            .where("status", "in", active)
            .limit(1)
            .get()
        )
        if list(other):
            return False
        db.collection(COLLECTION).document(run_id).update(
            {
                "status": RunStatus.QUEUED.value,
                "result": firestore.DELETE_FIELD,
                "finished_at": firestore.DELETE_FIELD,
                "delivery": firestore.DELETE_FIELD,
            }
        )
        return True

    def record_delivery(self, run_id: str, delivery: dict[str, Any]) -> None:
        from google.api_core.exceptions import NotFound

        try:
            self._db().collection(COLLECTION).document(run_id).update({"delivery": delivery})
        except NotFound:
            return

    def delete_for_profile(self, profile_id: str) -> int:
        db = self._db()
        docs = list(db.collection(COLLECTION).where("profile_id", "==", profile_id).get())
        for start in range(0, len(docs), 400):
            batch = db.batch()
            for doc in docs[start : start + 400]:
                batch.delete(doc.reference)
            batch.commit()
        return len(docs)

    def list_recent(self, limit: int) -> list[Run]:
        from google.cloud import firestore

        query = (
            self._db()
            .collection(COLLECTION)
            .where("kind", "==", RunKind.SEARCH.value)
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [_to_run(doc.id, doc.to_dict()) for doc in query.get()]

    def save_progress(
        self, run_id: str, counters: dict[str, int], cost_by_step: dict[str, float]
    ) -> None:
        self._db().collection(COLLECTION).document(run_id).update(
            {"counters": counters, "cost_by_step": cost_by_step}
        )

    def latest(self, kind: RunKind) -> Run | None:
        for doc in self._latest_query(kind).get():
            return _to_run(doc.id, doc.to_dict())
        return None

    def oldest_queued(self) -> Run | None:
        from google.cloud import firestore

        query = (
            self._db()
            .collection(COLLECTION)
            .where("status", "==", RunStatus.QUEUED.value)
            .order_by("created_at", direction=firestore.Query.ASCENDING)
            .limit(1)
        )
        for doc in query.get():
            return _to_run(doc.id, doc.to_dict())
        return None

    def mark_running(self, run_id: str, now: datetime) -> None:
        self._db().collection(COLLECTION).document(run_id).update(
            {"status": RunStatus.RUNNING.value, "started_at": now}
        )

    def finish(
        self,
        run_id: str,
        status: RunStatus,
        now: datetime,
        *,
        reason: Reason | None = None,
        snapshot_chars: int | None = None,
        sent: bool | None = None,
    ) -> None:
        result: dict[str, Any] = {"ok": status == RunStatus.COMPLETED}
        if reason is not None:
            result["reason"] = reason.value
        if snapshot_chars is not None:
            result["snapshot_chars"] = snapshot_chars
        if sent is not None:
            result["sent"] = sent
        self._db().collection(COLLECTION).document(run_id).update(
            {"status": status.value, "finished_at": now, "result": result}
        )

    def fail_stale_running(self, now: datetime) -> int:
        docs = list(
            self._db().collection(COLLECTION).where("status", "==", RunStatus.RUNNING.value).get()
        )
        for doc in docs:
            self.finish(doc.id, RunStatus.FAILED, now, reason=Reason.WORKER_CRASHED)
        return len(docs)

    def set_start_error(self, run_id: str, value: bool = True) -> None:
        self._db().collection(COLLECTION).document(run_id).update({"start_error": value})
