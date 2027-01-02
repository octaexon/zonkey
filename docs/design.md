# zonkey — design

Status: **accepted** · December 2026

zonkey is a ground-up rewrite of muleAI (2018–2019), in a new repository
under the MIT licence. Like a zonkey, it's a new hybrid from the same family
as the mule and the donkey. This document keeps the ideas that
made the original worth building, fixes the problems found when reviving the
2019 code, and sets out how DonkeyCar features can be added later, one part at
a time, without inheriting DonkeyCar's structure.

---

## 1. Goals and non-goals

### Goals

1. **Small, readable core.** A reader should be able to understand the whole
   vehicle runtime (parts, wiring, loop, safety, config) in one sitting. Target:
   under ~1,000 lines, excluding tests.
2. **Cars are data.** A car is a YAML file listing parts and how they connect.
   Adding a part never means editing a central script.
3. **Mistakes fail early.** Bad wiring, wrong argument names and type mismatches
   are reported when the car is loaded, before any motor moves.
4. **Safe by construction.** Any way the program can stop leaves the motor at
   neutral.
5. **Develop anywhere.** The full stack, apart from real hardware drivers, runs
   and is tested on macOS and Linux with fake hardware.
6. **Grow by parts.** Any DonkeyCar feature can be added as one or more new
   parts and drivers, with no change to the core.
7. **A learning project.** Clarity wins over cleverness. Each piece is
   implemented directly rather than pulled in from a framework.

### Non-goals

- Competing with DonkeyCar on breadth. Features are added when needed.
- ROS, message brokers or multiple processes. One process, one loop.
- Windows support.
- A web UI or desktop GUI, at least until the core and the data pipeline are done.
- Compatibility with muleAI 1.x configs or code.

---

## 2. Lessons from the existing code

### Kept from muleAI 1.x

| Idea | Where it lives today |
|---|---|
| Car assembled from YAML, parts looked up by module and class | `utilities/configure.py` (`create_protoparts`) |
| Abstract base class enforcing the part interface | `parts/base.py` (`BasePart`) |
| Wiring check when parts are added | `vehicle.py` (`Vehicle.add` raises `KeyError`) |
| Timestamps on values (Unix milliseconds) | README; `parts/datastore.py` |
| Threading by composition | `parts/base.py` (`ThreadComponent`) |
| Live tuning from the gamepad D-pad | `parts/joystick.py` |

### Problems to fix

| Problem | Where |
|---|---|
| Parts can read and write any key in a shared mutable dict; key names are fixed in each class | `BasePart.input_keys` / `output_keys`; `Vehicle.drive` |
| Only `KeyboardInterrupt` is handled. Any other exception skips `Vehicle.stop()`, and a PCA9685 keeps outputting its last pulse, so the car keeps its last throttle | `mule.py` (`drive`), `vehicle.py` (`drive`) |
| Driver code and calibration maths mixed in one class | `parts/actuator.py` |
| Model output format fixed in code (15 bins, `INVERT = -1`) | `parts/ai.py` |
| No tests, no CI, so syntax errors went unnoticed | whole repo |
| Code runs only from inside `mule/` (relative imports, `CONFIG_DIR = 'configurations'`) | `mule.py` |
| CLI commands that do nothing (`create`, `find`, `calibrate`, `train`) | `mule.py` |
| Compiled ARM binary committed to git | `utilities/_jsio.so` |

### Taken from DonkeyCar (ideas, not code)

| Idea | DonkeyCar location |
|---|---|
| A loop-count limit so tests can run a car for N steps | `vehicle.py` (`max_loop_count`) |
| A timing report for each part | `vehicle.py` (`PartProfiler`) |
| Car-specific overrides kept separate from the car's structure | `myconfig.py` over `cfg_*.py` |
| Indexed, append-only recording format | `parts/tub_v2.py`, `parts/datastore_v2.py` |
| Fast inference on the Pi with LiteRT | `parts/interpreter.py` |

### Avoided from DonkeyCar

