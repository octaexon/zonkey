"""The camera part: frames from a CameraSource, read on a background thread."""

from __future__ import annotations

from dataclasses import dataclass

from zonkey.core.part import Part
from zonkey.core.threads import Latest, Worker
from zonkey.core.types import Frame
from zonkey.hw.interfaces import CameraSource


@dataclass(frozen=True)
class CameraOut:
    frame: Frame


class Camera(Part):
    """Outputs each new frame once; on ticks with no new frame it outputs nothing."""

    def __init__(self, source: CameraSource) -> None:
        self.source = source
        self._latest: Latest[Frame] = Latest()
        self._seen = 0
        self._worker = Worker("camera", self._capture)

    def start(self) -> None:
        self._worker.start()

    def _capture(self) -> None:
        self._latest.put(self.source.read())

    def step(self) -> CameraOut | None:
        frame, version = self._latest.get()
        if frame is None or version == self._seen:
            return None
        self._seen = version
        return CameraOut(frame)

    def stop(self) -> None:
        self._worker.stop()
