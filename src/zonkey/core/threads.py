"""Helpers for parts that read hardware on a background thread (docs/design.md §4.2)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Generic, TypeVar

T = TypeVar("T")

log = logging.getLogger(__name__)


class Latest(Generic[T]):
    """The most recent value from a background thread, with a version number."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value: T | None = None
        self._version = 0

    def put(self, value: T) -> None:
        with self._lock:
            self._value = value
            self._version += 1

    def get(self) -> tuple[T | None, int]:
        with self._lock:
            return self._value, self._version


class Worker:
    """Calls ``body`` over and over on a daemon thread until stopped.

    If ``body`` raises, the error is logged and the worker waits ``retry_s``
    before calling it again, so one hardware hiccup doesn't end the thread.
    """

    def __init__(self, name: str, body: Callable[[], None], retry_s: float = 0.5) -> None:
        self.name = name
        self._body = body
        self._retry_s = retry_s
        self.stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.stopping.clear()
        self._thread = threading.Thread(target=self._run, name=f"zonkey-{self.name}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self.stopping.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                log.warning("%s: background thread didn't stop within %.1f s", self.name, timeout)
            self._thread = None

    def _run(self) -> None:
        while not self.stopping.is_set():
            try:
                self._body()
            except Exception:
                log.exception("%s: background read failed; retrying", self.name)
                self.stopping.wait(self._retry_s)