| Problem | DonkeyCar location |
|---|---|
| Inputs matched to the `run()` signature **by position**, so swapping two inputs is a silent bug | `vehicle.py` (`p.run(*inputs)`) |
| A missing input silently becomes `None` | `memory.py` (`Memory.get`) |
| Cars built by a 1,387-line script with 74 `if cfg.X` branches | `templates/complete.py` |
| Config is Python run with `exec` | `config.py` |
| No enforced interface: `run`, `update`, `run_threaded` and `shutdown` are found by duck typing | `vehicle.py` |
| Very large files that mix several concerns (about 1,200 lines each) | `parts/actuator.py`, `parts/keras.py` |

---

## 3. Architecture overview

```
           car.yml + calibration.yml
                     │
                     ▼
              ┌─────────────┐   validates arguments, resolves part types,
              │   loader    │   checks the wiring graph
              └──────┬──────┘
                     ▼
              ┌─────────────┐
              │   Vehicle   │   owns the parts, the channels, the clock and safety
              └──────┬──────┘
                     ▼  each tick, in order
   ┌────────┐   ┌────────┐   ┌─────────┐   ┌─────────┐   ┌──────────┐
   │ Camera │──▶│ Pilot  │──▶│ Arbiter │──▶│ Drive   │──▶│ Recorder │
   └────────┘   └────────┘   └─────────┘   │ train   │   └──────────┘
   ┌────────┐                    ▲         └─────────┘
   │Gamepad │────────────────────┘              │
   └────────┘                                   ▼
       │                                 hw.PWMOutput (PCA9685 / fake)
       ▼
   hw.GamepadSource (evdev / fake)
```

Layers, from the bottom up:

1. **`hw`**: small interfaces for hardware, each with a real driver and a fake.
2. **`parts`**: units of vehicle behaviour. They depend only on `hw` interfaces.
3. **`core`**: the part interface, channels, the wiring graph, the loop,
   the clock and safety.
4. **`config`**: YAML loading, overlays, argument validation and the part registry.
5. **`cli`**: the `zonkey` command.

`data` (recording and replay) and `ai` (inference) are packages of ordinary
parts. `train` is a separate optional package that the vehicle never imports.

---

## 4. Parts

### 4.1 Interface

```python
class Part(abc.ABC):
    def start(self) -> None:        # acquire resources; default does nothing
        ...

    @abc.abstractmethod
    def step(self, **inputs):       # called once per tick
        ...

    def stop(self) -> None:         # release resources; default does nothing
        ...
```

- **Inputs are the keyword parameters of `step`**, read from its signature with
  `inspect.signature` when the car is loaded. Every parameter must have a type
  annotation.
- **Outputs are what `step` returns.** The return annotation says what they are:
  - `None` means the part is a sink (actuators, recorder).
  - A frozen dataclass means each field is an output port, named after the field.
- Parts never see channel names. The wiring maps channels to ports.

```python
@dataclass(frozen=True)
class Command:
    steering: float      # -1 (left) .. 1 (right)
    throttle: float      # -1 (reverse) .. 1 (forward)

@dataclass(frozen=True)
class PilotOut:
    command: Command     # one port, "command", carrying a whole Command

class Pilot(Part):
    def step(self, image: Frame) -> PilotOut: ...

class Arbiter(Part):     # returns Command itself: two ports, steering and throttle
    def step(self, user: Command, pilot: Command, mode: Mode, estop: bool) -> Command: ...

class SteeringServo(Part):
    def __init__(self, pwm: PWMOutput, channel: int, left_us: int, right_us: int): ...
    def step(self, steering: float) -> None: ...
```

The dataclass decides how coarse the ports are. `Pilot` passes a whole
`Command` on one channel, while `Arbiter` splits its `Command` into
`steering` and `throttle` so the servo and the ESC each read only what they need.

A part's `step` can be called in a unit test with no vehicle, no channels and
no hardware.

**Nothing new.** A part with outputs may return `None` (annotate the return as
`Out | None`), meaning it has nothing new this tick. A field set to `None` means
nothing new for that one port. Either way the channel keeps its previous value
*and timestamp*, so staleness (§7) works for sources that stop producing.

**No value yet.** When an input's channel has never been written (for example
before the camera's first frame), the part gets the parameter's default if it
has one, `Stale(None, inf)` if the annotation accepts `Stale`, and otherwise
the part is skipped for that tick. Skips are counted in the timing report.

**Constructors stay cheap.** A part's `__init__` must not touch hardware or
start threads, because `zonkey check` builds parts without running them.
Resources are acquired in `start()`.

