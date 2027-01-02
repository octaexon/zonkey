"""Small parts and hardware used by the tests. Car files refer to them as 'fakes:Name'."""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from zonkey.core import Actuator, FakeClock, Part, Stale


@dataclass(frozen=True)
class N:
    n: int


@dataclass(frozen=True)
class Y:
    y: int


class Counter(Part):
    """Writes 1, 2, 3, ... to channel 'n'."""

    def __init__(self, start: int = 0) -> None:
        self.value = start

    def step(self) -> N:
        self.value += 1
        return N(self.value)


class Every(Part):
    """Like Counter, but only has something new every k-th tick."""

    def __init__(self, k: int) -> None:
        self.k = k
        self.ticks = 0

    def step(self) -> N | None:
        self.ticks += 1
        return N(self.ticks) if self.ticks % self.k == 0 else None


class Doubler(Part):
    def step(self, x: int) -> Y:
        return Y(2 * x)


class RunningSum(Part):
    """y = x + (y from the previous tick)."""

    def step(self, x: int, last: int = 0) -> Y:
        return Y(x + last)


class Recorder(Part):
    def __init__(self) -> None:
        self.seen: list[object] = []

    def step(self, value: object) -> None:
        self.seen.append(value)


class StaleRecorder(Part):
    def __init__(self) -> None:
        self.seen: list[int | Stale[int]] = []

    def step(self, value: int | Stale[int]) -> None:
        self.seen.append(value)


class Events(Part):
    """Appends lifecycle events to a shared list."""

    def __init__(self, name: str, events: list[str]) -> None:
        self.name, self.events = name, events

    def start(self) -> None:
        self.events.append(f"start {self.name}")

    def step(self) -> None:
        pass

    def stop(self) -> None:
        self.events.append(f"stop {self.name}")


class FakeServo(Actuator):
    def __init__(self, events: list[str] | None = None, name: str = "servo") -> None:
        self.events = events if events is not None else []
        self.name = name
        self.steering: float | None = None

    def start(self) -> None:
        self.events.append(f"start {self.name}")

    def step(self, steering: float) -> None:
        self.steering = steering

    def safe_state(self) -> None:
        self.steering = 0.0
        self.events.append(f"safe {self.name}")

    def stop(self) -> None:
        self.events.append(f"stop {self.name}")


class Boom(Part):
    """Raises in start, step (on tick `at`) or stop."""

    def __init__(self, when: str = "step", at: int = 1) -> None:
        self.when, self.at, self.ticks = when, at, 0

    def start(self) -> None:
        if self.when == "start":
            raise RuntimeError("boom in start")

    def step(self) -> None:
        self.ticks += 1
        if self.when == "step" and self.ticks == self.at:
            raise RuntimeError("boom in step")

    def stop(self) -> None:
        if self.when == "stop":
            raise RuntimeError("boom in stop")


class Interrupt(Part):
    def __init__(self, at: int = 1) -> None:
        self.at, self.ticks = at, 0

    def step(self) -> None:
        self.ticks += 1
        if self.ticks == self.at:
            raise KeyboardInterrupt


class SlowOnFakeClock(Part):
    """Advances a FakeClock while stepping, to simulate a slow part."""

    def __init__(self, clock: FakeClock, seconds: float) -> None:
        self.clock, self.seconds = clock, seconds

    def step(self) -> None:
        self.clock.advance(self.seconds)


class Resolution(Part):
    def __init__(self, resolution: tuple[int, int], name: str = "cam") -> None:
        self.resolution = resolution

    def step(self) -> None:
        pass


@runtime_checkable
class PWMOutput(Protocol):
    def set_pulse_us(self, channel: int, us: int) -> None: ...


class FakePWM:
    def __init__(self, address: int = 0x40) -> None:
        self.address = address
        self.pulses: dict[int, int] = {}
        self.started = self.stopped = False

    def start(self) -> None:
        self.started = True

    def set_pulse_us(self, channel: int, us: int) -> None:
        self.pulses[channel] = us

    def stop(self) -> None:
        self.stopped = True


class NotAPWM:
    pass


class PWMServo(Actuator):
    def __init__(self, pwm: PWMOutput, channel: int, neutral_us: int = 1500, span_us: int = 500):
        self.pwm, self.channel, self.neutral_us, self.span_us = pwm, channel, neutral_us, span_us

    def step(self, steering: float) -> None:
        self.pwm.set_pulse_us(self.channel, round(self.neutral_us + self.span_us * steering))

    def safe_state(self) -> None:
        self.pwm.set_pulse_us(self.channel, self.neutral_us)


class Constant(Part):
    def __init__(self, value: float) -> None:
        self.value = value

    def step(self) -> "Steer":
        return Steer(self.value)


@dataclass(frozen=True)
class Steer:
    steering: float


class NoFakePWM(FakePWM):
    """A 'real' driver with no fake, for --fake-hardware errors."""
