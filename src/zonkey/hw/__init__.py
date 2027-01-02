"""Hardware drivers behind small interfaces, each with a fake (docs/design.md §9).

Drivers do nothing in their constructors; the vehicle calls ``start()`` before
starting parts and ``stop()`` after stopping them. Real drivers import their
hardware libraries in ``start()``, so a car can be loaded and checked anywhere.
"""

from zonkey.hw.interfaces import (
    CameraSource,
    GamepadDisconnected,
    GamepadEvent,
    GamepadSource,
    PWMOutput,
)

__all__ = ["CameraSource", "GamepadDisconnected", "GamepadEvent", "GamepadSource", "PWMOutput"]