### 4.2 Threaded sources

Parts that wait on hardware (camera, gamepad) must never block the loop. They
run a background thread through the `ThreadComponent` composition idea from
1.x, which stores the latest value under a lock. `step()` returns that latest
value immediately. The vehicle loop itself stays single-threaded and
deterministic.

### 4.3 Shared value types

Common types live in `zonkey.core.types` so parts agree on meaning:

| Type | Fields | Notes |
|---|---|---|
| `Frame` | `t: float`, `image: np.ndarray`, `colorspace: str` | `t` = capture time |
| `Command` | `steering: float`, `throttle: float` | normalised to [-1, 1] |
| `Mode` | `Literal["user", "pilot_steer", "pilot", "stopped"]` | see §8 |
| `Pulse` | `us: int` | PWM pulse width in microseconds |

---

## 5. Channels and wiring

### 5.1 Channels

A channel is a named slot holding the latest value and the tick time it was
written. The vehicle holds one `Channels` object. Parts never touch it directly:
the vehicle reads a part's inputs from it before calling `step`, and writes the
part's outputs to it afterwards.

### 5.2 Wiring in YAML

Each part entry may have `inputs:` and `outputs:` maps of **port → channel**.
A port that isn't listed uses a channel with the same name as the port.

```yaml
- name: pilot
  type: ai.LiteRTPilot
  args: { model: models/2026-12-30.tflite }
  inputs:  { image: camera_frame }
  outputs: { command: pilot_command }
```

An input mapped to `null` is **unconnected**: it always gets the parameter's
default (or `Stale(None, inf)`), so the part must have one. This lets a car
leave out an optional source, such as the arbiter's `pilot` before a car has one.

### 5.3 Checks at load time

The loader builds the wiring graph and rejects the car, with a message naming
the part and the YAML line, if:

1. an input has no producer earlier in the part list;
2. two parts write the same channel;
3. a producer's output type and a consumer's input type don't match (exact
   type, or a subclass);
4. a channel is produced but never consumed. This is only a warning, since
   the recorder may consume it.

It also rejects duplicate part names, unknown port names in `inputs`/`outputs`,
and `max_age_ms` on a port whose annotation doesn't accept `Stale`. Every
problem is reported at once. The wiring is checked only after every part has
been built, since checking a partial car would report errors caused by the
missing part.

`zonkey check car.yml` runs these checks and prints the wiring as a table.

### 5.4 Values from the previous tick

Parts run in YAML order. An input that needs last tick's value (for example
throttle smoothing) says so with `prev:`, which also lets feedback loops pass
the check:

```yaml
inputs: { last_throttle: prev:throttle }
```

On the first tick a `prev:` input gets the port's default value, or the car
fails to load if there is none.

---

## 6. Loop and clock

```python
class Clock(Protocol):
    def now(self) -> float: ...
    def sleep_until(self, t: float) -> None: ...
```

- `SystemClock` uses `time.monotonic()` for scheduling and `time.time()` for
  timestamps. `FakeClock` advances instantly, so tests run thousands of ticks
  in milliseconds.
- `Vehicle.run(rate_hz, max_ticks=None)` runs each part in order once per tick,
  then sleeps until the next tick.
- **Overruns:** if a tick takes longer than its slot, the next tick starts
  immediately and the overrun is counted. Ticks are never queued up to catch up.
- **Profiling:** the time spent in each part's `step` is recorded. On exit, or
  every N ticks if enabled, the loop logs the max, mean, p50, p90 and p99 for
  each part.

---

## 7. Safety

Safety lives in the core because it can't be left to individual parts.

1. **Actuator contract.** Parts that drive hardware implement
   `Actuator.safe_state()`, which sets the motor to neutral and centres the
   steering. It must be idempotent and must not raise.
2. **Guaranteed shutdown.** `Vehicle.run` is wrapped in `try/finally`. On any
   exit (normal, `KeyboardInterrupt`, any exception, `SIGTERM`) it calls
   `safe_state()` on every actuator, then `stop()` on every part in reverse
   order. Errors in `stop()` are logged, not raised, so one failure can't
   prevent the rest of the shutdown.
