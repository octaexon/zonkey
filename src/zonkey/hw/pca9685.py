"""PCA9685 16-channel PWM board over I2C (Adafruit CircuitPython driver)."""

from __future__ import annotations

import threading
from typing import Any, ClassVar

from zonkey.hw.fakes import FakePWM
from zonkey.hw.interfaces import PULSE_MAX_US, PULSE_MIN_US


def duty_cycle(us: int, frequency_hz: float) -> int:
    """The 16-bit duty cycle that gives ``us``-microsecond pulses at ``frequency_hz``."""
    period_us = 1_000_000 / frequency_hz
    return max(0, min(0xFFFF, round(us / period_us * 0xFFFF)))


class PCA9685:
    """Needs the 'pi' extra and I2C enabled (``sudo raspi-config nonint do_i2c 0``)."""

    fake: ClassVar[type] = FakePWM

    def __init__(self, address: int = 0x40, frequency_hz: float = 60.0) -> None:
        if not 0x40 <= address <= 0x7F:
            raise ValueError(f"I2C address {address:#x} isn't a PCA9685 address (0x40-0x7f)")
        if not 24 <= frequency_hz <= 1526:
            raise ValueError("frequency_hz must be between 24 and 1526 (the chip's range)")
        self.address = address
        self.frequency_hz = frequency_hz
        self._lock = threading.Lock()
        self._chip: Any = None

    def start(self) -> None:
        import board  # pyright: ignore[reportMissingImports]
        import busio  # pyright: ignore[reportMissingImports]
        from adafruit_pca9685 import PCA9685 as Chip  # pyright: ignore[reportMissingImports]

        chip = Chip(busio.I2C(board.SCL, board.SDA), address=self.address)
        chip.frequency = self.frequency_hz
        self._chip = chip

    def set_pulse_us(self, channel: int, us: int) -> None:
        if not 0 <= channel <= 15:
            raise ValueError(f"PCA9685 channel must be 0-15, not {channel}")
        us = max(PULSE_MIN_US, min(PULSE_MAX_US, us))
        with self._lock:
            if self._chip is None:
                raise RuntimeError("PCA9685 used before start()")
            self._chip.channels[channel].duty_cycle = duty_cycle(us, self.frequency_hz)

    def stop(self) -> None:
        with self._lock:
            if self._chip is not None:
                # deinit() resets the chip, which turns every output off. Without a
                # signal, ESCs stop the motor and servos go limp.
                self._chip.deinit()
                self._chip = None
