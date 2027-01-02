"""Raspberry Pi camera through picamera2 (libcamera)."""

from __future__ import annotations

import time
from typing import Any, ClassVar

from zonkey.core.types import Frame
from zonkey.hw.fakes import FakeCamera


class PiCamera2:
    """Needs ``sudo apt install python3-picamera2`` and a venv with --system-site-packages."""

    fake: ClassVar[type] = FakeCamera

    def __init__(self, resolution: tuple[int, int] = (160, 120), framerate: float = 20.0) -> None:
        width, height = resolution
        if width <= 0 or height <= 0:
            raise ValueError("resolution must be positive (width, height)")
        if framerate <= 0:
            raise ValueError("framerate must be positive")
        self.resolution = resolution
        self.framerate = framerate
        self._camera: Any = None

    def start(self) -> None:
        from picamera2 import Picamera2  # pyright: ignore[reportMissingImports]

        camera = Picamera2()
        config = camera.create_video_configuration(
            # libcamera names formats by register order: "BGR888" arrays are R, G, B.
            main={"size": self.resolution, "format": "BGR888"},
            controls={"FrameRate": self.framerate},
        )
        camera.configure(config)
        camera.start()
        self._camera = camera

    def read(self) -> Frame:
        if self._camera is None:
            raise RuntimeError("PiCamera2 used before start()")
        image = self._camera.capture_array("main")
        return Frame(time.monotonic(), image, "RGB")

    def stop(self) -> None:
        if self._camera is not None:
            self._camera.stop()
            self._camera.close()
            self._camera = None