3. **Watchdog.** A separate thread checks, in real time, how long the current
   tick has been running (time spent sleeping between ticks doesn't count). If
   a tick runs longer than `watchdog_ms` (default 250 ms; `null` turns it off),
   it calls `safe_state()` directly, from its own thread. It then stays
   tripped: when the slow tick returns, the run ends with `WatchdogTripped`.
   This covers a part that hangs. Because `safe_state()` can run while a part
   is in `step()`, drivers must be safe to call from two threads.
4. **Stale inputs.** A part entry can set `max_age_ms` per input port. If the value is older,
   it arrives as `Stale` and the part decides what to do. The arbiter treats a
   stale gamepad as a lost controller and outputs neutral.
5. **Emergency stop.** An `estop` channel, normally set by a gamepad button.
   When true, the arbiter forces mode `stopped` until it is reset.
6. **Startup.** Actuators go to `safe_state()` in `start()`, before the first
   tick.

---

## 8. Modes

There is no hidden conditional execution like DonkeyCar's `run_condition`.
The mode is an ordinary `mode` channel, set by the gamepad (or later the web
controller). An `Arbiter` part reads `mode`, the user's command, the pilot's
command and `estop`, and outputs the final `steering` and `throttle`:

| Mode | Steering | Throttle |
|---|---|---|
| `user` | user | user |
| `pilot_steer` | pilot | user |
| `pilot` | pilot | pilot, capped at `max_pilot_throttle` |
| `stopped` | 0 | 0 |

The mode table is easy to read in one place and to test.

---

## 9. Hardware layer

```python
class PWMOutput(Protocol):
    def set_pulse_us(self, channel: int, us: int) -> None: ...   # any thread

class CameraSource(Protocol):
    def read(self) -> Frame: ...          # blocking; called from the part's thread

class GamepadSource(Protocol):
    def read(self, timeout: float) -> list[GamepadEvent]: ...
    # raises GamepadDisconnected; calling again later reconnects
```

A timeout-based `read` (rather than a blocking iterator) lets the gamepad
thread notice it should stop, and lets the controller disconnect and reconnect
at any time. The interfaces are `runtime_checkable`, so the loader checks a
driver's type when it's passed to a part.

| Interface | Real driver (`zonkey.hw.…`) | Fake (`hw.Fake…`) |
|---|---|---|
| `PWMOutput` | `pca9685.PCA9685` (`adafruit-circuitpython-pca9685`) | records pulses and their history |
| `CameraSource` | `pi_camera.PiCamera2` (`picamera2`) | a moving test pattern; frames replayed from a session from M3 |
| `GamepadSource` | `evdev_gamepad.Evdev` (replaces `_jsio.so` and `jsiomodule.c`) | events pushed by a test |

Each real driver names its fake in a `fake` class attribute, and each fake has
`from_args(**driver_args)`. With `--fake-hardware` the loader builds the real
driver first, so its own argument checks still run, then replaces it with the
fake.

Calibration (pulse widths for full left/right, forward/reverse, neutral) lives
in the actuator parts, not the drivers. `SteeringServo` and `ThrottleESC` map
[-1, 1] linearly on each side of the centre or neutral pulse, and
`ThrottleESC` scales the throttle by `max_forward`/`max_reverse` (default 0.3)
first.

The PS3 controller's mapping is data: `src/zonkey/gamepads/ps3.yml` maps Linux
event codes to control names (`left_x`, `cross`, …), and supporting a new
gamepad needs only a new file. The codes are kept in `zonkey.hw.evcodes`, so
mappings can be checked on any machine. `zonkey gamepad` prints events by name,
to check pairing and the mapping on the Pi.

The `Gamepad` part drives with two axes (default: left stick steers, right
stick throttles). One button cycles the mode (user → pilot_steer → pilot), one
latches the emergency stop, and one clears it, but only while the throttle
stick is centred. While the controller is disconnected the part outputs nothing.
Its channels then go stale, and the arbiter stops the car.

Drivers are declared once in the car file and passed to parts by name:

```yaml
hardware:
  pwm:    { type: hw.PCA9685, args: { address: 0x40, frequency_hz: 60 } }
  cam:    { type: hw.PiCamera2, args: { resolution: [160, 120] } }
  pad:    { type: hw.Evdev, args: { mapping: ps3 } }   # or device: /dev/input/event3
```

`zonkey drive car.yml --fake-hardware` swaps every driver for its fake.

Like parts, drivers do nothing in their constructors. The vehicle calls each
driver's `start()` (if it has one) before starting any part, and its `stop()`
after stopping every part.

---

## 10. Configuration

### 10.1 Files

- **`cars/<name>.yml`**: structure, meaning hardware, parts and wiring.
  Committed to git.
- **`cars/<name>.calibration.yml`**: values for one physical car (pulse widths,
  throttle limits). Written by `zonkey calibrate` and layered over the car file.
- Overlays merge by part `name`. Only `args` can be overridden, so an overlay
  can never change the wiring.

### 10.2 Example

```yaml
loop:  { rate_hz: 20, watchdog_ms: 250 }

hardware:
  pwm: { type: hw.PCA9685 }
  cam: { type: hw.PiCamera2, args: { resolution: [160, 120] } }
  pad: { type: hw.Evdev, args: { mapping: ps3 } }

parts:
  - name: camera
    type: parts.Camera
    args: { source: cam }
    outputs: { frame: camera_frame }

  - name: gamepad
    type: parts.Gamepad
    args: { source: pad }
    outputs: { command: user_command, mode: mode, estop: estop }

  - name: pilot
    type: ai.LiteRTPilot
    args: { model: models/latest.tflite }
    inputs: { image: camera_frame }
    outputs: { command: pilot_command }

  - name: arbiter
    type: parts.Arbiter
    args: { max_pilot_throttle: 0.4 }
    inputs: { user: user_command, pilot: pilot_command }   # mode, estop: same-name channels
    max_age_ms: { user: 300 }
    # outputs steering, throttle (fields of Command) to same-name channels

  - name: steering
    type: parts.SteeringServo
    args: { pwm: pwm, channel: 1 }

  - name: throttle
    type: parts.ThrottleESC
    args: { pwm: pwm, channel: 0 }

  - name: recorder
    type: data.Recorder
    args: { root: sessions, when: { mode: user } }
    inputs: { frame: camera_frame, steering: steering, throttle: throttle, mode: mode }
```

### 10.3 Validation

- `type` is resolved through a registry. Built-in types use short names
  (`parts.Camera`, `hw.PCA9685`), registered as Python entry points in the
  `zonkey.types` group; other packages can register theirs the same way.
  Anything else is written `package.module:Class`. Modules are looked up on
  the Python path and in the car file's own folder, so a car can keep its own
  parts in a file next to it.
- `args` are checked against the constructor's signature and type hints with
  pydantic, so `chanel: 1` or `channel: "one"` is an error at load time,
  reported with the YAML line (or the calibration file's line, if the value
  came from there).
- Arguments that name a hardware driver (`source: cam`) are resolved to the
  driver instance, and the driver's type is checked against the annotation
  (for example `source: CameraSource`).
- `yaml.safe_load` only. Tuples are written as lists and converted from the
  type annotation.

---

## 11. Data

### 11.1 Recording format

One folder per session:

```
sessions/2026-12-30T14-02-11/
  session.yml          # car file and calibration used, git commit, start time
  frames/000001.jpg    # JPEG, quality set in config
  index.jsonl          # one line per recorded tick
```

```json
{"tick": 1, "t": 1767103331.512, "frame": "frames/000001.jpg", "steering": -0.12, "throttle": 0.31, "mode": "user"}
```

- **JSONL while driving:** it only appends, so a crash loses at most the last
  line. `zonkey data compact` converts a session to Parquet for training.
- **JPEG instead of `.npy`:** roughly 10–20 times smaller, and standard tools
  can open it.
- The recorder writes on its own thread with a bounded queue. If the queue is
  full it drops records and counts them. It never blocks the loop.

### 11.2 Replay

`data.Replay` is a source part that plays a session back at its recorded
timestamps (or as fast as possible with `FakeClock`), producing the same
channels as the original drive. It's used for end-to-end tests and for checking
a new model against old drives.

---

## 12. AI

### 12.1 Inference

- `ai.LiteRTPilot` loads a `.tflite` file with `ai-edge-litert`. This is a
  small install on the Pi and needs no TensorFlow there.
- Each model comes with a `model.yml` describing its contract, which replaces
  the values fixed in today's `parts/ai.py`:

```yaml
input:  { shape: [120, 160, 3], colorspace: RGB, scale: 1/255, crop_top: 40 }
output:
  steering: { kind: categorical, bins: 15, invert: true }
  throttle: { kind: none }     # the pilot doesn't drive the throttle
```

- The pilot part does the preprocessing and the decoding from `model.yml`. The
  code stays the same whatever model is loaded.

### 12.2 Training (`zonkey.train`, optional `train` extra)

- Reads compacted sessions (Parquet plus frames) and writes `.tflite` plus
  `model.yml`. It never runs on the car.
- Keras 3 first, since that matches 1.x. The car only sees the exported file,
  so changing training framework later doesn't affect the vehicle.
- Models are small and defined in code (a categorical CNN like 1.x to start).
  DonkeyCar's `parts/keras.py` lists other architectures to port as needed.

---

## 13. CLI

| Command | Purpose |
|---|---|
| `zonkey check CAR` | Validate config and wiring; print the wiring table |
| `zonkey drive CAR [--fake-hardware] [--max-ticks N]` | Run the car |
| `zonkey calibrate CAR [--part NAME] [--fake-hardware]` | Interactive PWM calibration for servos and ESCs; writes the calibration overlay |
| `zonkey gamepad [--mapping ps3] [--device PATH]` | Print gamepad events by control name (Linux) |
| `zonkey data ls / compact / show SESSION` | Manage recorded sessions |
| `zonkey replay CAR SESSION` | Run a car with its sources replaced by a session |
| `zonkey train SESSIONS... -o MODEL_DIR` | Train and export (needs the `train` extra) |

Logging goes through the standard library `logging` module. `--log-level` and
`--log-config` are optional, with a sensible default (1.x needed `--logcfg` or
crashed).

---

## 14. Testing

| Level | What | Runs on |
|---|---|---|
| Unit | each part's `step`, each driver's fake, config validation | any machine |
| Graph | wiring checks: every error case in §5.3 has a test | any machine |
| Vehicle | whole cars with fake hardware and `FakeClock`, N ticks | any machine |
| Safety | exceptions, hangs (watchdog) and stale inputs all leave the fake PWM at neutral | any machine |
| Replay | a recorded session through a car; outputs compared with recorded values | any machine |
| Hardware | real drivers, marked `@pytest.mark.hardware` and skipped by default | Pi |

CI (GitHub Actions) runs ruff, pyright and pytest (excluding hardware tests) on
every push.

---

## 15. Project layout and tooling

```
pyproject.toml           # uv; optional extras: pi, train, dev
src/zonkey/
  core/      part.py channels.py graph.py vehicle.py clock.py safety.py types.py
             profiler.py errors.py threads.py
  config/    loader.py registry.py yamlio.py
  hw/        interfaces.py pca9685.py pi_camera.py evdev_gamepad.py evcodes.py fakes.py
  parts/     camera.py gamepad.py arbiter.py actuators.py
  gamepads/  ps3.yml
  calibrate.py
  data/      recorder.py replay.py session.py
  ai/        litert_pilot.py model_spec.py
  train/     dataset.py models.py export.py
  cli.py
cars/        example.yml  example.calibration.yml
tests/
docs/
```

- **Target board:** Raspberry Pi 3 Model B (BCM2837, 4 × Cortex-A53 at
  1.2 GHz, 1 GB RAM, built-in Wi-Fi and Bluetooth 4.1). It runs the vehicle
  loop only. Development, tests, compaction and training run on the laptop.
- **Pi OS:** 64-bit Raspberry Pi OS Lite, preferably Trixie. 64-bit is needed
  for the LiteRT wheels, and Lite leaves the 1 GB of RAM for the loop. Trixie
  ships numpy 2.x, matching the numpy zonkey installs. On Bookworm, apt's
  camera libraries are built against numpy 1.x and may not load next to it.
- **Python:** 3.11 or later. Bookworm ships 3.11, Trixie 3.13.
- **Pi environment:** `picamera2` is installed with `apt` on Raspberry Pi OS,
  so the Pi's virtual environment must use the system Python and see its
  packages: `uv venv --python /usr/bin/python3 --system-site-packages`.
- **Power:** check `vcgencmd get_throttled` (should be `0x0`) after a drive.
  Low voltage from a weak battery supply slows the CPU and can corrupt the SD card.
- **Tooling:** ruff (lint and format), pyright (basic, then strict for
  `core/`), pytest.
- **Dependencies:** core needs `numpy`, `pyyaml`, `pydantic` and `click`.
  Everything else goes in an extra.

---

## 16. Porting DonkeyCar features

A feature is ported as new `hw` drivers and/or `parts`, never by changing
`core`. The process:

1. Read the DonkeyCar implementation for behaviour and hardware details only.
2. Write the hardware interface (if new) and its fake first.
3. Write the part against the interface, with unit tests.
4. Add an example car file that uses it.

Candidates, roughly in order of usefulness for an RC car with a camera:

| Feature | muleAI pieces | DonkeyCar reference |
|---|---|---|
| Web controller (phone) | `GamepadSource`-style source + small web server | `parts/web_controller/` |
| Throttle filtering / ramping | part using `prev:` | `parts/throttle_filter.py` |
| Image augmentation for training | `train/augment.py` | `pipeline/augmentations.py` |
| More model types (linear, LSTM, 3D CNN) | `train/models.py` + `model.yml` kinds | `parts/keras.py` |
| Wheel encoder and odometry | `hw.Encoder` + parts | `parts/encoder.py`, `parts/odometer.py`, `parts/tachometer.py` |
| IMU | `hw.IMU` + part | `parts/imu.py` |
| Simulator | `CameraSource` + `PWMOutput` backed by the simulator | `parts/dgym.py` |
| OLED display | sink part | `parts/oled.py` |
| GPS path following | `hw.GPS` + path parts | `parts/gps.py`, `parts/path.py`, `templates/path_follow.py` |
| Lidar | `hw.Lidar` + part | `parts/lidar.py` |

---

## 17. Milestones

Each milestone ends with tests passing in CI.

| # | Deliverable | Done when |
|---|---|---|
| M0 | Project skeleton: `pyproject.toml`, src layout, CI, empty CLI | `uv run zonkey --help` works; CI is green |
| M1 | Core: `Part`, channels, graph checks, `Vehicle`, clocks, profiling, safety, YAML loader | a fake car runs 1,000 ticks under `FakeClock`; every check in §5.3 and §7 is tested |
| M2 | Hardware and parts for the current car: PCA9685, picamera2, evdev with a PS3 mapping, arbiter, actuators, `zonkey calibrate` | the car drives under manual control on the Pi |
| M3 | Data: recorder, session format, compaction, replay | a recorded drive replays through a car and reproduces its outputs |
| M4 | AI: `model.yml`, LiteRT pilot, training and export | a model trained on recorded sessions steers the car |
| M5 | Live tuning from the D-pad (ported from 1.x) | limits can be changed while driving and are saved to the calibration overlay |
| M6+ | DonkeyCar features from §16, as needed | — |

---

## 18. Open questions

1. ~~**Part order**~~ Resolved: parts run in YAML order, with the checks in
   §5.3. A topological sort can be added later if ordering mistakes turn out
   to be common.
2. **Multi-rate parts:** do any parts need to run slower than the loop (for
   example the pilot at 10 Hz in a 20 Hz loop)? If so, add `every_n_ticks:` per
   part, or leave it to the part itself.
3. **Training framework:** Keras 3 (continuity with 1.x) or PyTorch (more
   widely used now)? The car doesn't care, since it only loads `.tflite`.
4. ~~**Which Pi**~~ Resolved: Raspberry Pi 3 Model B (see §15). GPIO through
   `gpiozero`.
5. **PS3 controller pairing** on current kernels (`hid-sony`, BlueZ's sixaxis
   plugin): check it on the Pi 3 early, since M2 depends on it.
6. **Loop budget on the Pi 3:** at 20 Hz each tick has 50 ms. Measure LiteRT
   inference for the chosen model with the M1 profiler before fixing the rate.
7. ~~**Branch**~~ Resolved: zonkey is a new, standalone repository (not a
   fork). The muleAI fork stays as a read-only reference; muleAI's `revamp`
   branch is worth reading before M2 (calibration and device code).
