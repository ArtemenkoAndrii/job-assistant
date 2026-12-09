"""Original uploaded files of a profile: Cloud Storage `profiles/{id}/…` (ADR-0007).

Paths are built by the application from a profile id and a checked extension, never from the
client's file name. No route serves the originals (spec #26); only the worker reads a base resume
back, to tailor it (#29).
"""

import contextlib
import threading
from typing import Any, Protocol


class FileStore(Protocol):
    def put(self, path: str, data: bytes) -> None: ...

    def get(self, path: str) -> bytes:
        """The file's bytes; raises `FileNotFoundError` when there is none."""
        ...

    def delete(self, path: str) -> None:
        """Remove the file; a file that is already gone is not an error (so a retry completes)."""
        ...


class InMemoryFileStore:
    """For tests and `dev` runs."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self._lock = threading.Lock()

    def put(self, path: str, data: bytes) -> None:
        with self._lock:
            self.files[path] = data

    def get(self, path: str) -> bytes:
        with self._lock:
            if path not in self.files:
                raise FileNotFoundError(path)
            return self.files[path]

    def delete(self, path: str) -> None:
        with self._lock:
            self.files.pop(path, None)


class CloudStorageFileStore:
    """The only module that imports `google.cloud.storage`; the client is created lazily."""

    def __init__(self, bucket_name: str, client: Any = None) -> None:
        self._bucket_name = bucket_name
        self._client = client

    def _bucket(self) -> Any:
        if self._client is None:
            from google.cloud import storage

            self._client = storage.Client()
        return self._client.bucket(self._bucket_name)

    def put(self, path: str, data: bytes) -> None:
        self._bucket().blob(path).upload_from_string(data, content_type="application/octet-stream")

    def get(self, path: str) -> bytes:
        from google.api_core.exceptions import NotFound

        try:
            return bytes(self._bucket().blob(path).download_as_bytes())
        except NotFound:
            raise FileNotFoundError(path) from None

    def delete(self, path: str) -> None:
        from google.api_core.exceptions import NotFound

        with contextlib.suppress(NotFound):
            self._bucket().blob(path).delete()
